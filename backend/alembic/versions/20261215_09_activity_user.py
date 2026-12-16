"""Add authenticated actor attribution to activity revisions."""

from alembic import op

revision = "20261215_09"
down_revision = "20261215_08"
branch_labels = None
depends_on = None


def upgrade():
    # SQLite's nullable REFERENCES column preserves existing immutable-history triggers.
    op.execute(
        "ALTER TABLE activity_revisions ADD COLUMN actor_user_id CHAR(32) REFERENCES users(id)"
    )


def downgrade():
    op.drop_column("activity_revisions", "actor_user_id")
