import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import get_db
from app.config import settings
from app.database import Base, create_database_engine
from app.importer import import_file
from app.main import app
from app.models import Account, Claim, ImportRow, ImportRun
from app.seed import seed_user

DATA = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(settings, "auth_secret", SecretStr("test-key-" * 5))

    def override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override
    with Session(engine) as session:
        user = seed_user(
            session, "test@example.test", "Test Analyst", "password-123456"
        )
        user_id = user.id
    with TestClient(app) as client:
        token = client.post(
            "/auth/login",
            json={"email": "test@example.test", "password": "password-123456"},
        ).json()["access_token"]
        yield client, engine, {"Authorization": f"Bearer {token}"}, user_id
    app.dependency_overrides.clear()
    engine.dispose()


def send(client, headers, kind, data, filename="input.csv"):
    return client.post(
        "/imports",
        headers=headers,
        data={"file_type": kind},
        files={"file": (filename, data, "text/csv")},
    )


def test_auth_and_four_files_and_replay(env):
    client, engine, headers, user_id = env
    assert client.get("/imports").status_code == 401
    assert send(client, {}, "accounts", b"").status_code == 401
    initial = {}
    for kind in ("accounts", "claims", "payments", "activities"):
        data = (DATA / f"{kind}.csv").read_bytes()
        result = send(client, headers, kind, data).json()
        assert result["status"] == "completed"
        initial[kind] = result
        assert result["analyst"] == "Test Analyst"
        assert "fingerprint" not in json.dumps(result)
        assert "patient_ref" not in json.dumps(result)
        assert "raw_json" not in json.dumps(result)
        assert "PT-" not in json.dumps(result)
    for kind in ("accounts", "claims", "payments", "activities"):
        result = send(client, headers, kind, (DATA / f"{kind}.csv").read_bytes()).json()
        assert result["duplicates"] > 0
        assert result["accepted"] == 0
    history = client.get("/imports", headers=headers).json()
    assert len(history) == 8
    assert "issues" not in history[0] and "fingerprint" not in json.dumps(history)
    with Session(engine) as session:
        assert all(
            run.actor_user_id == user_id for run in session.scalars(select(ImportRun))
        )
        assert "raw_json" not in ImportRow.__table__.columns
        assert session.scalar(select(func.count()).select_from(Claim)) > 0


def test_validation_privacy_and_cli_attribution(env, monkeypatch):
    client, engine, headers, _ = env
    assert send(client, headers, "bad", b"x").status_code == 400
    assert send(client, headers, "accounts", b"").status_code == 400
    assert send(client, headers, "accounts", b"a", "evil.txt").status_code == 400
    monkeypatch.setattr(settings, "import_max_bytes", 100)
    assert send(client, headers, "accounts", b"x" * 101).status_code == 413
    monkeypatch.setattr(settings, "import_max_bytes", 5242880)
    bad = send(client, headers, "claims", b"bad,header\nPRIVATE-PATIENT,SECRET").json()
    assert bad["status"] == "failed" and bad["error"] == "Incompatible CSV headers"
    assert "PRIVATE-PATIENT" not in json.dumps(bad)
    data = b"account_id,hospital_name,city,state\n,PRIVATE-PATIENT,SECRET,TX\n"
    result = send(client, headers, "accounts", data, "../../evil.csv").json()
    assert result["filename"] == "evil.csv"
    assert result["rejected"] == 1
    assert "PRIVATE-PATIENT" not in json.dumps(result) and "SECRET" not in json.dumps(
        result
    )
    malformed = b'account_id,hospital_name,city,state\n"unterminated'
    assert send(client, headers, "accounts", malformed).json()["status"] == "failed"
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Account)) == 0
        run = import_file(
            session, "accounts", "cli.csv", b"account_id,hospital_name,city,state\n"
        )
        assert run.actor_user_id is None


def test_activity_note_and_partial_malformed_import_are_safe(env):
    client, engine, headers, _ = env
    account_file = (DATA / "accounts.csv").read_bytes()
    assert (
        send(client, headers, "accounts", account_file).json()["status"] == "completed"
    )
    note = "PRIVATE-PATIENT secret payer call text"
    body = (
        "account_id,claim_number,activity_date,type,author,note\n"
        f"H01,nonexistent,2026-12-14,call,Author,{note}\n"
    ).encode()
    result = send(client, headers, "activities", body).json()
    assert result["rejected"] == 1
    assert note not in json.dumps(result)
    partial = (
        b'account_id,hospital_name,city,state\nX01,Hospital,City,TX\n"unterminated'
    )
    result = send(client, headers, "accounts", partial).json()
    assert result["status"] == "failed" and result["accepted"] == 1
    assert result["error"] == "Malformed CSV syntax; import stopped"
    with Session(engine) as session:
        assert (
            session.scalar(select(Account).where(Account.external_id == "X01"))
            is not None
        )
