"""Add optional authenticated import attribution."""

from alembic import op

revision = "20261216_10"
down_revision = "20261215_09"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "ALTER TABLE import_runs ADD COLUMN actor_user_id CHAR(32) REFERENCES users(id)"
    )


def downgrade():
    op.drop_column("import_runs", "actor_user_id")
