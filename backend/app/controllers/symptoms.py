"""CC-13 routes: symptom diary, history and possible medicine associations (Tanjila)."""
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app.controllers.dependencies import Actor, current_actor
from app.core.database import get_db
from app.models.identity import utcnow
from app.schemas.contracts import Scope
from app.schemas.symptoms import AssociationInput, Severity, SymptomCreate, SymptomSettingsInput
from app.services import symptoms as service
from app.services.access import permissions
from app.services.circle import locked_patient

router = APIRouter(prefix='/api/v1', tags=['symptoms'])


def read_access(db, actor, patient_id):
    """Require symptom read access; report whether medicine details may also be shown."""
    permissions.require(db, actor.user.id, patient_id, Scope.SYMPTOMS_READ)
    _, _, scopes = permissions.context(db, actor.user.id, patient_id)
    return Scope.MEDICINES_READ.value in scopes


def write_access(db, actor, patient_id, scope=Scope.SYMPTOMS_WRITE):
    # Lock the patient row first, then authorize: a concurrent revocation cannot slip in between.
    patient = locked_patient(db, str(patient_id))
    permissions.require(db, actor.user.id, patient.id, scope)
    return patient


def respond(db, patient_id, symptoms, show_medicines):
    changes = service.medicine_changes(db, patient_id) if show_medicines else []
    days = service.window_days(db, patient_id)
    names = service.names_for(db, symptoms)
    return [service.view(s, names, changes, days, show_medicines) for s in symptoms], days


@router.get('/patients/{patient_id}/symptoms')
def list_symptoms(patient_id: UUID, severity: Severity | None = None,
                  start: AwareDatetime | None = Query(None, alias='from'),
                  end: AwareDatetime | None = Query(None, alias='to'),
                  offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                  actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    show_medicines = read_access(db, actor, patient_id)
    rows, total = service.history(db, patient_id, severity, start, end, offset, limit)
    items, days = respond(db, patient_id, rows, show_medicines)
    return dict(items=items, total=total, offset=offset, limit=limit, association_window_days=days,
                medicine_details_visible=show_medicines, disclaimer=service.DISCLAIMER)


@router.post('/patients/{patient_id}/symptoms', status_code=201)
def record_symptom(patient_id: UUID, data: SymptomCreate,
                   actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient = write_access(db, actor, patient_id)
    symptom = service.record(db, actor.user, patient, data, utcnow())
    show_medicines = read_access(db, actor, patient_id)
    [result], _ = respond(db, patient.id, [symptom], show_medicines)
    db.commit()
    return result


@router.get('/patients/{patient_id}/symptoms/{symptom_id}')
def get_symptom(patient_id: UUID, symptom_id: UUID,
                actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    show_medicines = read_access(db, actor, patient_id)
    symptom = service.get_or_404(db, patient_id, symptom_id)
    [result], _ = respond(db, patient_id, [symptom], show_medicines)
    return result


@router.put('/patients/{patient_id}/symptoms/{symptom_id}/association')
def flag_association(patient_id: UUID, symptom_id: UUID, data: AssociationInput,
                     actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient = write_access(db, actor, patient_id)
    # Choosing a medicine needs medicine visibility as well as symptom write access.
    permissions.require(db, actor.user.id, patient.id, Scope.MEDICINES_READ)
    symptom = service.get_or_404(db, patient.id, symptom_id)
    symptom = service.set_association(db, actor.user, patient, symptom, data, utcnow())
    [result], _ = respond(db, patient.id, [symptom], True)
    db.commit()
    return result


@router.get('/patients/{patient_id}/symptom-settings')
def get_settings(patient_id: UUID, actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    read_access(db, actor, patient_id)
    return dict(association_window_days=service.window_days(db, patient_id))


@router.put('/patients/{patient_id}/symptom-settings')
def save_settings(patient_id: UUID, data: SymptomSettingsInput,
                  actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient = write_access(db, actor, patient_id)
    result = service.save_settings(db, actor.user, patient, data)
    db.commit()
    return result
