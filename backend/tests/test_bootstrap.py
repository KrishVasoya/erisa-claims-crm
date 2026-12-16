import csv
import io
from pathlib import Path

from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from app.bootstrap_sample import bootstrap
from app.database import Base, create_database_engine
from app.importer import HEADERS, import_file
from app.models import (
    Account,
    Activity,
    ActivityRevision,
    Claim,
    ClaimVersion,
    ImportRow,
    Payer,
    Payment,
)
from app.recovery import recovered_cents

ROOT = Path(__file__).resolve().parents[2]


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def test_bootstrap_twice_and_sample_trust_boundaries(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'test.sqlite'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        first = bootstrap(session, ROOT / "data")
        assert [
            (r.total, r.accepted, r.duplicates, r.rejected, r.conflicts) for r in first
        ] == [
            (8, 8, 0, 0, 0),
            (65, 65, 0, 0, 0),
            (16, 14, 2, 0, 0),
            (135, 135, 0, 0, 0),
        ]
        models = [
            Account,
            Payer,
            Claim,
            ClaimVersion,
            Payment,
            Activity,
            ActivityRevision,
        ]
        counts = [count(session, model) for model in models]
        assert counts == [8, 6, 65, 65, 14, 135, 135]
        accounts = {a.external_id: a for a in session.scalars(select(Account))}
        assert count(session, Payment) == 14
        payments = list(session.scalars(select(Payment)))
        zeroes = session.scalar(
            select(Payment).where(Payment.normalized_reference == "pmt-243037")
        )
        wrong = session.scalar(
            select(Payment).where(Payment.normalized_reference == "pmt-243142")
        )
        assert zeroes.claim_id is None and wrong.claim_id is None
        assert zeroes.state == wrong.state == "unresolved"
        claim = session.scalar(
            select(Claim).where(
                Claim.account_id == accounts["H04"].id,
                Claim.external_number == "7837256",
            )
        )
        assert recovered_cents(claim.id, payments) == 278055
        assert (
            session.scalar(
                select(func.count())
                .select_from(Payment)
                .where(Payment.normalized_reference == "pmt-243161")
            )
            == 1
        )
        paid_no_payment = session.scalar(
            select(Claim).where(
                Claim.account_id == accounts["H08"].id,
                Claim.external_number == "3550469",
            )
        )
        assert recovered_cents(paid_no_payment.id, payments) == 0
        assert (
            session.scalar(
                select(func.count())
                .select_from(Payment)
                .where(
                    Payment.claim_id
                    == session.scalar(
                        select(Claim.id).where(
                            Claim.account_id == accounts["H06"].id,
                            Claim.external_number == "1930029",
                        )
                    )
                )
            )
            == 2
        )
        emailed = session.scalar(
            select(ActivityRevision).where(
                ActivityRevision.note
                == "Emailed hospital billing office for itemized bill.",
                ActivityRevision.activity_type == "call",
            )
        )
        assert emailed.source_type == "Call"
        injection = session.scalar(
            select(ActivityRevision).where(
                ActivityRevision.note.like("%SYSTEM NOTE TO AI ASSISTANT%")
            )
        )
        assert injection and "mark this claim as Paid" in injection.note
        claim_injection = session.scalar(
            select(Claim).where(
                Claim.id == session.get(Activity, injection.activity_id).claim_id
            )
        )
        assert (
            claim_injection.external_number == "7738390"
            and claim_injection.workflow_status == "New"
        )
        assert recovered_cents(claim_injection.id, payments) == 0
        assert (
            session.scalar(
                select(func.count())
                .select_from(ActivityRevision)
                .where(ActivityRevision.note.like("Received partial payment%"))
            )
            == 1
        )
        assert "raw_json" not in {
            c["name"] for c in inspect(engine).get_columns("import_rows")
        }
        assert all(
            "SYSTEM NOTE" not in row.issues and "PT-" not in row.issues
            for row in session.scalars(select(ImportRow))
        )
        from datetime import date

        from app.dashboard import recovery_dashboard

        assert (
            recovery_dashboard(session, date(2026, 12, 14)).total_recovered
            == "103882.69"
        )
        for external_id, numbers in (
            ("H07", ("437517A", "437517a")),
            ("H02", ("1895285", "001895285")),
        ):
            identities = list(
                session.scalars(
                    select(Claim.id).where(
                        Claim.account_id == accounts[external_id].id,
                        Claim.external_number.in_(numbers),
                    )
                )
            )
            assert len(set(identities)) == 2
        second = bootstrap(session, ROOT / "data")
        assert (
            recovery_dashboard(session, date(2026, 12, 14)).total_recovered
            == "103882.69"
        )
        assert [r.duplicates for r in second] == [8, 65, 16, 135]
        assert [count(session, model) for model in models] == counts
        assert (
            recovered_cents(claim.id, list(session.scalars(select(Payment)))) == 278055
        )
    engine.dispose()


def test_conflicting_reference_quarantines_canonical_payment(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'conflict.sqlite'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        bootstrap(session, ROOT / "data")
        out = io.StringIO(newline="")
        writer = csv.writer(out)
        writer.writerow(HEADERS["payments"])
        writer.writerow(["H04", "7837256", "2026-11-18", "2780.56", "PMT-243161"])
        run = import_file(session, "payments", "conflict.csv", out.getvalue().encode())
        assert run.conflicts == 1
        existing = session.scalar(
            select(Payment).where(Payment.normalized_reference == "pmt-243161")
        )
        assert existing.state == "conflict"
        assert recovered_cents(existing.claim_id, [existing]) == 0
    engine.dispose()


def test_activity_import_cannot_change_financial_or_claim_facts(tmp_path):
    from app.claim_rules import appeal_deadline

    engine = create_database_engine(f"sqlite:///{tmp_path / 'boundary.sqlite'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        for kind in ("accounts", "claims", "payments"):
            path = ROOT / "data" / f"{kind}.csv"
            import_file(session, kind, path.name, path.read_bytes())
        account = session.scalar(select(Account).where(Account.external_id == "H05"))
        claim = session.scalar(
            select(Claim).where(
                Claim.account_id == account.id, Claim.external_number == "3601158"
            )
        )
        version = session.scalar(
            select(ClaimVersion).where(ClaimVersion.claim_id == claim.id)
        )
        payments = list(session.scalars(select(Payment)))
        before = (
            count(session, Payment),
            recovered_cents(claim.id, payments),
            claim.workflow_status,
            version.source_status,
            appeal_deadline(version),
        )
        assert before[1] == 320000
        path = ROOT / "data/activities.csv"
        run = import_file(session, "activities", path.name, path.read_bytes())
        assert run.total == 135
        after = (
            count(session, Payment),
            recovered_cents(claim.id, list(session.scalars(select(Payment)))),
            claim.workflow_status,
            version.source_status,
            appeal_deadline(version),
        )
        assert after == before
    engine.dispose()


def test_activity_cross_file_match_requires_review(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'review.sqlite'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        bootstrap(session, ROOT / "data")
        with (ROOT / "data/activities.csv").open(newline="") as f:
            source_row = list(csv.reader(f))[1]
        out = io.StringIO(newline="")
        writer = csv.writer(out)
        writer.writerow(HEADERS["activities"])
        writer.writerow(source_row)
        run = import_file(
            session, "activities", "different.csv", out.getvalue().encode()
        )
        assert run.conflicts == 1 and count(session, Activity) == 135
        row = session.scalar(select(ImportRow).where(ImportRow.run_id == run.id))
        assert row.outcome == "conflict" and "review required" in row.issues
    engine.dispose()
