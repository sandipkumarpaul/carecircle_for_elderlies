
"""Tasin CC-11 medicine refill and stock tracking."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME


revision = "0016_tasin"
down_revision = "0015_tasin"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "medicine_stocks",
        sa.Column("patient_id", sa.CHAR(36), nullable=False),
        sa.Column("prescription_item_id", sa.CHAR(36), nullable=False),
        sa.Column(
            "low_stock_threshold",
            sa.Numeric(10, 3),
            nullable=False,
            server_default="0",
        ),
        sa.Column("id", sa.CHAR(36), nullable=False),
        sa.Column("created_at", DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"]),
        sa.ForeignKeyConstraint(
            ["prescription_item_id"],
            ["prescription_items.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "prescription_item_id",
            name="uq_stock_prescription_item",
        ),
    )

    op.create_index(
        "ix_medicine_stocks_patient_id",
        "medicine_stocks",
        ["patient_id"],
    )

    op.create_table(
        "stock_transactions",
        sa.Column("patient_id", sa.CHAR(36), nullable=False),
        sa.Column("stock_id", sa.CHAR(36), nullable=False),
        sa.Column("transaction_type", sa.String(16), nullable=False),
        sa.Column("quantity", sa.Numeric(10, 3), nullable=False),
        sa.Column("dose_event_id", sa.CHAR(36), nullable=True),
        sa.Column("actor_user_id", sa.CHAR(36), nullable=True),
        sa.Column("idempotency_key", sa.CHAR(36), nullable=True),
        sa.Column("recorded_at", DATETIME(fsp=6), nullable=False),
        sa.Column("note", sa.String(500), nullable=True),
        sa.Column("id", sa.CHAR(36), nullable=False),
        sa.Column("created_at", DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"]),
        sa.ForeignKeyConstraint(["stock_id"], ["medicine_stocks.id"]),
        sa.ForeignKeyConstraint(["dose_event_id"], ["dose_events.id"]),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "dose_event_id",
            name="uq_stock_transaction_dose",
        ),
        sa.UniqueConstraint(
            "idempotency_key",
            name="uq_stock_transaction_idempotency",
        ),
        sa.CheckConstraint(
            "transaction_type IN ('refill', 'consumption')",
            name="ck_stock_transaction_type",
        ),
        sa.CheckConstraint(
            "quantity > 0",
            name="ck_stock_transaction_quantity",
        ),
    )

    op.create_index(
        "ix_stock_transactions_patient_id",
        "stock_transactions",
        ["patient_id"],
    )

    op.create_index(
        "ix_stock_transactions_stock_id",
        "stock_transactions",
        ["stock_id"],
    )


def downgrade():
    op.drop_index(
        "ix_stock_transactions_stock_id",
        table_name="stock_transactions",
    )
    op.drop_index(
        "ix_stock_transactions_patient_id",
        table_name="stock_transactions",
    )
    op.drop_table("stock_transactions")

    op.drop_index(
        "ix_medicine_stocks_patient_id",
        table_name="medicine_stocks",
    )
    op.drop_table("medicine_stocks")
