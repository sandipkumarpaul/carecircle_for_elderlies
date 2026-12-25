
from datetime import datetime, time, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select

from app.models import Alert, AlertRecipient, Delivery, Membership
from app.models.identity import AlertPreference, utcnow
from app.schemas.contracts import Scope
from app.services.access import permissions
from app.services.circle import locked_patient
from app.services.schedules import local_time_to_utc


SOURCE_SCOPE = {
    "dose_event": Scope.ADHERENCE_READ,
    "vital": Scope.VITALS_READ,
    "stock": Scope.MEDICINES_READ,
    "checkin": Scope.ADHERENCE_READ,
    "prescription_version": Scope.MEDICINES_READ,
    "symptom": Scope.SYMPTOMS_READ,
    "risk_prediction": Scope.ADHERENCE_READ,
    "task": Scope.TASKS_READ,
    "sos_event": Scope.ALERTS_READ,
}

TYPE_SOURCE = {
    "missed_dose": "dose_event",
    "vital_threshold": "vital",
    "vital_trend": "vital",
    "low_stock": "stock",
    "stock_reconciliation": "stock",
    "checkin_missed": "checkin",
    "prescription_changed": "prescription_version",
    "possible_side_effect": "symptom",
    "adherence_risk": "risk_prediction",
    "task_due": "task",
    "sos": "sos_event",
}


class AlertService:
    """Internal trusted service. Caller must validate source ownership."""

    def raise_alert(self, session, command, now):
        if command.type == "sos":
            raise HTTPException(
                409,
                "SOS consent and emergency delivery belong to CC-16 "
                "and are not implemented yet",
            )

        if TYPE_SOURCE.get(command.type) != command.source_type:
            raise HTTPException(
                422,
                "Alert type and source do not match",
            )

        patient = locked_patient(session, command.patient_id)

        existing = session.scalar(
            select(Alert).where(
                Alert.patient_id == patient.id,
                Alert.dedupe_key == command.dedupe_key,
            )
        )

        if existing:
            if (
                existing.type,
                existing.source_id,
                existing.source_type,
                existing.severity,
            ) != (
                command.type,
                str(command.source_id),
                command.source_type,
                command.severity,
            ):
                raise HTTPException(
                    409,
                    "Alert key already belongs to another payload",
                )

            return UUID(existing.id)

        alert = Alert(
            patient_id=patient.id,
            type=command.type,
            severity=command.severity,
            source_type=command.source_type,
            source_id=str(command.source_id),
            dedupe_key=command.dedupe_key,
            next_escalation_at=(
                now + timedelta(hours=1)
                if command.type == "missed_dose"
                else None
            ),
        )

        session.add(alert)
        session.flush()

        users = set(
            session.scalars(
                select(Membership.user_id).where(
                    Membership.patient_id == patient.id,
                    Membership.revoked_at.is_(None),
                    Membership.accepted_at.is_not(None),
                )
            )
        )

        if patient.user_id:
            users.add(patient.user_id)

        for user_id in users:
            try:
                permissions.require(
                    session,
                    user_id,
                    patient.id,
                    Scope.ALERTS_READ,
                )

                permissions.require(
                    session,
                    user_id,
                    patient.id,
                    SOURCE_SCOPE[command.source_type],
                )

            except HTTPException:
                continue

            recipient = AlertRecipient(
                alert_id=alert.id,
                user_id=user_id,
            )

            session.add(recipient)
            session.flush()

            session.add(
                Delivery(
                    patient_id=patient.id,
                    alert_recipient_id=recipient.id,
                    recipient_user_id=user_id,
                    template_key=command.type,
                    dedupe_key=f"{alert.id}:{user_id}:in_app",
                    due_at=now,
                )
            )

        session.flush()

        return UUID(alert.id)

    def delivery_allowed(self, session, delivery, now=None):
        """Check permissions and delivery conditions before dispatch.

        This method does not send email or create a worker.
        Future dispatchers must recheck this gate immediately before sending.
        """

        now = now or utcnow()

        recipient = session.get(
            AlertRecipient,
            delivery.alert_recipient_id,
        )

        alert = (
            session.get(Alert, recipient.alert_id)
            if recipient
            else None
        )

        if not alert or delivery.status != "pending":
            return False

        # Refresh shared alert state to avoid using stale status.
        session.refresh(alert)

        if alert.status != "open":
            delivery.status = "cancelled"
            return False

        try:
            permissions.require(
                session,
                delivery.recipient_user_id,
                delivery.patient_id,
                Scope.ALERTS_READ,
            )

            permissions.require(
                session,
                delivery.recipient_user_id,
                delivery.patient_id,
                SOURCE_SCOPE[alert.source_type],
            )

            if delivery.due_at > now:
                return False

            # Apply quiet hours to non-critical email notifications.
            if (
                delivery.channel == "email"
                and alert.severity != "critical"
            ):
                pref = session.scalar(
                    select(AlertPreference).where(
                        AlertPreference.patient_id == delivery.patient_id,
                        AlertPreference.user_id == delivery.recipient_user_id,
                    )
                )

                if pref and pref.quiet_start is not None:
                    zone = ZoneInfo(pref.timezone)
                    local = now.astimezone(zone)
                    clock = local.strftime("%H:%M")

                    start = pref.quiet_start
                    end = pref.quiet_end

                    quiet = (
                        start <= clock < end
                        if start < end
                        else clock >= start or clock < end
                    )

                    if quiet:
                        day = local.date() + timedelta(
                            days=int(start > end and clock >= start)
                        )

                        delivery.due_at = local_time_to_utc(
                            day,
                            time.fromisoformat(end),
                            zone,
                        )

                        # Handle the second occurrence during DST overlap.
                        if delivery.due_at <= now:
                            delivery.due_at = (
                                datetime.combine(
                                    day,
                                    time.fromisoformat(end),
                                )
                                .replace(tzinfo=zone, fold=1)
                                .astimezone(timezone.utc)
                            )

                        return False

            return True

        except (HTTPException, KeyError):
            return False

    def acknowledge(
        self,
        session,
        patient_id,
        alert_id,
        actor_user_id,
        now,
    ):
        """Acknowledge a missed-dose alert and stop future escalation."""

        permissions.require(
            session,
            actor_user_id,
            patient_id,
            Scope.ALERTS_WRITE,
        )

        alert = session.scalar(
            select(Alert)
            .where(
                Alert.id == str(alert_id),
                Alert.patient_id == str(patient_id),
            )
            .with_for_update()
        )

        if not alert:
            raise HTTPException(404, "Alert not found")

        if alert.type != "missed_dose":
            raise HTTPException(
                409,
                "This is not a missed-dose alert",
            )

        if alert.status == "acknowledged":
            return alert

        alert.status = "acknowledged"
        alert.acknowledged_at = now
        alert.acknowledged_by = str(actor_user_id)
        alert.next_escalation_at = None

        deliveries = session.scalars(
            select(Delivery)
            .join(
                AlertRecipient,
                Delivery.alert_recipient_id == AlertRecipient.id,
            )
            .where(
                AlertRecipient.alert_id == alert.id,
                Delivery.status == "pending",
            )
        ).all()

        for delivery in deliveries:
            delivery.status = "cancelled"

        session.flush()

        return alert
