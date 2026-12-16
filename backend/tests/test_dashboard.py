from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session

from app.auth import create_token, get_db, settings
from app.bootstrap_sample import bootstrap
from app.dashboard import recovery_dashboard
from app.database import Base, create_database_engine
from app.main import app
from app.models import Account, Claim, ClaimVersion, Payer, Payment, User


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'dashboard.sqlite'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(settings, "auth_secret", SecretStr("test-secret-" * 4))

    def override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override
    with Session(engine) as session:
        user = User(
            email="analyst@example.test", display_name="Analyst", password_hash="hash"
        )
        session.add(user)
        session.commit()
        yield session, user
    app.dependency_overrides.clear()
    engine.dispose()


def add_claim(session, external_id, number, payer=None):
    account = Account(
        external_id=external_id,
        name=f"Hospital {external_id}",
        city="Plano",
        state="TX",
    )
    session.add(account)
    session.flush()
    claim = Claim(account_id=account.id, external_number=number)
    session.add(claim)
    session.flush()
    session.add(
        ClaimVersion(
            claim_id=claim.id,
            source_created_at=datetime(2026, 1, 1),
            source_claim_number=number,
            patient_ref="PRIVATE-PATIENT",
            payer_id=payer.id if payer else None,
            date_of_service=date(2026, 1, 1),
            billed_amount_cents=100,
            expected_amount_cents=100,
            denial_date=date(2026, 1, 2),
            denial_reason="secret",
            source_status="Paid",
        )
    )
    session.flush()
    return account, claim


def pay(session, account, claim, day, cents, ref, state="accepted"):
    session.add(
        Payment(
            account_id=account.id,
            claim_id=claim.id if claim else None,
            source_claim_number="1",
            raw_reference=ref,
            payment_date=day,
            amount_cents=cents,
            state=state,
        )
    )


def test_empty_and_authenticated(env):
    session, user = env
    empty = recovery_dashboard(session, date(2026, 12, 14))
    assert empty.total_recovered == empty.this_month == "0.00"
    assert empty.accepted_payment_count == 0
    assert (
        empty.recovery_by_hospital
        == empty.recovery_by_payer
        == empty.recovery_over_time
        == []
    )
    with TestClient(app) as client:
        assert client.get("/dashboard/recovery").status_code == 401
        response = client.get(
            "/dashboard/recovery?as_of=2026-12-14",
            headers={"Authorization": f"Bearer {create_token(user.id)}"},
        )
        assert response.status_code == 200 and "PRIVATE-PATIENT" not in response.text


def test_asof_grouping_and_exact_reconciliation(env):
    session, _ = env
    payer = Payer(display_name="Test Payer")
    session.add(payer)
    session.flush()
    a, claim_a = add_claim(session, "A", "1", payer)
    b, claim_b = add_claim(session, "B", "2")
    pay(session, a, claim_a, date(2026, 11, 30), 278055, "A")
    pay(session, a, claim_a, date(2026, 12, 1), 1, "B")
    pay(session, b, claim_b, date(2026, 12, 14), 300, "C")
    pay(session, b, claim_b, date(2026, 12, 15), 500, "FUTURE")
    pay(session, a, None, date(2026, 12, 1), 1000, "UNRESOLVED", "unresolved")
    pay(session, a, claim_a, date(2026, 12, 1), 1000, "CONFLICT", "conflict")
    session.commit()
    dashboard = recovery_dashboard(session, date(2026, 12, 14))
    assert dashboard.total_recovered == "2783.56" and dashboard.this_month == "3.01"
    assert dashboard.accepted_payment_count == 3
    assert [(x.month, x.recovered_amount) for x in dashboard.recovery_over_time] == [
        ("2026-11", "2780.55"),
        ("2026-12", "3.01"),
    ]
    assert [
        (x.account_id, x.recovered_amount) for x in dashboard.recovery_by_hospital
    ] == [("A", "2780.56"), ("B", "3.00")]
    assert [
        (x.payer_name, x.recovered_amount) for x in dashboard.recovery_by_payer
    ] == [("Test Payer", "2780.56"), ("Unknown", "3.00")]
    for group in (
        dashboard.recovery_over_time,
        dashboard.recovery_by_hospital,
        dashboard.recovery_by_payer,
    ):
        assert sum(Decimal(x.recovered_amount) for x in group) == Decimal(
            dashboard.total_recovered
        )
    assert recovery_dashboard(session, date(2026, 12, 15)).total_recovered == "2788.56"


def test_business_timezone_and_explicit_date(env, monkeypatch):
    import app.dashboard as module

    _session, user = env

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 1, 2, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(module, "datetime", FixedDatetime)
    monkeypatch.setattr(settings, "app_timezone", "America/Chicago")
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {create_token(user.id)}"}
        assert (
            client.get("/dashboard/recovery", headers=headers).json()["as_of"]
            == "2026-11-30"
        )
        assert (
            client.get("/dashboard/recovery?as_of=2026-12-01", headers=headers).json()[
                "as_of"
            ]
            == "2026-12-01"
        )


def test_sample_dashboard_reconciles(env):
    session, _ = env
    bootstrap(session, Path(__file__).resolve().parents[2] / "data")
    dashboard = recovery_dashboard(session, date(2026, 12, 14))
    assert dashboard.total_recovered == "103882.69"
    assert dashboard.accepted_payment_count == 12
    for group in (
        dashboard.recovery_over_time,
        dashboard.recovery_by_hospital,
        dashboard.recovery_by_payer,
    ):
        assert sum(Decimal(x.recovered_amount) for x in group) == Decimal("103882.69")
