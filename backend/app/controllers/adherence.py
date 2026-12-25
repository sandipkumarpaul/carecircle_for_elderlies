"""API endpoints for medicine dose reminders and confirmation."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.dependencies import Actor, current_actor
from app.core.database import get_db
from app.models.doses import DoseEvent
from app.models.identity import utcnow
from app.models.medicines import Medicine, PrescriptionItem
from app.schemas.adherence import AdherenceActionInput
from app.schemas.contracts import RecordAdherenceCommand, Scope
from app.services.access import permissions
from app.services.circle import locked_patient
from app.services.adherence import adherence_service


router = APIRouter(prefix="/api/v1", tags=["adherence"])


def patient_access(db, actor, patient_id, write=False):
    """Check whether the current user can access this patient's doses."""

    patient = locked_patient(db, str(patient_id))

    required_scope = (
        Scope.ADHERENCE_WRITE if write else Scope.ADHERENCE_READ
    )

    permissions.require(
        db,
        actor.user.id,
        patient.id,
        required_scope,
    )

    return patient


@router.get("/patients/{patient_id}/doses")
def upcoming_doses(
    patient_id: UUID,
    actor: Actor = Depends(current_actor),
    db: Session = Depends(get_db),
):
    patient = patient_access(db, actor, patient_id)

    statement = (
        select(DoseEvent, Medicine)
        .join(
            PrescriptionItem,
            DoseEvent.prescription_item_id == PrescriptionItem.id,
        )
        .join(
            Medicine,
            PrescriptionItem.medicine_id == Medicine.id,
        )
        .where(
            DoseEvent.patient_id == patient.id,
            DoseEvent.status == "pending",
        )
        .order_by(DoseEvent.scheduled_at)
        .limit(100)
    )

    rows = db.execute(statement).all()

    items = []

    for event, medicine in rows:
        items.append({
            "id": event.id,
            "medicine_name": medicine.brand_name,
            "generic_name": medicine.generic_name,
            "quantity": str(event.quantity),
            "unit": event.unit,
            "scheduled_at": event.scheduled_at,
            "status": event.status,
            "snoozed_until": event.snoozed_until,
            "snooze_count": event.snooze_count,
        })

    return {"items": items}


@router.post(
    "/patients/{patient_id}/doses/{dose_event_id}/adherence"
)
def confirm_dose(
    patient_id: UUID,
    dose_event_id: UUID,
    data: AdherenceActionInput,
    actor: Actor = Depends(current_actor),
    db: Session = Depends(get_db),
):
    patient = patient_access(
        db,
        actor,
        patient_id,
        write=True,
    )

    now = utcnow()

    command = RecordAdherenceCommand(
        patient_id=patient.id,
        dose_event_id=dose_event_id,
        actor_user_id=actor.user.id,
        action=data.action,
        occurred_at=now,
        idempotency_key=data.idempotency_key,
    )

    record_id = adherence_service.record(
        db,
        command,
        now,
    )

    db.commit()

    return {
        "record_id": str(record_id),
        "dose_event_id": str(dose_event_id),
        "action": data.action,
        "message": "Dose confirmation recorded successfully",
    }
@router.post("/patients/{patient_id}/alerts/{alert_id}/acknowledge")
def acknowledge_missed_dose_alert(
    patient_id: UUID,
    alert_id: UUID,
    actor: Actor = Depends(current_actor),
    db: Session = Depends(get_db),
):
    now = utcnow()

    alert = alert_service.acknowledge(
        db,
        patient_id,
        alert_id,
        actor.user.id,
        now,
    )

    db.commit()

    return {
        "alert_id": str(alert.id),
        "status": alert.status,
        "acknowledged_at": alert.acknowledged_at,
        "acknowledged_by": str(alert.acknowledged_by),
        "message": "Missed-dose alert acknowledged successfully",
    }