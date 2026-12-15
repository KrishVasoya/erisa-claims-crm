from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta

from app.models import ClaimVersion


class ConflictingClaimVersions(ValueError):
    """The latest timestamp has materially different source facts."""


def appeal_deadline(denial_received_date: date | None) -> date | None:
    return denial_received_date + timedelta(days=180) if denial_received_date else None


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
