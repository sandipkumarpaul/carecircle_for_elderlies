"""Daily patient check-in API endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers.dependencies import Actor, current_actor
from app.core.database import get_db
from app.schemas.checkins import DailyCheckinInput
from app.schemas.contracts import Scope
from app.services import checkins
from app.services.access import permissions
from app.services.circle import audit, locked_patient


router = APIRouter(
    prefix="/api/v1/patients/{patient_id}/checkins",
    tags=["daily check-ins"],
)


def checkin_data(item):
    return {
        "id": str(item.id),
        "patient_id": str(item.patient_id),
        "submitted_by": str(item.submitted_by),
        "local_date": item.local_date,
        "timezone": item.timezone,
        "response": item.response,
        "submitted_at": item.submitted_at,
    }


@router.get("")
def get_checkins(
    patient_id: str,
    actor: Actor = Depends(current_actor),
    db: Session = Depends(get_db),
):
    permissions.require(
        db,
        actor.user.id,
        patient_id,
        Scope.ADHERENCE_READ,
    )

    records = checkins.list_checkins(db, patient_id)
    return [checkin_data(item) for item in records]


@router.post("")
def create_checkin(
    patient_id: str,
    data: DailyCheckinInput,
    actor: Actor = Depends(current_actor),
    db: Session = Depends(get_db),
):
    patient = locked_patient(db, patient_id)

    permissions.require(
        db,
        actor.user.id,
        patient_id,
        Scope.ADHERENCE_WRITE,
    )

    record = checkins.submit_checkin(
        db=db,
        patient=patient,
        actor_user_id=actor.user.id,
        response=data.response,
    )

    audit(
        db,
        actor.user,
        patient,
        "checkin.submitted",
        record,
    )

    db.commit()
    db.refresh(record)

    return checkin_data(record)