"""CC-13 symptom diary (Tanjila): timestamped entries and per-patient association settings."""
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.identity import Base, Entity, UTCDateTime


class Symptom(Entity, Base):
    """One diary entry. The description/severity/time are never rewritten after saving.

    related_item_id + possible_side_effect record a person's explicit flag that the symptom
    may be associated with a prescription item. This is a possible association, not a diagnosis.
    """
    __tablename__ = 'symptoms'
    patient_id: Mapped[str] = mapped_column(ForeignKey('patients.id'), index=True)
    recorded_by: Mapped[str] = mapped_column(ForeignKey('users.id'))
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime())
    description: Mapped[str] = mapped_column(String(500))
    severity: Mapped[str] = mapped_column(String(10))          # mild|moderate|severe
    notes: Mapped[str | None] = mapped_column(String(1000))
    related_item_id: Mapped[str | None] = mapped_column(ForeignKey('prescription_items.id'))
    possible_side_effect: Mapped[bool] = mapped_column(Boolean, default=False)
    association_flagged_by: Mapped[str | None] = mapped_column(ForeignKey('users.id'))
    association_flagged_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class SymptomSettings(Entity, Base):
    """Per-patient configuration of the temporal association window."""
    __tablename__ = 'symptom_settings'
    patient_id: Mapped[str] = mapped_column(ForeignKey('patients.id'), unique=True)
    association_window_days: Mapped[int] = mapped_column(Integer, default=14)
    updated_by: Mapped[str] = mapped_column(ForeignKey('users.id'))
