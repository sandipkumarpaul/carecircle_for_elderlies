
"""Record medicine dose confirmation actions."""

from datetime import timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.doses import DoseEvent
from app.models.adherence import AdherenceRecord
from app.models.identity import AuditEvent
from app.schemas.contracts import RecordAdherenceCommand


class AdherenceService:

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
            select(AdherenceRecord).where(
                AdherenceRecord.idempotency_key
                == str(command.idempotency_key)
            )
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

            if event.snooze_count >= 2:
                raise HTTPException(
                    409,
                    "Maximum snooze limit reached",
                )

            event.snooze_count += 1

            event.snoozed_until = min(
                occurred_at + timedelta(minutes=10),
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

        # All other actions require a pending dose.
        if event.status != "pending":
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

        return UUID(record.id)


adherence_service = AdherenceService()
