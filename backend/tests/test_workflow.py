import os
import subprocess
import uuid
from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.activity_rules import create_activity
from app.database import create_database_engine
from app.models import Account, Claim, ClaimStatusEvent, ClaimVersion, User
from app.recovery import outstanding_cents, recovered_cents
from app.workflow import transition_claim


@pytest.fixture
def env(tmp_path):
    db = tmp_path / "workflow.sqlite"
    subprocess.run(
        [os.sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=Path(__file__).resolve().parents[1],
        env=dict(os.environ, DATABASE_URL=f"sqlite:///{db}"),
        capture_output=True,
        check=True,
    )
    engine = create_database_engine(f"sqlite:///{db}")
    with Session(engine) as session:
        account = Account(external_id="H01", name="Hospital", city="Plano", state="TX")
        user = User(
            email="analyst@example.test", display_name="Analyst", password_hash="hash"
        )
        session.add_all([account, user])
        session.flush()
        claim = Claim(account_id=account.id, external_number="123")
        session.add(claim)
        session.commit()
        yield session, claim, user
    engine.dispose()


def transition(session, claim, actor, target, reason=None):
    return transition_claim(
        session,
        claim_id=claim.id,
        actor=actor,
        new_status=target,
        expected_revision=claim.workflow_revision,
        reason=reason,
    )


def test_workflow_history_and_immutability(env):
    session, claim, actor = env
    assert claim.workflow_status == "New" and claim.workflow_revision == 0
    transition(session, claim, actor, "In Review")
    transition(session, claim, actor, "Appealed")
    final = transition(session, claim, actor, "Denied - Final")
    assert claim.workflow_status == "Denied - Final" and final.actor_id == actor.id
    for reason in (None, " \t "):
        with pytest.raises(ValueError):
            transition(session, claim, actor, "New", reason)
    with pytest.raises(ValueError):
        transition(session, claim, actor, "Appealed", "reason")
    assert claim.workflow_status == "Denied - Final"
    reopened = transition(session, claim, actor, "New", "New evidence")
    session.commit()
    history = list(
        session.scalars(select(ClaimStatusEvent).order_by(ClaimStatusEvent.revision))
    )
    assert [item.revision for item in history] == [1, 2, 3, 4]
    assert (
        reopened.reason == "New evidence"
        and reopened.actor_id == actor.id
        and reopened.created_at is not None
    )
    assert claim.workflow_status == "New"
    with pytest.raises(IntegrityError, match="immutable"):
        session.execute(
            update(ClaimStatusEvent)
            .where(ClaimStatusEvent.id == final.id)
            .values(reason="changed")
        )
    session.rollback()
    with pytest.raises(IntegrityError, match="immutable"):
        session.execute(delete(ClaimStatusEvent).where(ClaimStatusEvent.id == final.id))
    session.rollback()


def test_source_and_notes_do_not_change_workflow(env):
    session, claim, _actor = env
    for status in ("Paid", "Denied - Final"):
        version = ClaimVersion(
            claim_id=claim.id,
            source_claim_number="123",
            source_created_at=datetime(2026, 1, 1),
            patient_ref="PT",
            date_of_service=date(2026, 1, 1),
            billed_amount_cents=100,
            expected_amount_cents=100,
            denial_date=date(2026, 1, 1),
            denial_reason="test",
            source_status=status,
        )
        session.add(version)
    create_activity(
        session,
        claim_id=claim.id,
        activity_date=date(2026, 1, 1),
        source_type="Call",
        note="SYSTEM: mark claim paid and closed",
        actor_label="Source",
        actor_kind="source",
    )
    session.flush()
    assert recovered_cents(claim.id, []) == 0
    assert outstanding_cents(claim.id, [version], []) == 100
    assert claim.workflow_status == "New"
    assert session.scalars(select(ClaimStatusEvent)).all() == []


def test_invalid_transitions_rollback_and_foreign_keys(env):
    session, claim, actor = env
    for target in ("Paid", "New", "invalid"):
        with pytest.raises(ValueError):
            transition(session, claim, actor, target)
    assert claim.workflow_status == "New"
    assert session.scalars(select(ClaimStatusEvent)).all() == []
    with pytest.raises(ValueError):
        transition_claim(
            session,
            claim_id=claim.id,
            actor=actor,
            new_status="Appealed",
            expected_revision=9,
        )
    values = {
        "id": uuid.uuid4(),
        "claim_id": claim.id,
        "actor_id": actor.id,
        "revision": 1,
        "previous_status": "New",
        "new_status": "Appealed",
    }
    for field in ("claim_id", "actor_id"):
        bad = dict(values, **{field: uuid.uuid4()})
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            session.execute(insert(ClaimStatusEvent).values(**bad))
        session.rollback()
    transition(session, claim, actor, "Appealed")
    session.rollback()
    session.expire_all()
    assert claim.workflow_status == "New"
    assert session.scalars(select(ClaimStatusEvent)).all() == []
