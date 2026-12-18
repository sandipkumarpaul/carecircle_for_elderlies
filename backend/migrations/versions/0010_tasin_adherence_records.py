"""Tasin CC-07 adherence records."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME


revision = "0010_tasin"
down_revision = "0009_sandip"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "adherence_records",

        sa.Column("patient_id", sa.CHAR(36), nullable=False),
        sa.Column("dose_event_id", sa.CHAR(36), nullable=False),
        sa.Column("actor_user_id", sa.CHAR(36), nullable=True),

        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("occurred_at", DATETIME(fsp=6), nullable=False),
        sa.Column("idempotency_key", sa.CHAR(36), nullable=False),

        sa.Column("id", sa.CHAR(36), nullable=False),
        sa.Column("created_at", DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", DATETIME(fsp=6), nullable=False),

        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"]),
        sa.ForeignKeyConstraint(["dose_event_id"], ["dose_events.id"]),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),

        sa.PrimaryKeyConstraint("id"),

        sa.UniqueConstraint(
            "idempotency_key",
            name="uq_adherence_idempotency_key",
        ),

        sa.CheckConstraint(
            "action IN ('taken', 'skipped', 'snoozed', 'missed')",
            name="ck_adherence_action",
        ),
    )

    op.create_index(
        "ix_adherence_records_patient_id",
        "adherence_records",
        ["patient_id"],
    )

    op.create_index(
        "ix_adherence_records_dose_event_id",
        "adherence_records",
        ["dose_event_id"],
    )


def downgrade():
    op.drop_table("adherence_records")