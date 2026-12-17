"""CC-16 routes: health card, emergency profile and contacts, SOS trigger and history (Sandip)."""
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.controllers.dependencies import Actor, current_actor
from app.core.database import get_db
from app.models.identity import utcnow
from app.schemas.contracts import Scope
from app.schemas.emergency import EmergencyContactInput, EmergencyProfileInput, SosInput
from app.services import emergency as service
from app.services.access import permissions
from app.services.circle import locked_patient

router = APIRouter(prefix='/api/v1/patients/{patient_id}', tags=['sos and health card'])


def readable(db, actor, patient_id, scope):
    """Require one scope; return the patient and all of the actor's current scopes for them."""
    permissions.require(db, actor.user.id, patient_id, scope)
    patient, _, scopes = permissions.context(db, actor.user.id, patient_id)
    return patient, scopes


def locked(db, actor, patient_id, scope):
    # Lock the patient row first, then authorize: a concurrent revocation cannot slip in between.
    patient = locked_patient(db, patient_id)
    permissions.require(db, actor.user.id, patient.id, scope)
    return patient


@router.get('/health-card')
def health_card(patient_id: UUID, actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient, scopes = readable(db, actor, patient_id, Scope.ALERTS_READ)
    can_manage = Scope.CIRCLE_MANAGE.value in scopes
    return dict(card=service.card_for_viewer(service.health_card(db, patient, utcnow()), scopes),
                profile=service.profile_view(service.profile(db, patient.id)),
                contacts=[service.contact_view(c, can_manage) for c in service.active_contacts(db, patient.id)],
                can_manage=can_manage, can_trigger=Scope.ALERTS_WRITE.value in scopes, notice=service.NO_DISPATCH)


@router.put('/emergency-profile')
def save_profile(patient_id: UUID, data: EmergencyProfileInput,
                 actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient = locked(db, actor, patient_id, Scope.CIRCLE_MANAGE)
    result = service.save_profile(db, actor.user, patient, data)
    db.commit()
    return result


@router.post('/emergency-contacts', status_code=201)
def add_contact(patient_id: UUID, data: EmergencyContactInput,
                actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient = locked(db, actor, patient_id, Scope.CIRCLE_MANAGE)
    row = service.add_contact(db, actor.user, patient, data, utcnow())
    db.commit()
    return service.contact_view(row, True)


@router.delete('/emergency-contacts/{contact_id}', status_code=204)
def remove_contact(patient_id: UUID, contact_id: UUID,
                   actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient = locked(db, actor, patient_id, Scope.CIRCLE_MANAGE)
    service.remove_contact(db, actor.user, patient, contact_id, utcnow())
    db.commit()
    return Response(status_code=204)


@router.post('/sos', status_code=201)
def trigger_sos(patient_id: UUID, data: SosInput, response: Response,
                actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient = locked(db, actor, patient_id, Scope.ALERTS_WRITE)
    event, created = service.trigger(db, actor.user, patient, data, utcnow())
    result = service.event_view(db, event, permissions.context(db, actor.user.id, patient.id)[2])
    db.commit()
    if not created:
        response.status_code = 200
    return result


@router.get('/sos')
def sos_history(patient_id: UUID, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient, scopes = readable(db, actor, patient_id, Scope.ALERTS_READ)
    rows, total = service.history(db, patient.id, offset, limit)
    return dict(items=[service.event_view(db, e, scopes) for e in rows], total=total, offset=offset, limit=limit)
