"""Saif Sprint 4: CC-09 stored risk predictions and CC-15 doctor summaries with revocable share links"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CHAR, CheckConstraint, ForeignKey, Integer, JSON, LargeBinary, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.mysql import LONGBLOB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.identity import Base, Entity, UTCDateTime


class RiskPrediction(Entity, Base):
    """One stored score for one upcoming dose"""
    __tablename__ = 'risk_predictions'
    __table_args__ = (UniqueConstraint('dose_event_id', 'model_version', name='uq_risk_dose_model'),
                      CheckConstraint('score >= 0 AND score <= 1', name='ck_risk_score_range'))
    patient_id: Mapped[str] = mapped_column(ForeignKey('patients.id'), index=True)
    dose_event_id: Mapped[str] = mapped_column(ForeignKey('dose_events.id'), index=True)
    model_version: Mapped[str] = mapped_column(String(40))
    score: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    predicted_at: Mapped[datetime] = mapped_column(UTCDateTime())
    inputs_cutoff_at: Mapped[datetime] = mapped_column(UTCDateTime())
    inputs: Mapped[dict] = mapped_column(JSON)
    flagged_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class SummarySnapshot(Entity, Base):
    """A prepared doctor summary"""
    __tablename__ = 'summary_snapshots'
    patient_id: Mapped[str] = mapped_column(ForeignKey('patients.id'), index=True)
    created_by: Mapped[str] = mapped_column(ForeignKey('users.id'))
    period_start: Mapped[datetime] = mapped_column(UTCDateTime())
    period_end: Mapped[datetime] = mapped_column(UTCDateTime())
    timezone: Mapped[str] = mapped_column(String(64))
    sections: Mapped[list] = mapped_column(JSON)
    storage_key: Mapped[str] = mapped_column(String(80))
    content: Mapped[bytes] = mapped_column(LargeBinary().with_variant(LONGBLOB(), 'mysql'))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(CHAR(64))
    generated_at: Mapped[datetime] = mapped_column(UTCDateTime())


class ShareLink(Entity, Base):
    """Read-only, expiring, revocable access to one snapshot"""
    __tablename__ = 'share_links'
    snapshot_id: Mapped[str] = mapped_column(ForeignKey('summary_snapshots.id'), index=True)
    token_hash: Mapped[str] = mapped_column(CHAR(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_by: Mapped[str] = mapped_column(ForeignKey('users.id'))


class ShareAccessLog(Entity, Base):
    """Every use of a known link, including refused ones"""
    __tablename__ = 'share_access_logs'
    __table_args__ = (CheckConstraint("outcome IN ('served','expired','revoked','denied')", name='ck_share_outcome'),)
    share_link_id: Mapped[str] = mapped_column(ForeignKey('share_links.id'), index=True)
    accessed_at: Mapped[datetime] = mapped_column(UTCDateTime())
    outcome: Mapped[str] = mapped_column(String(10))
