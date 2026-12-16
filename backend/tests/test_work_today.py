from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.auth import create_token, get_db, settings
from app.bootstrap_sample import bootstrap
from app.database import Base, create_database_engine
from app.main import app
from app.models import Account, Claim, ClaimVersion, Payment, User
from app.work_today import work_today


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'queue.sqlite'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(settings, "auth_secret", SecretStr("test-secret-" * 4))

    def override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override
    with Session(engine) as session:
        user = User(
            email="test@example.test", display_name="Analyst", password_hash="hash"
        )
        account = Account(external_id="H01", name="Hospital", city="Plano", state="TX")
        session.add_all([account, user])
        session.commit()
        yield session, account, user
    app.dependency_overrides.clear()
    engine.dispose()


def add_claim(
    session,
    account,
    number,
    received,
    expected,
    *,
    status="New",
    source_status="New",
    denial=date(2026, 1, 1),
    service=date(2025, 12, 1),
):
    claim = Claim(account_id=account.id, external_number=number, workflow_status=status)
    session.add(claim)
    session.flush()
    version = ClaimVersion(
        claim_id=claim.id,
        source_claim_number=number,
        source_created_at=datetime(2026, 1, 1),
        patient_ref="PRIVATE-PATIENT",
        date_of_service=service,
        billed_amount_cents=expected,
        expected_amount_cents=expected,
        denial_date=denial,
        denial_received_date=received,
        denial_reason="test",
        source_status=source_status,
    )
    session.add(version)
    session.flush()
    return claim, version


def test_order_eligibility_and_review(env):
    session, account, _ = env
    today = date(2026, 12, 14)

    def receipt(days):
        return today + timedelta(days=days - 180)

    for number, days, amount in [
        ("D", 0, 100),
        ("B", 1, 1000000),
        ("A", 1, 100000),
        ("C", 5, 5000000),
        ("Z", -1, 1),
    ]:
        add_claim(session, account, number, receipt(days), amount)
    add_claim(session, account, "UNK-B", None, 10000)
    add_claim(session, account, "UNK-A", date(1900, 1, 1), 10000)
    add_claim(session, account, "CLOSED", receipt(0), 100, status="Denied - Final")
    full, _ = add_claim(session, account, "FULL", receipt(0), 100)
    over, _ = add_claim(session, account, "OVER", receipt(0), 100)
    source_paid, _ = add_claim(
        session, account, "PAID-SOURCE", receipt(10), 500, source_status="Paid"
    )
    partial, _ = add_claim(
        session, account, "PARTIAL", receipt(20), 1000, service=date(2026, 2, 1)
    )
    for i, (claim, amount, state) in enumerate(
        [
            (full, 100, "accepted"),
            (over, 101, "accepted"),
            (partial, 300, "accepted"),
            (partial, 200, "accepted"),
            (source_paid, 500, "unresolved"),
        ]
    ):
        session.add(
            Payment(
                account_id=account.id,
                claim_id=claim.id,
                source_claim_number=claim.external_number,
                raw_reference=f"p{i}",
                payment_date=today,
                amount_cents=amount,
                state=state,
            )
        )
    ambiguous, v = add_claim(session, account, "REVIEW", receipt(0), 200)
    session.add(
        ClaimVersion(
            claim_id=ambiguous.id,
            source_claim_number="REVIEW",
            source_created_at=v.source_created_at,
            patient_ref="PRIVATE-PATIENT",
            date_of_service=v.date_of_service,
            billed_amount_cents=300,
            expected_amount_cents=300,
            denial_date=v.denial_date,
            denial_received_date=v.denial_received_date,
            denial_reason="test",
            source_status="New",
        )
    )
    session.commit()
    items = work_today(session, today)
    assert [x.claim_number for x in items] == [
        "Z",
        "D",
        "B",
        "A",
        "C",
        "PAID-SOURCE",
        "PARTIAL",
        "UNK-A",
        "UNK-B",
        "REVIEW",
    ]
    by = {x.claim_number: x for x in items}
    assert by["Z"].deadline_state == "overdue"
    assert (
        by["PARTIAL"].outstanding_amount == "5.00"
        and by["PARTIAL"].recovered_amount == "5.00"
    )
    assert by["UNK-A"].appeal_deadline is None and by["UNK-B"].appeal_deadline is None
    assert (
        by["REVIEW"].outstanding_amount is None
        and by["REVIEW"].review_reason == "conflicting claim versions"
    )
    assert by["PAID-SOURCE"].outstanding_amount == "5.00"


def test_endpoint_auth_and_sample(env):
    session, _, user = env
    bootstrap(session, Path(__file__).resolve().parents[2] / "data")
    statements = []

    def observe(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(session.bind, "before_cursor_execute", observe)
    first = work_today(session, date(2026, 12, 14))
    assert len(statements) == 3
    assert [(i.account_id, i.claim_number) for i in first] == [
        (i.account_id, i.claim_number) for i in work_today(session, date(2026, 12, 14))
    ]
    with TestClient(app) as client:
        assert client.get("/claims/work-today").status_code == 401
        response = client.get(
            "/claims/work-today?as_of=2026-12-14",
            headers={"Authorization": f"Bearer {create_token(user.id)}"},
        )
        assert response.status_code == 200
        assert (
            "patient_ref" not in response.text
            and "PRIVATE-PATIENT" not in response.text
        )
        assert response.json()[0]["outstanding_amount"] == first[0].outstanding_amount


def test_endpoint_business_date_uses_configured_timezone(env, monkeypatch):
    from datetime import timezone

    import app.work_today as module

    session, account, user = env
    add_claim(session, account, "TIMEZONE", date(2026, 6, 17), 100)
    session.commit()

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(module, "datetime", FixedDatetime)
    monkeypatch.setattr(settings, "app_timezone", "America/Chicago")
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {create_token(user.id)}"}
        response = client.get("/claims/work-today", headers=headers)
        assert response.status_code == 200
        assert response.json()[0]["days_remaining"] == 1
        explicit = client.get("/claims/work-today?as_of=2026-12-14", headers=headers)
        assert explicit.json()[0]["days_remaining"] == 0
        monkeypatch.setattr(settings, "app_timezone", "Asia/Tokyo")
        assert (
            client.get("/claims/work-today", headers=headers).json()[0][
                "days_remaining"
            ]
            == 0
        )
        assert (
            client.get("/claims/work-today?as_of=2026-12-14", headers=headers).json()[
                0
            ]["days_remaining"]
            == 0
        )


def test_invalid_timezone_configuration_fails():
    from pydantic import ValidationError

    from app.config import Settings

    with pytest.raises(
        ValidationError, match="APP_TIMEZONE must be a valid IANA timezone"
    ):
        Settings(_env_file=None, app_timezone="Not/A_Timezone")
