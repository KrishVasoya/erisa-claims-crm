from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from enum import Enum

from app.models import ClaimVersion


class ConflictingClaimVersions(ValueError):
    """The latest timestamp has materially different source facts."""


class ReceiptDateValidity(str, Enum):
    USABLE = "usable"
    MISSING = "missing"
    UNRELIABLE = "unreliable"


def receipt_date_validity(
    denial_date: date | None, received_date: date | None
) -> ReceiptDateValidity:
    if received_date is None:
        return ReceiptDateValidity.MISSING
    if denial_date is None or received_date < denial_date:
        return ReceiptDateValidity.UNRELIABLE
    return ReceiptDateValidity.USABLE


def appeal_deadline(version: ClaimVersion) -> date | None:
    """Compute only from a receipt date validated against its denial date."""
    if (
        receipt_date_validity(version.denial_date, version.denial_received_date)
        != ReceiptDateValidity.USABLE
    ):
        return None
    return version.denial_received_date + timedelta(days=180)


def authoritative_version(versions: Sequence[ClaimVersion]) -> ClaimVersion | None:
    """Select among versions of one claim; reject conflicting latest timestamps."""
    if not versions:
        return None
    if len({version.claim_id for version in versions}) != 1:
        raise ValueError("Versions must belong to the same claim")
    latest = max(version.source_created_at for version in versions)
    candidates = [
        version for version in versions if version.source_created_at == latest
    ]
    fields = (
        "patient_ref",
        "payer_id",
        "date_of_service",
        "billed_amount",
        "expected_amount",
        "denial_date",
        "denial_received_date",
        "denial_reason",
        "source_status",
        "next_follow_up",
    )
    facts = {
        tuple(getattr(version, field) for field in fields) for version in candidates
    }
    if len(facts) != 1:
        raise ConflictingClaimVersions("Latest source timestamp has conflicting facts")
    return min(candidates, key=lambda version: str(version.id))
