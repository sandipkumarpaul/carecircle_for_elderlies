
from datetime import timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select

from app.models import Alert, AlertRecipient, Delivery, Membership
from app.schemas.contracts import Scope
from app.services.access import permissions
from app.services.circle import locked_patient


SOURCE_SCOPE = {
    'dose_event': Scope.ADHERENCE_READ,
    'vital': Scope.VITALS_READ,
    'stock': Scope.MEDICINES_READ,
    'checkin': Scope.ADHERENCE_READ,
    'prescription_version': Scope.MEDICINES_READ,
    'symptom': Scope.SYMPTOMS_READ,
    'risk_prediction': Scope.ADHERENCE_READ,
    'task': Scope.TASKS_READ,
}

TYPE_SOURCE = {
    'missed_dose': 'dose_event',
    'vital_threshold': 'vital',
    'vital_trend': 'vital',
    'low_stock': 'stock',
    'stock_reconciliation': 'stock',
    'checkin_missed': 'checkin',
    'prescription_changed': 'prescription_version',
    'possible_side_effect': 'symptom',
    'adherence_risk': 'risk_prediction',
    'task_due': 'task',
}


class AlertService:
    """Internal trusted service. Caller must validate source ownership."""

    def raise_alert(self, session, command, now):
        if command.type == 'sos':
            raise HTTPException(
                409,
                'SOS consent and emergency delivery belong to CC-16 and are not implemented yet'
            )

        if TYPE_SOURCE.get(command.type) != command.source_type:
            raise HTTPException(422, 'Alert type and source do not match')

        patient = locked_patient(session, command.patient_id)

        existing = session.scalar(
            select(Alert).where(
                Alert.patient_id == patient.id,
                Alert.dedupe_key == command.dedupe_key
            )
        )

        if existing:
            if (
                existing.type,
                existing.source_id,
                existing.source_type,
                existing.severity
            ) != (
                command.type,
                str(command.source_id),
                command.source_type,
                command.severity
            ):
                raise HTTPException(
                    409,
                    'Alert key already belongs to another payload'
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
                if command.type == 'missed_dose'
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
                    Membership.accepted_at.is_not(None)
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
                    Scope.ALERTS_READ
                )

                permissions.require(
                    session,
                    user_id,
                    patient.id,
                    SOURCE_SCOPE[command.source_type]
                )

            except HTTPException:
                continue

            recipient = AlertRecipient(
                alert_id=alert.id,
                user_id=user_id
            )

            session.add(recipient)
            session.flush()

            session.add(
                Delivery(
                    patient_id=patient.id,
                    alert_recipient_id=recipient.id,
                    recipient_user_id=user_id,
                    template_key=command.type,
                    dedupe_key=f'{alert.id}:{user_id}:in_app',
                    due_at=now
                )
            )

        session.flush()

        return UUID(alert.id)

    def delivery_allowed(self, session, delivery):
        """Check permissions immediately before notification dispatch."""

        recipient = session.get(
            AlertRecipient,
            delivery.alert_recipient_id
        )

        alert = session.get(
            Alert,
            recipient.alert_id
        ) if recipient else None

        if not alert or delivery.status != 'pending':
            return False

        try:
            permissions.require(
                session,
                delivery.recipient_user_id,
                delivery.patient_id,
                Scope.ALERTS_READ
            )

            permissions.require(
                session,
                delivery.recipient_user_id,
                delivery.patient_id,
                SOURCE_SCOPE[alert.source_type]
            )

            return True

        except (HTTPException, KeyError):
            return False

    def acknowledge(self, session, patient_id, alert_id, actor_user_id, now):
        """Acknowledge a missed-dose alert and stop future escalation."""

        permissions.require(
            session,
            actor_user_id,
            patient_id,
            Scope.ALERTS_WRITE
        )

        alert = session.scalar(
            select(Alert)
            .where(
                Alert.id == str(alert_id),
                Alert.patient_id == str(patient_id)
            )
            .with_for_update()
        )

        if not alert:
            raise HTTPException(404, 'Alert not found')

        if alert.type != 'missed_dose':
            raise HTTPException(409, 'This is not a missed-dose alert')

        if alert.status == 'acknowledged':
            return alert

        alert.status = 'acknowledged'
        alert.acknowledged_at = now
        alert.acknowledged_by = str(actor_user_id)
        alert.next_escalation_at = None

        deliveries = session.scalars(
            select(Delivery)
            .join(
                AlertRecipient,
                Delivery.alert_recipient_id == AlertRecipient.id
            )
            .where(
                AlertRecipient.alert_id == alert.id,
                Delivery.status == 'pending'
            )
        ).all()

        for delivery in deliveries:
            delivery.status = 'cancelled'

        session.flush()

        return alert
