"""Add claim workflow and immutable status events.

Revision ID: 20261215_06
Revises: 20261215_05
"""

import sqlalchemy as sa

from alembic import op

revision = "20261215_06"
down_revision = "20261215_05"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "claims",
        sa.Column(
            "workflow_status",
            sa.String(),
            sa.CheckConstraint(
                "workflow_status IN ('New', 'In Review', 'Appealed', 'Denied - Final')",
                name="ck_claims_workflow_status",
            ),
            nullable=False,
            server_default="New",
        ),
    )
    op.add_column(
        "claims",
        sa.Column(
            "workflow_revision", sa.Integer(), nullable=False, server_default="0"
        ),
    )
    op.create_table(
        "claim_status_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("previous_status", sa.String(), nullable=False),
        sa.Column("new_status", sa.String(), nullable=False),
        sa.Column("reason", sa.String()),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["claim_id"], ["claims.id"]),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "claim_id", "revision", name="uq_claim_status_events_revision"
        ),
        sa.CheckConstraint(
            "previous_status IN ('New', 'In Review', 'Appealed', 'Denied - Final')",
            name="ck_status_event_previous",
        ),
        sa.CheckConstraint(
            "new_status IN ('New', 'In Review', 'Appealed', 'Denied - Final')",
            name="ck_status_event_new",
        ),
        sa.CheckConstraint(
            "previous_status != new_status", name="ck_status_event_change"
        ),
        sa.CheckConstraint(
            "previous_status != 'Denied - Final' OR (new_status = 'New' AND reason IS NOT NULL AND length(trim(reason)) > 0)",
            name="ck_status_event_reopen_reason",
        ),
        sa.CheckConstraint("revision > 0", name="ck_status_event_revision"),
    )
    op.execute(
        "CREATE TRIGGER claim_status_events_no_update BEFORE UPDATE ON claim_status_events BEGIN SELECT RAISE(ABORT, 'claim status events are immutable'); END"
    )
    op.execute(
        "CREATE TRIGGER claim_status_events_no_delete BEFORE DELETE ON claim_status_events BEGIN SELECT RAISE(ABORT, 'claim status events are immutable'); END"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER claim_status_events_no_delete")
    op.execute("DROP TRIGGER claim_status_events_no_update")
    op.drop_table("claim_status_events")
    op.drop_column("claims", "workflow_revision")
    op.drop_column("claims", "workflow_status")
