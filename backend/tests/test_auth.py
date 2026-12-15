import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import create_token, get_db, hash_password, settings, verify_password
from app.database import Base, create_database_engine
from app.main import app
from app.models import User
from app.seed import seed_user


@pytest.fixture
def auth_env(tmp_path, monkeypatch):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'auth.sqlite'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(settings, "auth_secret", SecretStr("test-key-" * 5))

    def override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override
    with Session(engine) as session:
        user = seed_user(
            session, " Analyst@Example.Test ", "Analyst", "local-password-123"
        )
        user_id = user.id
    with TestClient(app) as client:
        yield client, engine, user_id
    app.dependency_overrides.clear()
    engine.dispose()


def test_user_hash_normalization_and_seed(auth_env):
    _, engine, user_id = auth_env
    with Session(engine) as session:
        user = session.get(User, user_id)
        assert user.email == "analyst@example.test"
        assert user.password_hash != "local-password-123"
        assert user.password_hash.startswith("$argon2id$")
        assert verify_password("local-password-123", user.password_hash)
        assert not verify_password("wrong", user.password_hash)
        assert (
            seed_user(session, "ANALYST@example.test", "Other", "irrelevant-pass").id
            == user_id
        )
        session.add(
            User(
                email="ANALYST@example.test",
                display_name="Duplicate",
                password_hash=hash_password("another-password"),
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_authentication_endpoints(auth_env):
    client, engine, user_id = auth_env
    login = client.post(
        "/auth/login",
        json={"email": " ANALYST@EXAMPLE.TEST ", "password": "local-password-123"},
    )
    assert login.status_code == 200
    assert "password_hash" not in login.text and "local-password-123" not in login.text
    token = login.json()["access_token"]
    profile = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert profile.status_code == 200
    assert profile.json() == {
        "id": str(user_id),
        "email": "analyst@example.test",
        "display_name": "Analyst",
    }
    assert "password_hash" not in profile.text
    bad = client.post(
        "/auth/login", json={"email": "analyst@example.test", "password": "incorrect"}
    )
    unknown = client.post(
        "/auth/login", json={"email": "unknown@example.test", "password": "incorrect"}
    )
    assert (
        bad.status_code == unknown.status_code == 401 and bad.json() == unknown.json()
    )
    assert client.get("/auth/me").status_code == 401
    assert (
        client.get(
            "/auth/me", headers={"Authorization": "Bearer malformed"}
        ).status_code
        == 401
    )
    invalid = jwt.encode(
        {"sub": str(user_id), "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        "wrong-key-" * 5,
        algorithm="HS256",
    )
    expired = create_token(user_id, now=datetime.now(timezone.utc) - timedelta(days=1))
    absent = create_token(uuid.uuid4())
    for value in (invalid, expired, absent):
        assert (
            client.get(
                "/auth/me", headers={"Authorization": f"Bearer {value}"}
            ).status_code
            == 401
        )
    with Session(engine) as session:
        user = session.get(User, user_id)
        user.active = False
        session.commit()
    assert (
        client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code
        == 401
    )
    assert (
        client.post(
            "/auth/login",
            json={"email": "analyst@example.test", "password": "local-password-123"},
        ).status_code
        == 401
    )
