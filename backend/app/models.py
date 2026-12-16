from __future__ import annotations

import unicodedata
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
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

    workflow_status: Mapped[str] = mapped_column(
        String,
        CheckConstraint(
            "workflow_status IN ('New', 'In Review', 'Appealed', 'Denied - Final')",
            name="ck_claims_workflow_status",
        ),
        nullable=False,
        default="New",
        server_default="New",
    )
    workflow_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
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


class Payment(Base):
    """Canonical payment identity; source observations will have separate provenance.

    Account plus normalized nonblank reference is unique. Conflicting incoming rows
    require quarantine as import issues, never a second canonical payment. Blank
    references normalize to NULL, allowing multiple unidentified observations.
    """

    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint(
            "account_id", "normalized_reference", name="uq_payments_account_reference"
        ),
        Index("ix_payments_claim_id", "claim_id"),
        CheckConstraint(
            "amount_cents >= 0 AND typeof(amount_cents) = 'integer'",
            name="ck_payments_amount_nonnegative",
        ),
        CheckConstraint(
            "state IN ('unresolved', 'accepted', 'conflict')", name="ck_payments_state"
        ),
        CheckConstraint(
            "state != 'accepted' OR (claim_id IS NOT NULL AND normalized_reference IS NOT NULL)",
            name="ck_payments_accepted_resolved",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id"), nullable=False
    )
    claim_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("claims.id"))  # noqa: UP045
    source_claim_number: Mapped[str] = mapped_column(String, nullable=False)
    raw_reference: Mapped[str] = mapped_column(String, nullable=False)
    normalized_reference: Mapped[Optional[str]] = mapped_column(String)  # noqa: UP045
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount_cents: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), nullable=False
    )
    state: Mapped[str] = mapped_column(
        String, nullable=False, default="unresolved", server_default="unresolved"
    )

    @property
    def amount(self) -> Decimal:
        return cents_to_dollars(self.amount_cents)

    @amount.setter
    def amount(self, value: Decimal) -> None:
        self.amount_cents = dollars_to_cents(value)


@event.listens_for(Payment, "before_insert")
@event.listens_for(Payment, "before_update")
def validate_payment(mapper, connection, payment: Payment) -> None:
    from app.payment_rules import normalize_payment_reference

    payment.normalized_reference = normalize_payment_reference(payment.raw_reference)
    if payment.claim_id is not None:
        from sqlalchemy import select

        account_id = connection.execute(
            select(Claim.account_id).where(Claim.id == payment.claim_id)
        ).scalar_one_or_none()
        if account_id != payment.account_id:
            raise ValueError("Payment claim must belong to its account")


class Activity(Base):
    __tablename__ = "activities"
    __table_args__ = (
        UniqueConstraint(
            "claim_id",
            "source_system",
            "source_activity_id",
            name="uq_activities_source_identity",
        ),
        CheckConstraint(
            "(source_system IS NULL AND source_activity_id IS NULL) OR (source_system IS NOT NULL AND length(trim(source_system)) > 0 AND source_activity_id IS NOT NULL AND length(trim(source_activity_id)) > 0)",
            name="ck_activities_source_identity",
        ),
        Index("ix_activities_claim_id", "claim_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    claim_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("claims.id"), nullable=False)
    source_system: Mapped[Optional[str]] = mapped_column(String)  # noqa: UP045
    source_activity_id: Mapped[Optional[str]] = mapped_column(String)  # noqa: UP045


class ActivityRevision(Base):
    __tablename__ = "activity_revisions"
    __table_args__ = (
        UniqueConstraint(
            "activity_id", "revision", name="uq_activity_revisions_number"
        ),
        CheckConstraint("revision >= 1", name="ck_activity_revisions_positive"),
        CheckConstraint(
            "revision = 1 OR (correction_reason IS NOT NULL AND length(trim(correction_reason)) > 0)",
            name="ck_activity_revisions_reason",
        ),
        CheckConstraint(
            "length(trim(actor_label)) > 0", name="ck_activity_revisions_actor"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    activity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("activities.id"), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    activity_type: Mapped[str] = mapped_column(String, nullable=False)
    source_type: Mapped[str] = mapped_column(String, nullable=False)
    note: Mapped[str] = mapped_column(String, nullable=False)
    activity_date: Mapped[date] = mapped_column(Date, nullable=False)
    actor_label: Mapped[str] = mapped_column(String, nullable=False)
    actor_kind: Mapped[str] = mapped_column(String, nullable=False)
    actor_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id"))  # noqa: UP045
    correction_reason: Mapped[Optional[str]] = mapped_column(String)  # noqa: UP045
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


def normalize_email(value: str) -> str:
    email = value.strip().casefold()
    if not email or "@" not in email:
        raise ValueError("A valid email is required")
    return email


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("email", name="uq_users_email"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    password_hash: Mapped[str] = mapped_column(String, nullable=False)
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    @validates("email")
    def validate_email(self, key: str, value: str) -> str:
        return normalize_email(value)


class ClaimStatusEvent(Base):
    __tablename__ = "claim_status_events"
    __table_args__ = (
        UniqueConstraint(
            "claim_id", "revision", name="uq_claim_status_events_revision"
        ),
        CheckConstraint(
            "previous_status IN ('New', 'In Review', 'Appealed', 'Denied - Final')",
            name="ck_status_event_previous",
        ),
        CheckConstraint(
            "new_status IN ('New', 'In Review', 'Appealed', 'Denied - Final')",
            name="ck_status_event_new",
        ),
        CheckConstraint("previous_status != new_status", name="ck_status_event_change"),
        CheckConstraint(
            "previous_status != 'Denied - Final' OR (new_status = 'New' AND reason IS NOT NULL AND length(trim(reason)) > 0)",
            name="ck_status_event_reopen_reason",
        ),
        CheckConstraint("revision > 0", name="ck_status_event_revision"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    claim_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("claims.id"), nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_status: Mapped[str] = mapped_column(String, nullable=False)
    new_status: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(String)  # noqa: UP045
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class ImportRun(Base):
    __tablename__ = "import_runs"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    actor_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id"))  # noqa: UP045
    file_type: Mapped[str] = mapped_column(String, nullable=False)
    filename: Mapped[str] = mapped_column(String, nullable=False)
    file_hash: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)  # noqa: UP045
    total: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    accepted: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    rejected: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    duplicates: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    conflicts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    warnings: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    error: Mapped[Optional[str]] = mapped_column(String)  # noqa: UP045


class ImportRow(Base):
    __tablename__ = "import_rows"
    __table_args__ = (
        UniqueConstraint("run_id", "row_number", name="uq_import_rows_run_number"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("import_runs.id"), nullable=False
    )
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    outcome: Mapped[str] = mapped_column(String, nullable=False)
    issues: Mapped[str] = mapped_column(String, nullable=False, default="[]")
    account_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("accounts.id"))  # noqa: UP045
    claim_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(  # noqa: UP045
        ForeignKey("claim_versions.id")
    )

    payment_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("payments.id"))  # noqa: UP045
    activity_id: Mapped[Optional[uuid.UUID]] = mapped_column(  # noqa: UP045
        ForeignKey("activities.id")
    )
