"""Tasin CC-08 missed-dose escalation."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME


revision = "0012_tasin"
down_revision = "0011_saif"
branch_labels = None
depends_on = None


def upgrade():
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
        sa.Column(
            "next_escalation_at",
            DATETIME(fsp=6),
            nullable=True,
        ),
    )


def downgrade():
    op.drop_column("alerts", "next_escalation_at")
    op.drop_column("alerts", "escalation_count")