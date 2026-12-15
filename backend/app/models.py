from __future__ import annotations

import unicodedata
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    event,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.database import Base
from app.money import cents_to_dollars, dollars_to_cents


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


def normalize_claim_number(value: str) -> str:
    """Trim only outer whitespace; preserve case, punctuation, and leading zeroes."""
    value = value.strip()
    if not value:
        raise ValueError("Claim number must not be blank")
    return value


class Claim(Base):
    __tablename__ = "claims"
    __table_args__ = (
        UniqueConstraint(
            "account_id", "external_number", name="uq_claims_account_number"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id"), nullable=False
    )
    external_number: Mapped[str] = mapped_column(
        String(collation="BINARY"), nullable=False
    )

    @validates("external_number")
    def validate_external_number(self, key: str, value: str) -> str:
        return normalize_claim_number(value)


class ClaimVersion(Base):
    __tablename__ = "claim_versions"
    __table_args__ = (
        Index(
            "ix_claim_versions_claim_source_created_at", "claim_id", "source_created_at"
        ),
        Index("ix_claim_versions_payer_id", "payer_id"),
        CheckConstraint(
            "billed_amount_cents >= 0 AND typeof(billed_amount_cents) = 'integer'",
            name="ck_claim_versions_billed_nonnegative",
        ),
        CheckConstraint(
            "expected_amount_cents >= 0 AND typeof(expected_amount_cents) = 'integer'",
            name="ck_claim_versions_expected_nonnegative",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    claim_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("claims.id"), nullable=False)
    source_created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    source_claim_number: Mapped[str] = mapped_column(String, nullable=False)
    patient_ref: Mapped[str] = mapped_column(String, nullable=False)
    payer_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("payers.id"))  # noqa: UP045
    source_payer_name: Mapped[Optional[str]] = mapped_column(String)  # noqa: UP045
    date_of_service: Mapped[date] = mapped_column(Date, nullable=False)
    billed_amount_cents: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), nullable=False
    )
    expected_amount_cents: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), nullable=False
    )
    denial_date: Mapped[date] = mapped_column(Date, nullable=False)
    denial_received_date: Mapped[Optional[date]] = mapped_column(Date)  # noqa: UP045
    denial_reason: Mapped[str] = mapped_column(String, nullable=False)
    source_status: Mapped[str] = mapped_column(String, nullable=False)
    next_follow_up: Mapped[Optional[date]] = mapped_column(Date)  # noqa: UP045

    @property
    def billed_amount(self) -> Decimal:
        return cents_to_dollars(self.billed_amount_cents)

    @billed_amount.setter
    def billed_amount(self, value: Decimal) -> None:
        self.billed_amount_cents = dollars_to_cents(value)

    @property
    def expected_amount(self) -> Decimal:
        return cents_to_dollars(self.expected_amount_cents)

    @expected_amount.setter
    def expected_amount(self, value: Decimal) -> None:
        self.expected_amount_cents = dollars_to_cents(value)
