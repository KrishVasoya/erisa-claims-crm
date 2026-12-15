"""Create activity identities and append-only revisions.

Revision ID: 20261215_04
Revises: 20261215_03
"""

import sqlalchemy as sa

from alembic import op

revision = "20261215_04"
down_revision = "20261215_03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "activities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("source_system", sa.String()),
        sa.Column("source_activity_id", sa.String()),
        sa.ForeignKeyConstraint(["claim_id"], ["claims.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "claim_id",
            "source_system",
            "source_activity_id",
            name="uq_activities_source_identity",
        ),
        sa.CheckConstraint(
            "(source_system IS NULL AND source_activity_id IS NULL) OR (source_system IS NOT NULL AND length(trim(source_system)) > 0 AND source_activity_id IS NOT NULL AND length(trim(source_activity_id)) > 0)",
            name="ck_activities_source_identity",
        ),
    )
    op.create_index("ix_activities_claim_id", "activities", ["claim_id"])
    op.create_table(
        "activity_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("activity_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("activity_type", sa.String(), nullable=False),
        sa.Column("source_type", sa.String(), nullable=False),
        sa.Column("note", sa.String(), nullable=False),
        sa.Column("activity_date", sa.Date(), nullable=False),
        sa.Column("actor_label", sa.String(), nullable=False),
        sa.Column("actor_kind", sa.String(), nullable=False),
        sa.Column("correction_reason", sa.String()),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["activity_id"], ["activities.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "activity_id", "revision", name="uq_activity_revisions_number"
        ),
        sa.CheckConstraint("revision >= 1", name="ck_activity_revisions_positive"),
        sa.CheckConstraint(
            "revision = 1 OR (correction_reason IS NOT NULL AND length(trim(correction_reason)) > 0)",
            name="ck_activity_revisions_reason",
        ),
        sa.CheckConstraint(
            "length(trim(actor_label)) > 0", name="ck_activity_revisions_actor"
        ),
    )
    op.execute(
        "CREATE TRIGGER activity_revisions_no_update BEFORE UPDATE ON activity_revisions BEGIN SELECT RAISE(ABORT, 'activity revisions are immutable'); END"
    )
    op.execute(
        "CREATE TRIGGER activity_revisions_no_delete BEFORE DELETE ON activity_revisions BEGIN SELECT RAISE(ABORT, 'activity revisions are immutable'); END"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER activity_revisions_no_delete")
    op.execute("DROP TRIGGER activity_revisions_no_update")
    op.drop_table("activity_revisions")
    op.drop_index("ix_activities_claim_id", table_name="activities")
    op.drop_table("activities")
