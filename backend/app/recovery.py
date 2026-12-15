from __future__ import annotations

from collections.abc import Iterable, Sequence
from uuid import UUID

from app.claim_rules import authoritative_version
from app.models import ClaimVersion, Payment


def recovered_cents(claim_id: UUID, payments: Iterable[Payment]) -> int:
    """Sum accepted payments explicitly resolved to this persisted claim."""
    if claim_id is None:
        raise ValueError("A claim ID is required")
    return sum(
        payment.amount_cents
        for payment in payments
        if payment.claim_id == claim_id and payment.state == "accepted"
    )


def _expected_cents(claim_id: UUID, versions: Sequence[ClaimVersion]) -> int:
    if claim_id is None:
        raise ValueError("A claim ID is required")
    if any(version.claim_id != claim_id for version in versions):
        raise ValueError("Versions must belong to the requested claim")
    current = authoritative_version(versions)
    if current is None:
        raise ValueError("An authoritative claim version is required")
    return current.expected_amount_cents


def outstanding_cents(
    claim_id: UUID, versions: Sequence[ClaimVersion], payments: Iterable[Payment]
) -> int:
    expected = _expected_cents(claim_id, versions)
    return max(expected - recovered_cents(claim_id, payments), 0)


def financially_paid(
    claim_id: UUID, versions: Sequence[ClaimVersion], payments: Iterable[Payment]
) -> bool:
    """A zero expected amount is no balance, not evidence of payment."""
    expected = _expected_cents(claim_id, versions)
    return expected > 0 and recovered_cents(claim_id, payments) >= expected
