"""CC-20 routes: audit log, private expiring exports and verified erasure (Sandip)."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.controllers.dependencies import Actor, current_actor
from app.core.database import get_db
from app.models.identity import utcnow
from app.schemas.contracts import Scope
from app.schemas.privacy import ErasureInput, ExportInput
from app.services import privacy as service
from app.services.access import permissions
from app.services.circle import locked_patient

router = APIRouter(prefix='/api/v1', tags=['privacy'])


def locked(db, actor, patient_id):
    # Lock the patient row first, then authorize: a concurrent revocation cannot slip in between.
    patient = locked_patient(db, patient_id)
    permissions.require(db, actor.user.id, patient.id, Scope.PRIVACY_MANAGE)
    return patient


@router.get('/patients/{patient_id}/audit')
def audit_log(patient_id: UUID, kind: Literal['view', 'change'] | None = None,
              offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
              actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    permissions.require(db, actor.user.id, patient_id, Scope.PRIVACY_MANAGE)
    items, total = service.audit_log(db, patient_id, kind, offset, limit)
    return dict(items=items, total=total, offset=offset, limit=limit)


@router.get('/patients/{patient_id}/privacy/exports')
def list_exports(patient_id: UUID, actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    permissions.require(db, actor.user.id, patient_id, Scope.PRIVACY_MANAGE)
    patient, _, scopes = permissions.context(db, actor.user.id, patient_id)
    return dict(items=[service.export_view(row, utcnow()) for row in service.own_exports(db, actor.user, patient_id)],
                can_erase=service.can_erase(actor.user, patient, scopes))


@router.post('/patients/{patient_id}/privacy/exports', status_code=201)
def create_export(patient_id: UUID, data: ExportInput,
                  actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient, now = locked(db, actor, patient_id), utcnow()
    row = service.create_export(db, actor.user, patient, data, now)
    db.commit()
    return service.export_view(row, now)


@router.get('/patients/{patient_id}/privacy/exports/{export_id}/download')
def download_export(patient_id: UUID, export_id: UUID,
                    actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient = locked(db, actor, patient_id)
    content = service.open_export(db, actor.user, patient, export_id, utcnow())
    db.commit()
    return Response(content, media_type='application/json',
                    headers={'Content-Disposition': 'attachment; filename="carecircle-export.json"'})


@router.post('/patients/{patient_id}/privacy/erasures', status_code=201)
def erase_patient(patient_id: UUID, data: ErasureInput,
                  actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient = locked(db, actor, patient_id)
    receipt = service.erase(db, actor.user, patient, data, utcnow())
    db.commit()
    return service.receipt_view(receipt)


@router.get('/privacy/erasures')
def erasure_receipts(actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    """The caller's own receipts. Not under a patient path, because the patient no longer exists."""
    return dict(items=[service.receipt_view(row) for row in service.receipts(db, actor.user)])
