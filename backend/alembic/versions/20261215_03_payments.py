"""Create payments.

Revision ID: 20261215_03
Revises: 20261215_02
"""

import sqlalchemy as sa

from alembic import op

revision = "20261215_03"
down_revision = "20261215_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=True),
        sa.Column("source_claim_number", sa.String(), nullable=False),
        sa.Column("raw_reference", sa.String(), nullable=False),
        sa.Column("normalized_reference", sa.String(), nullable=True),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column(
            "amount_cents",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
        ),
        sa.Column("state", sa.String(), server_default="unresolved", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"]),
        sa.ForeignKeyConstraint(["claim_id"], ["claims.id"]),
        sa.UniqueConstraint(
            "account_id", "normalized_reference", name="uq_payments_account_reference"
        ),
        sa.CheckConstraint(
            "amount_cents >= 0 AND typeof(amount_cents) = 'integer'",
            name="ck_payments_amount_nonnegative",
        ),
        sa.CheckConstraint(
            "state IN ('unresolved', 'accepted', 'conflict')", name="ck_payments_state"
        ),
        sa.CheckConstraint(
            "state != 'accepted' OR (claim_id IS NOT NULL AND normalized_reference IS NOT NULL)",
            name="ck_payments_accepted_resolved",
        ),
    )
    op.create_index("ix_payments_claim_id", "payments", ["claim_id"])


def downgrade() -> None:
    op.drop_index("ix_payments_claim_id", table_name="payments")
    op.drop_table("payments")
