"""CC-09 route (Saif): read stored risk scores"""
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers.dependencies import Actor, current_actor
from app.core.database import get_db
from app.models.identity import utcnow
from app.schemas.contracts import Scope
from app.services import risk
from app.services.access import permissions

router = APIRouter(prefix='/api/v1/patients', tags=['risk'])


@router.get('/{patient_id}/risk')
def stored_risk(patient_id: UUID, actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    permissions.require(db, actor.user.id, patient_id, Scope.ADHERENCE_READ)
    patient, _, scopes = permissions.context(db, actor.user.id, patient_id)
    info = risk.status()
    items = risk.upcoming_view(db, patient, utcnow(), Scope.MEDICINES_READ.value in scopes) if info['available'] else []
    return dict(model=info, items=items)
