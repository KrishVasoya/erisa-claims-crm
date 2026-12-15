from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Claim, ClaimStatusEvent, User

ACTIVE_STATUSES = frozenset({"New", "In Review", "Appealed"})
FINAL = "Denied - Final"


def transition_claim(
    session: Session,
    *,
    claim_id: UUID,
    actor: User,
    new_status: str,
    expected_revision: int,
    reason: str | None = None,
) -> ClaimStatusEvent:
    """Write status and audit atomically; caller must supply an authenticated user."""
    if not isinstance(actor, User) or actor.id is None:
        raise ValueError("An authenticated user is required")
    # SQLite legacy transaction mode does not begin a transaction for SELECT.
    # Ensure the savepoint is nested in a real transaction that callers can roll back.
    connection = session.connection()
    if (
        connection.dialect.name == "sqlite"
        and not connection.connection.driver_connection.in_transaction
    ):
        connection.exec_driver_sql("BEGIN")
    with session.begin_nested():
        active = session.scalar(select(User.active).where(User.id == actor.id))
        if active is not True:
            raise ValueError("An active user is required")
        claim = session.get(Claim, claim_id, populate_existing=True)
        if claim is None or claim.workflow_revision != expected_revision:
            raise ValueError("Claim is missing or workflow revision is stale")
        previous = claim.workflow_status
        if previous == FINAL:
            if new_status != "New" or reason is None or not reason.strip():
                raise ValueError("Reopening requires New status and a reason")
        elif (
            previous not in ACTIVE_STATUSES
            or new_status not in ACTIVE_STATUSES | {FINAL}
            or new_status == previous
        ):
            raise ValueError("Invalid workflow transition")
        result = session.execute(
            update(Claim)
            .where(
                Claim.id == claim_id,
                Claim.workflow_status == previous,
                Claim.workflow_revision == expected_revision,
            )
            .values(workflow_status=new_status, workflow_revision=expected_revision + 1)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            raise ValueError("Workflow revision is stale")
        event = ClaimStatusEvent(
            claim_id=claim_id,
            actor_id=actor.id,
            previous_status=previous,
            new_status=new_status,
            revision=expected_revision + 1,
            reason=reason,
        )
        session.add(event)
        session.flush()
        session.expire(claim, ["workflow_status", "workflow_revision"])
    return event
