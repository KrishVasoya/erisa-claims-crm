import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import Base
from app.models import Account, Payer, normalize_payer_name


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_account_persistence_and_unique_external_id(session):
    account = Account(
        external_id="H01", name="Prairie View Medical Center", city="Plano", state="TX"
    )
    session.add(account)
    session.commit()
    assert isinstance(account.id, uuid.UUID)
    assert session.get(Account, account.id).name == "Prairie View Medical Center"
    assert account.created_at is not None and account.updated_at is not None
    session.add(Account(external_id="H01", name="Another", city="Plano", state="TX"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_payer_persistence_and_unique_normalized_key(session):
    payer = Payer(display_name="Bluebonnet Employee Health")
    session.add(payer)
    session.commit()
    assert isinstance(payer.id, uuid.UUID)
    assert session.get(Payer, payer.id).normalized_key == "bluebonnet employee health"
    session.add(Payer(display_name="  BLUEBONNET EMPLOYEE HEALTH  "))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Pioneer Mutual Health  ", "pioneer mutual health"),
        ("BLUEBONNET EMPLOYEE HEALTH", "bluebonnet employee health"),
        ("Bluebonnet Employee Health", "bluebonnet employee health"),
        ("Summit  Benefits\tGroup", "summit benefits group"),
        ("", None),
        ("   ", None),
        (None, None),
        ("A-B", "a-b"),
        ("A B", "a b"),
        ("Cafe\u0301", "café"),
    ],
)
def test_normalize_payer_name(source, expected):
    assert normalize_payer_name(source) == expected


def test_blank_payer_is_rejected(session):
    session.add(Payer(display_name="   "))
    with pytest.raises(ValueError, match="nonblank"):
        session.flush()
    session.rollback()
