
"""Record medicine dose confirmation actions."""

from datetime import timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.doses import DoseEvent
from app.models.adherence import AdherenceRecord
from app.models.identity import Alert, AlertRecipient, AuditEvent, Delivery
from app.models.medicines import Medicine, PrescriptionItem
from app.schemas.contracts import RecordAdherenceCommand


MAX_SNOOZES = 2
SNOOZE_MINUTES = 10

# Unanswered doses older than this are no longer shown as due reminders.
DUE_LOOKBACK = timedelta(hours=24)


class AdherenceService:

    def due_doses(self, session: Session, patient_id: str, now) -> list[dict]:
        """Return unanswered doses whose scheduled time has arrived."""

        now = now.astimezone(timezone.utc)

        rows = session.execute(
            select(DoseEvent, PrescriptionItem, Medicine)
            .join(
                PrescriptionItem,
                PrescriptionItem.id == DoseEvent.prescription_item_id,
            )
            .join(Medicine, Medicine.id == PrescriptionItem.medicine_id)
            .where(
                DoseEvent.patient_id == str(patient_id),
                DoseEvent.status.in_(("pending", "missed")),
                DoseEvent.scheduled_at <= now,
                DoseEvent.scheduled_at > now - DUE_LOOKBACK,
            )
            .order_by(DoseEvent.scheduled_at, DoseEvent.id)
            .limit(100)
        ).all()

        items = []

        for event, item, medicine in rows:

            if event.snoozed_until and event.snoozed_until > now:
                state = "snoozed"

            elif now >= event.grace_until:
                state = "overdue"

            else:
                state = "due"

            items.append({
                "id": event.id,
                "medicine_name": medicine.brand_name,
                "generic_name": medicine.generic_name,
                "strength": medicine.strength,
                "quantity": str(event.quantity),
                "unit": event.unit,
                "timezone": item.timezone,
                "instructions": item.instructions,
                "scheduled_at": event.scheduled_at,
                "grace_until": event.grace_until,
                "snoozed_until": event.snoozed_until,
                "snooze_count": event.snooze_count,
                "can_snooze": (
                    state != "overdue"
                    and event.snooze_count < MAX_SNOOZES
                ),
                "state": state,
            })

        return items

    def record(
        self,
        session: Session,
        command: RecordAdherenceCommand,
        now,
    ) -> UUID:

        now = now.astimezone(timezone.utc)
        occurred_at = command.occurred_at.astimezone(timezone.utc)

        # An action cannot be recorded in the future.
        if occurred_at > now:
            raise HTTPException(
                422,
                "Action time cannot be in the future",
            )

        # Lock the dose first to prevent simultaneous updates.
        event = session.scalar(
            select(DoseEvent)
            .where(
                DoseEvent.id == str(command.dose_event_id),
                DoseEvent.patient_id == str(command.patient_id),
            )
            .with_for_update()
        )

        if not event:
            raise HTTPException(
                404,
                "Dose event not found",
            )

        # Check whether this request was already processed.
        previous = session.scalar(
            select(AdherenceRecord)
            .where(
                AdherenceRecord.idempotency_key
                == str(command.idempotency_key)
            )
            .with_for_update()
        )

        if previous:

            same_request = (
                previous.patient_id == str(command.patient_id)
                and previous.dose_event_id == str(command.dose_event_id)
                and previous.actor_user_id
                == (
                    str(command.actor_user_id)
                    if command.actor_user_id
                    else None
                )
                and previous.action == command.action
            )

            if not same_request:
                raise HTTPException(
                    409,
                    "Idempotency key was used for another action",
                )

            # Return the original record without processing twice.
            return UUID(previous.id)

        # Handle snooze requests.
        if command.action == "snoozed":

            if event.status != "pending":
                raise HTTPException(
                    409,
                    "This dose is no longer pending",
                )

            if occurred_at >= event.grace_until:
                raise HTTPException(
                    409,
                    "This dose can no longer be snoozed",
                )

            if event.snooze_count >= MAX_SNOOZES:
                raise HTTPException(
                    409,
                    "Maximum snooze limit reached",
                )

            event.snooze_count += 1

            event.snoozed_until = min(
                occurred_at + timedelta(minutes=SNOOZE_MINUTES),
                event.grace_until,
            )

            # Store snooze action for idempotency and history.
            record = AdherenceRecord(
                patient_id=str(command.patient_id),
                dose_event_id=event.id,
                actor_user_id=str(command.actor_user_id),
                action="snoozed",
                occurred_at=occurred_at,
                idempotency_key=str(command.idempotency_key),
            )

            session.add(record)

            session.add(
                AuditEvent(
                    patient_id=event.patient_id,
                    actor_user_id=str(command.actor_user_id),
                    action="dose.snoozed",
                    resource_type="dose_events",
                    resource_id=event.id,
                    occurred_at=occurred_at,
                )
            )

            session.flush()

            # The dose remains pending after snoozing.
            return UUID(record.id)

        # All other actions require an unanswered dose.
        # A missed dose still accepts a late taken or skipped answer.
        late_answer = (
            event.status == "missed"
            and command.action != "missed"
        )

        if event.status != "pending" and not late_answer:
            raise HTTPException(
                409,
                "This dose is no longer pending",
            )

        # Handle system-generated missed action.
        if command.action == "missed":

            if occurred_at < event.grace_until:
                raise HTTPException(
                    409,
                    "Dose cannot be marked missed before its deadline",
                )

            event.status = "missed"

        elif command.action == "taken":

            event.status = "taken"

        elif command.action == "skipped":

            event.status = "skipped"

        event.snoozed_until = None

        if late_answer:
            self.close_missed_alert(
                session,
                event,
                command.actor_user_id,
                now,
            )

        # Save the adherence action.
        record = AdherenceRecord(
            patient_id=str(command.patient_id),
            dose_event_id=event.id,
            actor_user_id=(
                str(command.actor_user_id)
                if command.actor_user_id
                else None
            ),
            action=command.action,
            occurred_at=occurred_at,
            idempotency_key=str(command.idempotency_key),
        )

        session.add(record)

        # Save an audit entry for the action.
        session.add(
            AuditEvent(
                patient_id=event.patient_id,
                actor_user_id=(
                    str(command.actor_user_id)
                    if command.actor_user_id
                    else None
                ),
                action=f"dose.{command.action}",
                resource_type="dose_events",
                resource_id=event.id,
                occurred_at=occurred_at,
            )
        )

        session.flush()

        # CC-11: Deduct stock only when the dose is marked as taken.
        # This uses the same database transaction as adherence recording.
        if command.action == "taken":

            from app.services.stock import stock_service

            stock_service.record_consumption(
                session,
                event,
                occurred_at,
            )

        return UUID(record.id)

    def close_missed_alert(
        self,
        session: Session,
        event,
        actor_user_id,
        now,
    ):
        """Stop missed-dose alerts after the dose receives an answer."""

        alerts = session.scalars(
            select(Alert).where(
                Alert.patient_id == event.patient_id,
                Alert.type == "missed_dose",
                Alert.source_id == event.id,
                Alert.status != "resolved",
            )
        ).all()

        for alert in alerts:

            alert.status = "resolved"
            alert.resolved_by = str(actor_user_id)
            alert.resolved_at = now
            alert.next_escalation_at = None

            session.execute(
                update(Delivery)
                .where(
                    Delivery.status == "pending",
                    Delivery.alert_recipient_id.in_(
                        select(AlertRecipient.id).where(
                            AlertRecipient.alert_id == alert.id
                        )
                    ),
                )
                .values(status="cancelled")
            )


adherence_service = AdherenceService()
