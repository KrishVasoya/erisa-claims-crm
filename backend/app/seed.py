"""Create one local analyst explicitly: python -m app.seed."""

import getpass
import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.database import SessionLocal
from app.models import User, normalize_email


def seed_user(session: Session, email: str, display_name: str, password: str) -> User:
    email = normalize_email(email)
    existing = session.scalar(select(User).where(User.email == email))
    if existing:
        return existing
    if not display_name.strip() or len(password) < 12:
        raise ValueError(
            "Provide a display name and a password of at least 12 characters"
        )
    user = User(
        email=email,
        display_name=display_name.strip(),
        password_hash=hash_password(password),
    )
    session.add(user)
    session.commit()
    return user


def main() -> None:
    email = os.environ.get("SEED_EMAIL", "analyst@example.test")
    name = os.environ.get("SEED_DISPLAY_NAME", "Local Analyst")
    password = getpass.getpass("Local analyst password: ")
    with SessionLocal() as session:
        seed_user(session, email, name, password)
    print("Local analyst is ready.")


if __name__ == "__main__":
    main()
