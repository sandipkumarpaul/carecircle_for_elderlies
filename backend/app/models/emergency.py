"""CC-16 SOS and health card (Sandip): emergency profile, contacts, SOS events and contact emails."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CHAR, ForeignKey, Integer, JSON, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.identity import Base, Entity, UTCDateTime


class EmergencyProfile(Entity, Base):
    """Per-patient emergency details shown on the health card, plus SOS escalation settings."""
    __tablename__ = 'emergency_profiles'
    patient_id: Mapped[str] = mapped_column(ForeignKey('patients.id'), unique=True)
    blood_group: Mapped[str | None] = mapped_column(String(3))
    conditions: Mapped[str | None] = mapped_column(String(500))
    # Explicit consent to include the health card in emails to emergency contacts.
    share_card_with_contacts: Mapped[bool] = mapped_column(Boolean, default=False)
    escalation_minutes: Mapped[int] = mapped_column(Integer, default=5)
    updated_by: Mapped[str] = mapped_column(ForeignKey('users.id'))


class EmergencyContact(Entity, Base):
    """A person outside the app who is emailed when an SOS stays unacknowledged."""
    __tablename__ = 'emergency_contacts'
    patient_id: Mapped[str] = mapped_column(ForeignKey('patients.id'), index=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254))
    relationship: Mapped[str] = mapped_column(String(60))
    consent_confirmed_at: Mapped[datetime] = mapped_column(UTCDateTime())
    added_by: Mapped[str] = mapped_column(ForeignKey('users.id'))
    removed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class SosEvent(Entity, Base):
    """One SOS press. The health snapshot is frozen at the moment of the press."""
    __tablename__ = 'sos_events'
    __table_args__ = (UniqueConstraint('patient_id', 'client_key', name='uq_sos_client_key'),)
    patient_id: Mapped[str] = mapped_column(ForeignKey('patients.id'), index=True)
    triggered_by: Mapped[str] = mapped_column(ForeignKey('users.id'))
    triggered_at: Mapped[datetime] = mapped_column(UTCDateTime())
    client_key: Mapped[str] = mapped_column(CHAR(36))
    health_snapshot: Mapped[dict] = mapped_column(JSON)
    location_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    accuracy_m: Mapped[int | None] = mapped_column(Integer)
    alert_id: Mapped[str | None] = mapped_column(ForeignKey('alerts.id'))


class SosContactEmail(Entity, Base):
    """Durable escalation row: email one emergency contact if the SOS is still open at due_at."""
    __tablename__ = 'sos_contact_emails'
    __table_args__ = (UniqueConstraint('sos_event_id', 'contact_id', name='uq_sos_contact'),)
    patient_id: Mapped[str] = mapped_column(ForeignKey('patients.id'), index=True)
    sos_event_id: Mapped[str] = mapped_column(ForeignKey('sos_events.id'))
    contact_id: Mapped[str] = mapped_column(ForeignKey('emergency_contacts.id'))
    email: Mapped[str] = mapped_column(String(254))
    due_at: Mapped[datetime] = mapped_column(UTCDateTime())
    status: Mapped[str] = mapped_column(String(20), default='pending')  # pending|sent|cancelled|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_error: Mapped[str | None] = mapped_column(String(200))
