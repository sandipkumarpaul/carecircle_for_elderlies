"""Repeat notifications for unacknowledged missed-dose alerts."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Alert, AlertRecipient, Delivery


ESCALATION_INTERVAL_HOURS = 1


def process_missed_dose_escalations(session: Session, now: datetime):
    """Create repeat notifications for alerts that remain unacknowledged."""

    now = now.astimezone(timezone.utc)

    alerts = session.scalars(
        select(Alert)
        .where(
            Alert.type == "missed_dose",
            Alert.status == "open",
            Alert.acknowledged_at.is_(None),
            Alert.next_escalation_at <= now,
        )
        .order_by(Alert.next_escalation_at)
        .with_for_update()
    ).all()

    processed = 0

    for alert in alerts:
        recipients = session.scalars(
            select(AlertRecipient).where(
                AlertRecipient.alert_id == alert.id
            )
        ).all()

        next_count = alert.escalation_count + 1

        for recipient in recipients:
            delivery = Delivery(
                patient_id=alert.patient_id,
                alert_recipient_id=recipient.id,
                recipient_user_id=recipient.user_id,
                channel="in_app",
                template_key="missed_dose",
                dedupe_key=(
                    f"{alert.id}:{recipient.user_id}:"
                    f"escalation:{next_count}"
                ),
                due_at=now,
                status="pending",
            )

            session.add(delivery)

        alert.escalation_count = next_count
        alert.next_escalation_at = (
            now + timedelta(hours=ESCALATION_INTERVAL_HOURS)
        )

        processed += 1

    session.flush()

    return {
        "processed": processed,
        "checked_at": now,
    }
