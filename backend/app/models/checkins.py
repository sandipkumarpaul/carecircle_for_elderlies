"""Stores daily patient check-in responses."""

from datetime import date, datetime

from sqlalchemy import (
    Date,
    ForeignKey,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.identity import Base, Entity, UTCDateTime


class DailyCheckin(Entity, Base):
    __tablename__ = "daily_checkins"

    __table_args__ = (
        UniqueConstraint(
            "patient_id",
            "local_date",
            name="uq_checkin_patient_date",
        ),
    )

    patient_id: Mapped[str] = mapped_column(
        ForeignKey("patients.id"),
        index=True,
    )

    submitted_by: Mapped[str] = mapped_column(
        ForeignKey("users.id"),
    )

    local_date: Mapped[date] = mapped_column(Date, nullable=False)

    timezone: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    response: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )

    submitted_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
    )