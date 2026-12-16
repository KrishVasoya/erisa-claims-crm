from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Activity, ActivityRevision


def normalize_activity_type(value: str) -> str:
    """Preserve unfamiliar types as unknown; source_type retains the original."""
    normalized = value.strip().casefold()
    return normalized if normalized in {"call", "email", "chat", "note"} else "unknown"


def create_activity(
    session: Session,
    *,
    claim_id: UUID,
    activity_date: date,
    source_type: str,
    note: str,
    actor_label: str,
    actor_kind: str,
    source_system: str | None = None,
    source_activity_id: str | None = None,
    actor_user_id: UUID | None = None,
) -> Activity:
    if not actor_label.strip() or actor_kind not in {"source", "human"}:
        raise ValueError("A source or human actor label is required")
    activity = Activity(
        claim_id=claim_id,
        source_system=source_system,
        source_activity_id=source_activity_id,
    )
    session.add(activity)
    session.flush()
    session.add(
        ActivityRevision(
            activity_id=activity.id,
            revision=1,
            source_type=source_type,
            activity_type=normalize_activity_type(source_type),
            note=note,
            activity_date=activity_date,
            actor_label=actor_label,
            actor_kind=actor_kind,
            actor_user_id=actor_user_id,
        )
    )
    session.flush()
    return activity


def current_revision(session: Session, activity_id: UUID) -> ActivityRevision | None:
    return session.scalar(
        select(ActivityRevision)
        .where(ActivityRevision.activity_id == activity_id)
        .order_by(ActivityRevision.revision.desc())
        .limit(1)
    )


def correct_activity(
    session: Session,
    *,
    activity_id: UUID,
    expected_revision: int,
    activity_date: date,
    source_type: str,
    note: str,
    actor_label: str,
    correction_reason: str,
    actor_user_id: UUID | None = None,
) -> ActivityRevision:
    if not actor_label.strip() or not correction_reason.strip():
        raise ValueError("A human actor and correction reason are required")
    current = current_revision(session, activity_id)
    if current is None or current.revision != expected_revision:
        raise ValueError("Activity is missing or revision is stale")
    revision = ActivityRevision(
        activity_id=activity_id,
        revision=current.revision + 1,
        source_type=source_type,
        activity_type=normalize_activity_type(source_type),
        note=note,
        activity_date=activity_date,
        actor_label=actor_label,
        actor_kind="human",
        actor_user_id=actor_user_id,
        correction_reason=correction_reason,
    )
    session.add(revision)
    session.flush()
    return revision
