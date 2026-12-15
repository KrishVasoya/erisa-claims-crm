import uuid
from datetime import date, datetime

import pytest
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

from app.database import Base, create_database_engine
from app.models import Account, Claim, ClaimVersion, Payment


@pytest.fixture
def connection(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'foreign_keys.sqlite'}")
    Base.metadata.create_all(engine)
    with engine.connect() as conn:
        yield conn
    engine.dispose()


def claim_values(account_id):
    return {"id": uuid.uuid4(), "account_id": account_id, "external_number": "123"}


def version_values(claim_id):
    return {
        "id": uuid.uuid4(),
        "claim_id": claim_id,
        "source_created_at": datetime(2026, 1, 1),
        "source_claim_number": "123",
        "patient_ref": "PT-1",
        "date_of_service": date(2026, 1, 1),
        "billed_amount_cents": 100,
        "expected_amount_cents": 100,
        "denial_date": date(2026, 1, 2),
        "denial_reason": "Other",
        "source_status": "New",
    }


def payment_values(account_id, claim_id):
    return {
        "id": uuid.uuid4(),
        "account_id": account_id,
        "claim_id": claim_id,
        "source_claim_number": "123",
        "raw_reference": "ref",
        "normalized_reference": "ref",
        "payment_date": date(2026, 1, 3),
        "amount_cents": 100,
    }


def test_foreign_keys_reject_missing_parents_and_accept_valid_rows(connection):
    account_id, claim_id, missing_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    connection.execute(
        insert(Account).values(
            id=account_id, external_id="H01", name="Hospital", city="Plano", state="TX"
        )
    )
    connection.execute(
        insert(Claim).values(id=claim_id, account_id=account_id, external_number="123")
    )
    connection.commit()
    invalid = [
        (Claim, claim_values(missing_id)),
        (ClaimVersion, version_values(missing_id)),
        (Payment, payment_values(missing_id, None)),
        (Payment, payment_values(account_id, missing_id)),
    ]
    for model, values in invalid:
        with pytest.raises(IntegrityError, match="FOREIGN KEY constraint failed"):
            connection.execute(insert(model).values(**values))
        connection.rollback()
    connection.execute(insert(ClaimVersion).values(**version_values(claim_id)))
    connection.execute(insert(Payment).values(**payment_values(account_id, claim_id)))
    connection.commit()
