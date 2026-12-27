"""Repeat notifications for unacknowledged missed-dose alerts."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.models import Alert, AlertRecipient, Delivery, Membership, Patient


ESCALATION_INTERVAL_HOURS = 1


def due_conditions(now: datetime):
    return [
        Alert.type == "missed_dose",
        Alert.status == "open",
        Alert.acknowledged_at.is_(None),
        Alert.next_escalation_at <= now,
    ]


def patients_with_due_escalations(session: Session, now: datetime):
    """Patients who have at least one alert waiting to be repeated."""

    return session.scalars(
        select(Alert.patient_id)
        .distinct()
        .where(*due_conditions(now))
        .order_by(Alert.patient_id)
    ).all()


def process_missed_dose_escalations(
    session: Session,
    now: datetime,
    patient_id=None,
):
    """Create repeat notifications for alerts that remain unacknowledged.

    The job handles one patient at a time and holds that patient's lock first,
    in the same order as a request that is acknowledging an alert.
    """

    now = now.astimezone(timezone.utc)

    conditions = due_conditions(now)

    if patient_id is not None:
        conditions.append(Alert.patient_id == str(patient_id))

    alerts = session.scalars(
        select(Alert)
        .where(*conditions)
        .order_by(Alert.next_escalation_at)
        .with_for_update()
    ).all()

    processed = 0

    for alert in alerts:
        # Someone removed from the care circle gets no further notifications.
        still_in_circle = exists().where(
            Membership.patient_id == alert.patient_id,
            Membership.user_id == AlertRecipient.user_id,
            Membership.accepted_at.is_not(None),
            Membership.revoked_at.is_(None),
        )
        is_the_patient = exists().where(
            Patient.id == alert.patient_id,
            Patient.user_id == AlertRecipient.user_id,
        )

        recipients = session.scalars(
            select(AlertRecipient).where(
                AlertRecipient.alert_id == alert.id,
                still_in_circle | is_the_patient,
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
