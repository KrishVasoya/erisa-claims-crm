from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.claim_rules import (
    ConflictingClaimVersions,
    appeal_deadline,
    authoritative_version,
)
from app.database import Base, create_database_engine
from app.models import Account, Claim, ClaimVersion


@pytest.fixture
def session(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'test.sqlite'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def account(session, external_id):
    value = Account(external_id=external_id, name="Hospital", city="Plano", state="TX")
    session.add(value)
    session.flush()
    return value


def version(claim, **changes):
    values = {
        "claim_id": claim.id,
        "source_claim_number": claim.external_number,
        "source_created_at": datetime(2026, 7, 5),
        "patient_ref": "PT-20261",
        "payer_id": None,
        "source_payer_name": None,
        "date_of_service": date(2026, 5, 10),
        "billed_amount": Decimal("14047.71"),
        "expected_amount": Decimal("5338.13"),
        "denial_date": date(2026, 6, 7),
        "denial_received_date": None,
        "denial_reason": "Coding mismatch",
        "source_status": "New",
        "next_follow_up": None,
    }
    values.update(changes)
    return ClaimVersion(**values)


def test_identity_case_zeros_whitespace_and_accounts(session):
    a = account(session, "H02")
    b = account(session, "H07")
    numbers = ["  1895285  ", "001895285", "437517A", "437517a"]
    claims = [Claim(account_id=a.id, external_number=n) for n in numbers]
    claims.append(Claim(account_id=b.id, external_number="1895285"))
    session.add_all(claims)
    session.commit()
    assert [c.external_number for c in claims] == [
        "1895285",
        "001895285",
        "437517A",
        "437517a",
        "1895285",
    ]
    assert session.get(Claim, claims[0].id).account_id == a.id
    session.add(Claim(account_id=a.id, external_number=" 1895285 "))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    with pytest.raises(ValueError):
        Claim(account_id=a.id, external_number="   ")


def test_version_facts_and_deadline(session):
    hospital = account(session, "H03")
    claim = Claim(account_id=hospital.id, external_number="9526367")
    session.add(claim)
    session.flush()
    item = version(
        claim,
        source_status="Paid",
        date_of_service=date(2026, 9, 17),
        denial_date=date(2026, 5, 25),
    )
    session.add(item)
    session.commit()
    session.expire_all()
    stored = session.get(ClaimVersion, item.id)
    assert stored.payer_id is None and stored.denial_received_date is None
    assert stored.source_status == "Paid"
    assert stored.billed_amount == Decimal("14047.71") and isinstance(
        stored.billed_amount, Decimal
    )
    assert stored.expected_amount == Decimal("5338.13") and isinstance(
        stored.expected_amount, Decimal
    )
    assert stored.date_of_service == date(2026, 9, 17) and stored.denial_date == date(
        2026, 5, 25
    )
    assert appeal_deadline(stored) is None
    stored.denial_received_date = date(2026, 6, 29)
    assert appeal_deadline(stored) == date(2026, 12, 26)


def test_version_selection_and_conflicts(session):
    hospital = account(session, "H02")
    claim = Claim(account_id=hospital.id, external_number="1895285")
    session.add(claim)
    session.flush()
    older = version(claim)
    newer = version(
        claim,
        source_created_at=datetime(2026, 7, 14),
        expected_amount=Decimal("6588.13"),
        source_status="Appealed",
    )
    session.add_all([newer, older])
    session.commit()
    assert authoritative_version([older, newer]).id == newer.id
    assert authoritative_version([]) is None
    identical = version(
        claim,
        source_created_at=newer.source_created_at,
        expected_amount=Decimal("6588.13"),
        source_status="Appealed",
    )
    session.add(identical)
    session.commit()
    assert authoritative_version([identical, newer]).id == min(identical.id, newer.id)
    conflict = version(
        claim,
        source_created_at=newer.source_created_at,
        expected_amount=Decimal("6588.14"),
        source_status="Appealed",
    )
    session.add(conflict)
    session.commit()
    with pytest.raises(ConflictingClaimVersions):
        authoritative_version([older, conflict, newer])
    with pytest.raises(ConflictingClaimVersions):
        authoritative_version([newer, conflict, older])


def test_stored_cents_and_large_exact_dollars(session):
    from sqlalchemy import text

    hospital = account(session, "H01")
    claim = Claim(account_id=hospital.id, external_number="money")
    session.add(claim)
    session.flush()
    item = version(
        claim, billed_amount=Decimal("50000000000.99"), expected_amount=Decimal("0.01")
    )
    session.add(item)
    session.commit()
    row = session.execute(
        text(
            "SELECT billed_amount_cents, expected_amount_cents, typeof(billed_amount_cents), typeof(expected_amount_cents) FROM claim_versions"
        )
    ).one()
    assert row == (5000000000099, 1, "integer", "integer")
    session.expire_all()
    assert item.billed_amount == Decimal("50000000000.99")
    assert item.expected_amount == Decimal("0.01")
    with pytest.raises(ValueError):
        item.expected_amount = 0.01
    with pytest.raises(ValueError):
        item.expected_amount = Decimal("0.001")
    with pytest.raises(IntegrityError):
        session.execute(text("UPDATE claim_versions SET expected_amount_cents = -1"))
    session.rollback()
    with pytest.raises(IntegrityError):
        session.execute(text("UPDATE claim_versions SET expected_amount_cents = 1.5"))
    session.rollback()
