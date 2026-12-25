"""Detect expired doses and create missed-dose alerts."""

from datetime import datetime, timezone
from uuid import UUID, NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.doses import DoseEvent
from app.schemas.contracts import (
    RecordAdherenceCommand,
    RaiseAlertCommand,
)
from app.services.adherence import adherence_service
from app.services.alerts import AlertService


alert_service = AlertService()


def process_missed_doses(session: Session, now: datetime):
    """Mark expired pending doses as missed and create alerts."""

    now = now.astimezone(timezone.utc)

    events = session.scalars(
        select(DoseEvent)
        .where(
            DoseEvent.status == "pending",
            DoseEvent.grace_until <= now,
        )
        .order_by(DoseEvent.grace_until)
        .with_for_update()
    ).all()

    processed = 0

    for event in events:
        request_id = uuid5(
            NAMESPACE_URL,
            f"carecircle-missed-dose:{event.id}",
        )

        command = RecordAdherenceCommand(
            patient_id=UUID(event.patient_id),
            dose_event_id=UUID(event.id),
            actor_user_id=None,
            action="missed",
            occurred_at=now,
            idempotency_key=request_id,
        )

        adherence_service.record(session, command, now)

        alert_command = RaiseAlertCommand(
            patient_id=UUID(event.patient_id),
            type="missed_dose",
            severity="warning",
            source_type="dose_event",
            source_id=UUID(event.id),
            dedupe_key=f"missed-dose:{event.id}",
        )

        alert_service.raise_alert(session, alert_command, now)

        processed += 1

    session.flush()

    return {
        "processed": processed,
        "checked_at": now,
    }