"""CC-20 privacy controls (Sandip): expiring private exports and erasure receipts."""
from datetime import datetime

from sqlalchemy import CHAR, ForeignKey, Integer, JSON
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.identity import Base, Entity, UTCDateTime


class PrivacyExport(Entity, Base):
    """One export file. The file body lives in this private row, never in a web-served folder,
    so it expires, is withdrawn or is erased in the same transaction as everything else."""
    __tablename__ = 'privacy_exports'
    patient_id: Mapped[str] = mapped_column(ForeignKey('patients.id'), index=True)
    requested_by: Mapped[str] = mapped_column(ForeignKey('users.id'))
    scopes: Mapped[list] = mapped_column(JSON)          # the requester's access when it was made
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    content: Mapped[str | None] = mapped_column(LONGTEXT, deferred=True)  # null once expired or withdrawn
    size_bytes: Mapped[int] = mapped_column(Integer)
    withdrawn_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class ErasureReceipt(Entity, Base):
    """Proof that an erasure finished. It outlives the patient, so patient_ref is a bare ID
    (no foreign key) and nothing here names or describes the person."""
    __tablename__ = 'erasure_receipts'
    patient_ref: Mapped[str] = mapped_column(CHAR(36), unique=True)
    requested_by: Mapped[str] = mapped_column(ForeignKey('users.id'), index=True)
    completed_at: Mapped[datetime] = mapped_column(UTCDateTime())
    removed_counts: Mapped[dict] = mapped_column(JSON)  # {table name: rows removed}
