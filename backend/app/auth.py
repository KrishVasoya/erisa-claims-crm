from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models import User, normalize_email

router = APIRouter(prefix="/auth")
bearer = HTTPBearer(auto_error=False)
hasher = PasswordHasher()
# Equalize the expensive password-verification path for unknown users.
DUMMY_HASH = hasher.hash("dummy-password-never-valid")


def hash_password(password: str) -> str:
    return hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def signing_secret() -> str:
    if (
        settings.auth_secret is None
        or len(settings.auth_secret.get_secret_value()) < 32
    ):
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    return settings.auth_secret.get_secret_value()


def create_token(user_id: uuid.UUID, *, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user_id),
            "exp": now + timedelta(minutes=settings.auth_token_minutes),
        },
        signing_secret(),
        algorithm="HS256",
    )


def get_db():
    with SessionLocal() as session:
        yield session


def unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer),  # noqa: UP045, B008
    session: Session = Depends(get_db),  # noqa: B008
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized()
    try:
        payload = jwt.decode(
            credentials.credentials,
            signing_secret(),
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]},
        )
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, ValueError, TypeError, KeyError):
        raise unauthorized() from None
    user = session.get(User, user_id)
    if user is None or not user.active:
        raise unauthorized()
    return user


class LoginRequest(BaseModel):
    email: str
    password: SecretStr


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    display_name: str


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, session: Session = Depends(get_db)):  # noqa: B008
    try:
        email = normalize_email(body.email)
    except ValueError:
        email = ""
    user = session.scalar(select(User).where(User.email == email))
    valid = verify_password(
        body.password.get_secret_value(), user.password_hash if user else DUMMY_HASH
    )
    if not user or not valid or not user.active:
        raise unauthorized()
    return TokenResponse(access_token=create_token(user.id))


@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(get_current_user)):  # noqa: B008
    return user
