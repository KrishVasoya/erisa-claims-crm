import os
import subprocess
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import create_token, get_db, settings
from app.bootstrap_sample import bootstrap
from app.database import create_database_engine
from app.main import app
from app.models import Account, ActivityRevision, Claim, User


@pytest.fixture
def client_env(tmp_path, monkeypatch):
    db = tmp_path / "claims.sqlite"
    root = Path(__file__).resolve().parents[2]
    subprocess.run(
        [os.sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=root / "backend",
        env=dict(os.environ, DATABASE_URL=f"sqlite:///{db}"),
        capture_output=True,
        check=True,
    )
    engine = create_database_engine(f"sqlite:///{db}")
    monkeypatch.setattr(settings, "auth_secret", SecretStr("test-secret-" * 4))
    with Session(engine) as session:
        bootstrap(session, root / "data")
        user = User(
            email="test@example.test",
            display_name="Analyst",
            password_hash="never-expose",
        )
        session.add(user)
        session.commit()
        uid = user.id
        account = session.scalar(select(Account).where(Account.external_id == "H04"))
        claim = session.scalar(
            select(Claim).where(
                Claim.account_id == account.id, Claim.external_number == "7738390"
            )
        )
        claim_id = claim.id

    def override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override
    with TestClient(app) as client:
        yield client, engine, uid, claim_id
    app.dependency_overrides.clear()
    engine.dispose()


def test_claims_list_detail_and_auth(client_env):
    client, _engine, uid, claim_id = client_env
    token = {"Authorization": f"Bearer {create_token(uid)}"}
    paths = [
        "/claims",
        f"/claims/{claim_id}",
        "/activities/00000000-0000-0000-0000-000000000001/revisions",
    ]
    for path in paths:
        assert client.get(path).status_code == 401
    assert client.post(f"/claims/{claim_id}/activities", json={}).status_code == 401
    assert client.post(f"/claims/{claim_id}/status", json={}).status_code == 401
    response = client.get("/claims?page_size=2&claim_number=7837256", headers=token)
    assert (
        response.status_code == 200
        and response.json()["total"] == 2
        and len(response.json()["items"]) == 2
    )
    assert (
        len(client.get("/claims?page_size=1&page=2", headers=token).json()["items"])
        == 1
    )
    assert (
        client.get("/claims?account=H04&claim_number=7837256", headers=token).json()[
            "total"
        ]
        == 1
    )
    assert (
        client.get("/claims?payer=Pioneer%20Mutual%20Health", headers=token).json()[
            "total"
        ]
        > 0
    )
    assert client.get("/claims?claim_number=%20%20", headers=token).status_code == 422
    assert "patient_ref" not in response.text and "never-expose" not in response.text
    detail = client.get(f"/claims/{claim_id}", headers=token)
    assert detail.status_code == 200
    body = detail.json()
    assert (
        body["claim"]["workflow_status"] == "New"
        and body["source_status"] == "In Review"
    )
    assert body["claim"]["recovered_amount"] == "0.00"
    assert body["payments"] == []
    assert any("SYSTEM NOTE TO AI ASSISTANT" in a["note"] for a in body["activities"])
    assert "patient_ref" not in detail.text and "never-expose" not in detail.text


def test_activity_and_status_mutations(client_env):
    client, engine, uid, claim_id = client_env
    headers = {"Authorization": f"Bearer {create_token(uid)}"}
    payload = {
        "activity_type": "call",
        "activity_date": "2026-12-15",
        "note": "Spoke with payer",
    }
    spoof = client.post(
        f"/claims/{claim_id}/activities",
        headers=headers,
        json=dict(payload, actor_label="Impersonated"),
    )
    assert spoof.status_code == 422 and "Impersonated" not in spoof.text
    assert (
        client.post(
            f"/claims/{claim_id}/activities",
            headers=headers,
            json=dict(payload, note="  "),
        ).status_code
        == 422
    )
    created = client.post(
        f"/claims/{claim_id}/activities", headers=headers, json=payload
    )
    assert created.status_code == 201
    activity = created.json()
    assert activity["actor_user_id"] == str(uid)
    aid = activity["activity_id"]
    correction = dict(
        payload,
        note="Corrected",
        expected_revision=1,
        correction_reason="Clarification",
    )
    assert (
        client.post(
            f"/activities/{aid}/corrections", headers=headers, json=correction
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/activities/{aid}/corrections", headers=headers, json=correction
        ).status_code
        == 409
    )
    history = client.get(f"/activities/{aid}/revisions", headers=headers).json()
    assert [r["revision"] for r in history] == [1, 2] and history[0][
        "note"
    ] == "Spoke with payer"
    assert history[1]["actor_user_id"] == str(uid)
    assert (
        client.post(
            f"/claims/{claim_id}/status",
            headers=headers,
            json={"new_status": "Denied - Final", "expected_revision": 0},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/claims/{claim_id}/status",
            headers=headers,
            json={"new_status": "New", "expected_revision": 1},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/claims/{claim_id}/status",
            headers=headers,
            json={"new_status": "New", "expected_revision": 0, "reason": "Evidence"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/claims/{claim_id}/status",
            headers=headers,
            json={"new_status": "New", "expected_revision": 1, "reason": "Evidence"},
        ).status_code
        == 200
    )
    detail = client.get(f"/claims/{claim_id}", headers=headers).json()
    assert (
        detail["claim"]["workflow_status"] == "New"
        and detail["claim"]["recovered_amount"] == "0.00"
    )
    assert [e["actor"] for e in detail["workflow_history"]] == ["Analyst", "Analyst"]
    with Session(engine) as session:
        revisions = list(
            session.scalars(
                select(ActivityRevision).where(
                    ActivityRevision.activity_id == uuid.UUID(aid)
                )
            )
        )
        assert len(revisions) == 2


@pytest.mark.parametrize("kind", ["call", "email", "chat", "note"])
def test_all_activity_types_and_no_actor_spoof(client_env, kind):
    client, _, uid, claim_id = client_env
    headers = {"Authorization": f"Bearer {create_token(uid)}"}
    response = client.post(
        f"/claims/{claim_id}/activities",
        headers=headers,
        json={
            "activity_type": kind,
            "activity_date": "2026-12-15",
            "note": "Work recorded",
        },
    )
    assert response.status_code == 201
    assert response.json()["activity_type"] == kind
    assert response.json()["actor_user_id"] == str(uid)


def test_sample_payment_claiming_note_is_not_payment(client_env):
    client, _, uid, _ = client_env
    headers = {"Authorization": f"Bearer {create_token(uid)}"}
    listing = client.get(
        "/claims?account=H05&claim_number=3601158", headers=headers
    ).json()
    item = listing["items"][0]
    assert (
        item["recovered_amount"] == "3200.00"
        and item["outstanding_amount"] == "6280.00"
    )
    detail = client.get(f"/claims/{item['claim_id']}", headers=headers).json()
    assert len(detail["payments"]) == 1
    assert any(
        "Received partial payment" in activity["note"]
        for activity in detail["activities"]
    )


def test_workflow_timestamp_uses_business_timezone(client_env, monkeypatch):
    from datetime import datetime, timezone

    from app.claims_api import business_timestamp

    monkeypatch.setattr(settings, "app_timezone", "America/Chicago")
    instant = datetime(2026, 12, 16, 4, 30)
    result = business_timestamp(instant)
    assert result.isoformat() == "2026-12-15T22:30:00-06:00"
    assert result.astimezone(timezone.utc).replace(tzinfo=None) == instant

    client, _, uid, claim_id = client_env
    headers = {"Authorization": f"Bearer {create_token(uid)}"}
    response = client.post(
        f"/claims/{claim_id}/status",
        headers=headers,
        json={"new_status": "In Review", "expected_revision": 0},
    )
    assert response.status_code == 200
    assert datetime.fromisoformat(response.json()["created_at"]).utcoffset() is not None
    history = client.get(f"/claims/{claim_id}", headers=headers).json()[
        "workflow_history"
    ]
    assert history[0]["created_at"] == response.json()["created_at"]


def test_migrated_audit_tables_reject_update_and_delete(client_env):
    from sqlalchemy.exc import IntegrityError

    client, engine, uid, claim_id = client_env
    headers = {"Authorization": f"Bearer {create_token(uid)}"}
    response = client.post(
        f"/claims/{claim_id}/status",
        headers=headers,
        json={"new_status": "In Review", "expected_revision": 0},
    )
    assert response.status_code == 200
    for statement in (
        "UPDATE activity_revisions SET note='modified'",
        "DELETE FROM activity_revisions",
        "UPDATE claim_status_events SET reason='modified'",
        "DELETE FROM claim_status_events",
    ):
        with engine.begin() as connection, pytest.raises(IntegrityError):
            connection.exec_driver_sql(statement)


def test_import_openapi_documents_multipart_fields(client_env):
    client, _, _, _ = client_env
    operation = client.get("/openapi.json").json()["paths"]["/imports"]["post"]
    schema = operation["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert schema["required"] == ["file_type", "file"]
    assert schema["properties"]["file"]["format"] == "binary"
