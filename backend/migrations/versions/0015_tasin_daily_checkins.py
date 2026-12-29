
"""Tasin CC-17 daily patient check-ins."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME


revision = "0015_tasin"
down_revision = "0014_saif"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "daily_checkins",
        sa.Column("patient_id", sa.CHAR(36), nullable=False),
        sa.Column("submitted_by", sa.CHAR(36), nullable=False),
        sa.Column("local_date", sa.Date(), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("response", sa.String(500), nullable=False),
        sa.Column("submitted_at", DATETIME(fsp=6), nullable=False),
        sa.Column("id", sa.CHAR(36), nullable=False),
        sa.Column("created_at", DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"]),
        sa.ForeignKeyConstraint(["submitted_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "patient_id",
            "local_date",
            name="uq_checkin_patient_date",
        ),
    )

    op.create_index(
        "ix_daily_checkins_patient_id",
        "daily_checkins",
        ["patient_id"],
    )


def downgrade():
    op.drop_index(
        "ix_daily_checkins_patient_id",
        table_name="daily_checkins",
    )
    op.drop_table("daily_checkins")
