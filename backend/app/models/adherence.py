"""Stores patient and caregiver dose confirmation actions."""

from datetime import datetime

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    ForeignKey,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.identity import Base, Entity, UTCDateTime


class AdherenceRecord(Entity, Base):
    __tablename__ = "adherence_records"

    __table_args__ = (
        UniqueConstraint(
            "idempotency_key",
            name="uq_adherence_idempotency_key",
        ),
        CheckConstraint(
            "action IN ('taken', 'skipped', 'snoozed', 'missed')",
            name="ck_adherence_action",
        ),
    )

    patient_id: Mapped[str] = mapped_column(
        ForeignKey("patients.id"), index=True
    )

    dose_event_id: Mapped[str] = mapped_column(
        ForeignKey("dose_events.id"), index=True
    )

    actor_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id")
    )

    action: Mapped[str] = mapped_column(String(16))

    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime())

    idempotency_key: Mapped[str] = mapped_column(
        CHAR(36), nullable=False
    )
    