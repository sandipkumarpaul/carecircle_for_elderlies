"""CC-19 family tasks (Sandip)."""
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.identity import Base, Entity, UTCDateTime


class FamilyTask(Entity, Base):
    """One shared job. Status: open -> claimed -> done, or cancelled. Releasing returns it to open."""
    __tablename__ = 'family_tasks'
    __table_args__ = (
        CheckConstraint("status IN ('open','claimed','done','cancelled')", name='ck_task_status'),
        # Someone is responsible exactly while the task is claimed or done.
        CheckConstraint("(status IN ('claimed','done') AND assignee_id IS NOT NULL) OR "
                        "(status IN ('open','cancelled') AND assignee_id IS NULL)", name='ck_task_assignee'),
        Index('ix_family_tasks_status_due', 'status', 'due_at'),
    )
    patient_id: Mapped[str] = mapped_column(ForeignKey('patients.id'), index=True)
    title: Mapped[str] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(String(1000))
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    status: Mapped[str] = mapped_column(String(16), default='open')
    created_by: Mapped[str] = mapped_column(ForeignKey('users.id'))
    assignee_id: Mapped[str | None] = mapped_column(ForeignKey('users.id'))
    claimed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
