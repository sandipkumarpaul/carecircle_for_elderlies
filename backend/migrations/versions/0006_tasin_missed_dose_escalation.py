"""Tasin CC-08 missed-dose escalation and acknowledgment."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME


revision = "0006_tasin"
down_revision = "0005_tasin"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "alerts",
        sa.Column("acknowledged_at", DATETIME(fsp=6), nullable=True),
    )

    op.add_column(
        "alerts",
        sa.Column("acknowledged_by", sa.CHAR(36), nullable=True),
    )

    op.add_column(
        "alerts",
        sa.Column(
            "escalation_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )

    op.add_column(
        "alerts",
        sa.Column("next_escalation_at", DATETIME(fsp=6), nullable=True),
    )

    op.create_foreign_key(
        "fk_alerts_acknowledged_by_users",
        "alerts",
        "users",
        ["acknowledged_by"],
        ["id"],
    )


def downgrade():
    op.drop_constraint(
        "fk_alerts_acknowledged_by_users",
        "alerts",
        type_="foreignkey",
    )

    op.drop_column("alerts", "next_escalation_at")
    op.drop_column("alerts", "escalation_count")
    op.drop_column("alerts", "acknowledged_by")
    op.drop_column("alerts", "acknowledged_at")
