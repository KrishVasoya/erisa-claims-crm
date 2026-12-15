from __future__ import annotations

import unicodedata
import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, UniqueConstraint, Uuid, event, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def normalize_payer_name(name: str | None) -> str | None:
    """Return a conservative matching key, or None for an unknown name."""
    if name is None:
        return None
    normalized = " ".join(unicodedata.normalize("NFC", name).split()).casefold()
    return normalized or None


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (UniqueConstraint("external_id", name="uq_accounts_external_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    external_id: Mapped[str] = mapped_column(String, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    city: Mapped[str] = mapped_column(String, nullable=False)
    state: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class Payer(Base):
    __tablename__ = "payers"
    __table_args__ = (
        UniqueConstraint("normalized_key", name="uq_payers_normalized_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    normalized_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


@event.listens_for(Payer, "before_insert")
@event.listens_for(Payer, "before_update")
def set_payer_key(mapper, connection, payer: Payer) -> None:
    key = normalize_payer_name(payer.display_name)
    if key is None:
        raise ValueError("A payer must have a nonblank display name")
    payer.normalized_key = key
