"""Link import observations to payments and activities."""

import sqlalchemy as sa

from alembic import op

revision = "20261215_08"
down_revision = "20261215_07"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("import_rows") as batch:
        batch.add_column(sa.Column("payment_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("activity_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_import_rows_payment", "payments", ["payment_id"], ["id"]
        )
        batch.create_foreign_key(
            "fk_import_rows_activity", "activities", ["activity_id"], ["id"]
        )


def downgrade():
    with op.batch_alter_table("import_rows") as batch:
        batch.drop_constraint("fk_import_rows_payment", type_="foreignkey")
        batch.drop_constraint("fk_import_rows_activity", type_="foreignkey")
        batch.drop_column("activity_id")
        batch.drop_column("payment_id")
