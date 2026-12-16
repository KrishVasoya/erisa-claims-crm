"""Add import runs and row observations."""

import sqlalchemy as sa

from alembic import op

revision = "20261215_07"
down_revision = "20261215_06"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "import_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("file_type", sa.String(), nullable=False),
        sa.Column("filename", sa.String(), nullable=False),
        sa.Column("file_hash", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime()),
        *[
            sa.Column(name, sa.Integer(), server_default="0", nullable=False)
            for name in (
                "total",
                "accepted",
                "rejected",
                "duplicates",
                "conflicts",
                "warnings",
            )
        ],
        sa.Column("error", sa.String()),
    )
    op.create_table(
        "import_rows",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("import_runs.id"), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("outcome", sa.String(), nullable=False),
        sa.Column("issues", sa.String(), nullable=False),
        sa.Column("account_id", sa.Uuid(), sa.ForeignKey("accounts.id")),
        sa.Column("claim_version_id", sa.Uuid(), sa.ForeignKey("claim_versions.id")),
        sa.UniqueConstraint("run_id", "row_number", name="uq_import_rows_run_number"),
    )


def downgrade():
    op.drop_table("import_rows")
    op.drop_table("import_runs")
