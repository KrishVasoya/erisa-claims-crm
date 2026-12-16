import csv
import io
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.claim_rules import ConflictingClaimVersions, authoritative_version
from app.database import Base, create_database_engine
from app.importer import HEADERS, import_file, parse_money
from app.models import Account, Claim, ClaimVersion, ImportRow, Payer, Payment

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def session(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'test.sqlite'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def sample(session, kind):
    return import_file(
        session, kind, f"{kind}.csv", (ROOT / "data" / f"{kind}.csv").read_bytes()
    )


def csv_data(kind, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(HEADERS[kind])
    writer.writerows(rows)
    return out.getvalue().encode()


def test_samples_and_replay(session):
    accounts = sample(session, "accounts")
    claims = sample(session, "claims")
    assert (accounts.total, accounts.accepted, accounts.rejected) == (8, 8, 0)
    assert (
        claims.total,
        claims.accepted,
        claims.rejected,
        claims.conflicts,
        claims.warnings,
    ) == (65, 65, 0, 0, 6)
    assert session.scalar(select(func.count()).select_from(Account)) == 8
    assert session.scalar(select(func.count()).select_from(Payer)) == 6
    assert session.scalar(select(func.count()).select_from(Claim)) == 65
    assert session.scalar(select(func.count()).select_from(ClaimVersion)) == 65
    account2, claim2 = sample(session, "accounts"), sample(session, "claims")
    assert (account2.duplicates, claim2.duplicates, claim2.warnings) == (8, 65, 6)
    assert session.scalar(select(func.count()).select_from(ClaimVersion)) == 65
    assert session.scalar(select(func.count()).select_from(ImportRow)) == 146
    assert session.scalar(select(func.count()).select_from(Payment)) == 0
    assert all(c.workflow_status == "New" for c in session.scalars(select(Claim)))
    h02 = session.scalar(select(Account).where(Account.external_id == "H02"))
    nums = set(
        session.scalars(select(Claim.external_number).where(Claim.account_id == h02.id))
    )
    assert {"1895285", "001895285"} <= nums
    assert {"437517A", "437517a"} <= set(session.scalars(select(Claim.external_number)))
    assert (
        session.scalar(
            select(ClaimVersion).where(ClaimVersion.source_claim_number == "9526367")
        ).denial_received_date
        is None
    )
    assert (
        session.scalar(
            select(ClaimVersion).where(ClaimVersion.source_claim_number == "3298254")
        ).payer_id
        is None
    )
    assert (
        session.scalar(
            select(ClaimVersion).where(ClaimVersion.source_claim_number == "3601158")
        ).expected_amount_cents
        == 948000
    )


def test_rejection_conflict_and_update(session):
    sample(session, "accounts")
    first = sample(session, "claims")
    with (ROOT / "data/claims.csv").open(newline="") as f:
        rows = list(csv.reader(f))[1:]
    base = rows[2]
    badmoney = list(base)
    badmoney[1] = "money-new"
    badmoney[6] = "5.001"
    badmoney[3] = "Brand New Payer"
    baddate = list(base)
    baddate[1] = "date-new"
    baddate[4] = "2026-99-01"
    unknown = list(base)
    unknown[0] = "H99"
    unknown[1] = "unknown-new"
    changed = list(base)
    changed[6] = "6588.14"
    run = import_file(
        session,
        "claims",
        "test.csv",
        csv_data("claims", [badmoney, baddate, unknown, changed]),
    )
    assert (run.accepted, run.rejected, run.conflicts) == (0, 3, 1)
    assert (
        session.scalar(
            select(func.count())
            .select_from(Payer)
            .where(Payer.normalized_key == "brand new payer")
        )
        == 0
    )
    assert (
        session.scalar(
            select(func.count())
            .select_from(Claim)
            .where(Claim.external_number.in_(["money-new", "date-new", "unknown-new"]))
        )
        == 0
    )
    assert [
        r.outcome
        for r in session.scalars(
            select(ImportRow)
            .where(ImportRow.run_id == run.id)
            .order_by(ImportRow.row_number)
        )
    ] == ["rejected", "rejected", "rejected", "conflict"]
    claim = session.scalar(select(Claim).where(Claim.external_number == "1895285"))
    versions = list(
        session.scalars(select(ClaimVersion).where(ClaimVersion.claim_id == claim.id))
    )
    with pytest.raises(ConflictingClaimVersions):
        authoritative_version(versions)
    changed_account = import_file(
        session,
        "accounts",
        "changed.csv",
        csv_data("accounts", [["H01", "Updated Hospital", "Plano", "TX"]]),
    )
    assert changed_account.accepted == 1 and changed_account.warnings == 1
    assert (
        session.scalar(select(Account).where(Account.external_id == "H01")).name
        == "Updated Hospital"
    )
    invalid = import_file(session, "claims", "bad.csv", b"wrong,header\n1,2\n")
    assert invalid.status == "failed" and invalid.error == "Incompatible CSV headers"
    assert parse_money("$3,200.00", "amount") == 320000
    assert first.accepted == 65


def test_receipt_validity_deadline_and_replay(session):
    import json
    from datetime import date

    from app.claim_rules import (
        ReceiptDateValidity,
        appeal_deadline,
        receipt_date_validity,
    )

    sample(session, "accounts")
    first = sample(session, "claims")
    cases = {
        "8148451": (date(2026, 9, 16), ReceiptDateValidity.USABLE, date(2027, 3, 15)),
        "9526367": (None, ReceiptDateValidity.MISSING, None),
        "8074056": (date(1900, 1, 1), ReceiptDateValidity.UNRELIABLE, None),
        "4582760": (date(1999, 1, 1), ReceiptDateValidity.UNRELIABLE, None),
        "5918666": (date(2026, 6, 14), ReceiptDateValidity.USABLE, date(2026, 12, 11)),
    }
    for number, (raw_date, validity, deadline) in cases.items():
        item = session.scalar(
            select(ClaimVersion).where(ClaimVersion.source_claim_number == number)
        )
        assert item.denial_received_date == raw_date
        assert (
            receipt_date_validity(item.denial_date, item.denial_received_date)
            == validity
        )
        assert appeal_deadline(item) == deadline
        if number in {"8074056", "4582760", "5918666"}:
            row = session.scalar(
                select(ImportRow).where(
                    ImportRow.run_id == first.id, ImportRow.claim_version_id == item.id
                )
            )
            assert json.loads(row.issues)
    second = sample(session, "claims")
    assert (second.total, second.duplicates, second.warnings) == (65, 65, 6)
    for number, (raw_date, validity, deadline) in cases.items():
        item = session.scalar(
            select(ClaimVersion).where(ClaimVersion.source_claim_number == number)
        )
        assert item.denial_received_date == raw_date
        assert (
            receipt_date_validity(item.denial_date, item.denial_received_date)
            == validity
        )
        assert appeal_deadline(item) == deadline
        row = session.scalar(
            select(ImportRow).where(
                ImportRow.run_id == second.id, ImportRow.claim_version_id == item.id
            )
        )
        assert row.outcome == "duplicate"


def test_provenance_minimizes_source_data_and_fingerprint_is_stable(session):
    from sqlalchemy import inspect

    sample(session, "accounts")
    first = sample(session, "claims")
    second = sample(session, "claims")
    columns = {
        column["name"] for column in inspect(session.bind).get_columns("import_rows")
    }
    assert columns == {
        "id",
        "run_id",
        "row_number",
        "fingerprint",
        "outcome",
        "issues",
        "account_id",
        "claim_version_id",
        "payment_id",
        "activity_id",
    }
    first_rows = list(
        session.scalars(
            select(ImportRow)
            .where(ImportRow.run_id == first.id)
            .order_by(ImportRow.row_number)
        )
    )
    second_rows = list(
        session.scalars(
            select(ImportRow)
            .where(ImportRow.run_id == second.id)
            .order_by(ImportRow.row_number)
        )
    )
    assert [row.fingerprint for row in first_rows] == [
        row.fingerprint for row in second_rows
    ]
    assert all(len(row.fingerprint) == 64 for row in first_rows)
    assert all("PT-" not in row.issues for row in first_rows)
