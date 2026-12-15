from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import Base, create_database_engine
from app.models import Account, Claim, Payment
from app.payment_rules import (
    PaymentClassification,
    classify_payment,
    normalize_payment_reference,
    resolve_claim,
)


@pytest.fixture
def session(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'payments.sqlite'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def setup_claims(session):
    accounts = [
        Account(external_id=n, name="Hospital", city="Plano", state="TX")
        for n in ("H02", "H04")
    ]
    session.add_all(accounts)
    session.flush()
    claims = [
        Claim(account_id=accounts[0].id, external_number="1895285"),
        Claim(account_id=accounts[1].id, external_number="7837256"),
    ]
    session.add_all(claims)
    session.flush()
    return accounts, claims


def payment(account_id, claim_id=None, **kwargs):
    values = {
        "account_id": account_id,
        "claim_id": claim_id,
        "source_claim_number": "7837256",
        "raw_reference": " pmt-243161",
        "payment_date": date(2026, 11, 18),
        "amount": Decimal("2780.55"),
    }
    values.update(kwargs)
    return Payment(**values)


def test_reference_normalization():
    assert (
        normalize_payment_reference(" pmt-243161")
        == normalize_payment_reference("PMT-243161")
        == "pmt-243161"
    )
    assert normalize_payment_reference("PMT243161") != "pmt-243161"
    assert normalize_payment_reference("   ") is None
    assert normalize_payment_reference(None) is None
    assert normalize_payment_reference(" Café ") == normalize_payment_reference(
        "CAFE\u0301"
    )


def test_persist_unresolved_and_exact_resolution(session):
    accounts, claims = setup_claims(session)
    assert resolve_claim(session, accounts[0].id, "0001895285") is None
    assert resolve_claim(session, accounts[0].id, "7837256") is None
    assert resolve_claim(session, accounts[0].id, " 1895285 ").id == claims[0].id
    item = payment(
        accounts[0].id,
        source_claim_number="0001895285",
        raw_reference="PMT-243037",
        amount=Decimal("900.00"),
    )
    session.add(item)
    session.commit()
    assert (
        item.claim_id is None
        and item.state == "unresolved"
        and item.amount_cents == 90000
    )
    assert item.amount == Decimal("900.00")
    assert (
        session.execute(text("SELECT typeof(amount_cents) FROM payments")).scalar_one()
        == "integer"
    )


def test_classification_and_multiple_references(session):
    accounts, claims = setup_claims(session)
    original = payment(accounts[1].id, claims[1].id)
    session.add(original)
    session.commit()
    duplicate = payment(accounts[1].id, claims[1].id, raw_reference="PMT-243161")
    assert classify_payment(None, duplicate) == PaymentClassification.NEW
    assert classify_payment(original, duplicate) == PaymentClassification.DUPLICATE
    for changes in (
        {"amount": Decimal("2780.56")},
        {"payment_date": date(2026, 11, 19)},
        {"claim_id": claims[0].id},
    ):
        candidate = payment(accounts[1].id, claims[1].id)
        for key, value in changes.items():
            setattr(candidate, key, value)
        assert classify_payment(original, candidate) == PaymentClassification.CONFLICT
    session.add(duplicate)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    session.add(payment(accounts[1].id, claims[1].id, raw_reference="OTHER"))
    session.commit()
    assert session.query(Payment).count() == 2


def test_constraints_and_blank_reference(session):
    accounts, claims = setup_claims(session)
    blank = payment(accounts[1].id, raw_reference="  ")
    assert classify_payment(None, blank) == PaymentClassification.UNIDENTIFIED
    session.add(blank)
    session.commit()
    assert blank.normalized_reference is None and blank.state == "unresolved"
    blank.state = "accepted"
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    bad = payment(accounts[0].id, claims[1].id, raw_reference="CROSS")
    session.add(bad)
    with pytest.raises(ValueError, match="belong"):
        session.flush()
    session.rollback()
    with pytest.raises(IntegrityError):
        session.execute(text("UPDATE payments SET amount_cents=-1"))
    session.rollback()
    with pytest.raises(ValueError):
        payment(accounts[0].id, amount=1.0)


def test_unidentified_references_do_not_collide(session):
    accounts, _ = setup_claims(session)
    first = payment(accounts[0].id, raw_reference="  ")
    second = payment(accounts[0].id, raw_reference="")
    session.add_all([first, second])
    session.commit()
    assert first.id != second.id
    assert first.normalized_reference is None and second.normalized_reference is None
    assert first.state == second.state == "unresolved"
