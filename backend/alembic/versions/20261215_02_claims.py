"""Create claims and claim versions.

Revision ID: 20261215_02
Revises: 20261214_01
"""

import sqlalchemy as sa

from alembic import op

revision = "20261215_02"
down_revision = "20261214_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "claims",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("external_number", sa.String(collation="BINARY"), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "account_id", "external_number", name="uq_claims_account_number"
        ),
    )
    op.create_table(
        "claim_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("source_created_at", sa.DateTime(), nullable=False),
        sa.Column("source_claim_number", sa.String(), nullable=False),
        sa.Column("patient_ref", sa.String(), nullable=False),
        sa.Column("payer_id", sa.Uuid(), nullable=True),
        sa.Column("source_payer_name", sa.String(), nullable=True),
        sa.Column("date_of_service", sa.Date(), nullable=False),
        sa.Column(
            "billed_amount_cents",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "expected_amount_cents",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
        ),
        sa.Column("denial_date", sa.Date(), nullable=False),
        sa.Column("denial_received_date", sa.Date(), nullable=True),
        sa.Column("denial_reason", sa.String(), nullable=False),
        sa.Column("source_status", sa.String(), nullable=False),
        sa.Column("next_follow_up", sa.Date(), nullable=True),
        sa.ForeignKeyConstraint(["claim_id"], ["claims.id"]),
        sa.ForeignKeyConstraint(["payer_id"], ["payers.id"]),
        sa.CheckConstraint(
            "billed_amount_cents >= 0 AND typeof(billed_amount_cents) = 'integer'",
            name="ck_claim_versions_billed_nonnegative",
        ),
        sa.CheckConstraint(
            "expected_amount_cents >= 0 AND typeof(expected_amount_cents) = 'integer'",
            name="ck_claim_versions_expected_nonnegative",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_claim_versions_claim_source_created_at",
        "claim_versions",
        ["claim_id", "source_created_at"],
    )
    op.create_index("ix_claim_versions_payer_id", "claim_versions", ["payer_id"])


def downgrade() -> None:
    op.drop_index("ix_claim_versions_payer_id", table_name="claim_versions")
    op.drop_index(
        "ix_claim_versions_claim_source_created_at", table_name="claim_versions"
    )
    op.drop_table("claim_versions")
    op.drop_table("claims")
