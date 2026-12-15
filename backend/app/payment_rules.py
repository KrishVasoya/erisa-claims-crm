from __future__ import annotations

import unicodedata
from enum import Enum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Claim, Payment, normalize_claim_number


class PaymentClassification(str, Enum):
    NEW = "new"
    DUPLICATE = "duplicate"
    CONFLICT = "conflict"
    UNIDENTIFIED = "unidentified"


def normalize_payment_reference(reference: str | None) -> str | None:
    if reference is None:
        return None
    return unicodedata.normalize("NFC", reference).strip().casefold() or None


def resolve_claim(
    session: Session, account_id, source_claim_number: str
) -> Claim | None:
    """Match only the exact, trimmed identifier inside the specified account."""
    return session.scalar(
        select(Claim).where(
            Claim.account_id == account_id,
            Claim.external_number == normalize_claim_number(source_claim_number),
        )
    )


def classify_payment(
    existing: Payment | None, candidate: Payment
) -> PaymentClassification:
    """Classify one observation against its account/reference identity."""
    key = normalize_payment_reference(candidate.raw_reference)
    if key is None:
        return PaymentClassification.UNIDENTIFIED
    if existing is None:
        return PaymentClassification.NEW
    if (
        existing.account_id != candidate.account_id
        or normalize_payment_reference(existing.raw_reference) != key
    ):
        raise ValueError("Existing payment must have the same account and reference")
    same_claim = (
        existing.claim_id == candidate.claim_id
        if existing.claim_id is not None and candidate.claim_id is not None
        else existing.claim_id is None
        and candidate.claim_id is None
        and normalize_claim_number(existing.source_claim_number)
        == normalize_claim_number(candidate.source_claim_number)
    )
    if (
        same_claim
        and existing.payment_date == candidate.payment_date
        and existing.amount_cents == candidate.amount_cents
    ):
        return PaymentClassification.DUPLICATE
    return PaymentClassification.CONFLICT
