"""CC-10 weekly adherence digest: one run per patient per week, one delivery per recipient per run."""
from datetime import date, datetime

from sqlalchemy import CHAR, CheckConstraint, Date, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.identity import Base, Entity, UTCDateTime


class DigestRun(Entity, Base):
    """The frozen result of one weekly digest. The counts never change after generation."""
    __tablename__ = 'digest_runs'
    __table_args__ = (UniqueConstraint('patient_id', 'week_start', name='uq_digest_patient_week'),
                      CheckConstraint("status IN ('generated','no_doses')", name='ck_digest_status'))
    patient_id: Mapped[str] = mapped_column(ForeignKey('patients.id'), index=True)
    week_start: Mapped[date] = mapped_column(Date())  # the Monday (patient local date) the week begins
    timezone: Mapped[str] = mapped_column(String(64))
    period_start: Mapped[datetime] = mapped_column(UTCDateTime())
    period_end: Mapped[datetime] = mapped_column(UTCDateTime())  # exclusive
    as_of: Mapped[datetime] = mapped_column(UTCDateTime())
    status: Mapped[str] = mapped_column(String(20))  # generated | no_doses (nothing was due, nobody is emailed)
    eligible: Mapped[int] = mapped_column(Integer, default=0)
    taken: Mapped[int] = mapped_column(Integer, default=0)
    on_time: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    missed: Mapped[int] = mapped_column(Integer, default=0)
    unconfirmed: Mapped[int] = mapped_column(Integer, default=0)
    previous_eligible: Mapped[int] = mapped_column(Integer, default=0)
    previous_taken: Mapped[int] = mapped_column(Integer, default=0)
    requested_by: Mapped[str | None] = mapped_column(ForeignKey('users.id'))  # null = scheduled run
    generated_at: Mapped[datetime] = mapped_column(UTCDateTime())


class DigestDelivery(Entity, Base):
    """Durable email row for one recipient: tracks attempts so a failure is retried, then shown as failed."""
    __tablename__ = 'digest_deliveries'
    __table_args__ = (UniqueConstraint('digest_run_id', 'recipient_user_id', name='uq_digest_recipient'),
                      CheckConstraint("status IN ('pending','sent','failed','cancelled')", name='ck_digest_delivery_status'))
    digest_run_id: Mapped[str] = mapped_column(ForeignKey('digest_runs.id'), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey('patients.id'), index=True)
    recipient_user_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    due_at: Mapped[datetime] = mapped_column(UTCDateTime())
    status: Mapped[str] = mapped_column(String(20), default='pending')
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_error: Mapped[str | None] = mapped_column(String(200))
