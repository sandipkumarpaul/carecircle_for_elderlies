"""CC-10 routes: adherence analytics and the weekly digest (Saif). Controllers authorize and own the transaction."""
from datetime import date, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers.dependencies import Actor, current_actor
from app.core.database import get_db
from app.models import DigestDelivery, DigestRun, User
from app.models.identity import utcnow
from app.schemas.analytics import DigestRequest
from app.schemas.contracts import Scope
from app.services import analytics, digests
from app.services.access import permissions
from app.services.circle import locked_patient

router = APIRouter(prefix='/api/v1', tags=['analytics'])
MAX_DAYS = 92


@router.get('/patients/{patient_id}/analytics/adherence')
def adherence_analytics(patient_id: UUID, start: date | None = None, end: date | None = None,
                        actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    """Dashboard numbers for patient-local days [start, end). Default: the last 7 days including today."""
    permissions.require(db, actor.user.id, patient_id, Scope.ADHERENCE_READ)
    patient, _, scopes = permissions.context(db, actor.user.id, patient_id)
    now = utcnow()
    zone = ZoneInfo(patient.timezone)
    tomorrow = now.astimezone(zone).date() + timedelta(days=1)
    if (start is None) != (end is None):
        raise HTTPException(422, 'Give both start and end dates, or neither')
    if start is None:
        end, start = tomorrow, tomorrow - timedelta(days=7)
    if start >= end:
        raise HTTPException(422, 'The start date must be before the end date')
    if end > tomorrow:
        raise HTTPException(422, 'The end date cannot be after tomorrow')
    if (end - start).days > MAX_DAYS:
        raise HTTPException(422, f'Choose a period of at most {MAX_DAYS} days')
    first, last = analytics.local_period(zone, start, end)
    return analytics.summary(db, patient, first, last, now, Scope.MEDICINES_READ.value in scopes)


def names_for(db, runs_deliveries):
    ids = {d.recipient_user_id for d in runs_deliveries}
    return {u.id: u.display_name for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


@router.get('/patients/{patient_id}/digests')
def list_digests(patient_id: UUID, offset: int = Query(0, ge=0), limit: int = Query(10, ge=1, le=100),
                 actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    permissions.require(db, actor.user.id, patient_id, Scope.ADHERENCE_READ)
    _, _, scopes = permissions.context(db, actor.user.id, patient_id)
    can_manage = Scope.CIRCLE_MANAGE.value in scopes
    query = select(DigestRun).where(DigestRun.patient_id == str(patient_id))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    runs = db.scalars(query.order_by(DigestRun.week_start.desc(), DigestRun.id).offset(offset).limit(limit)).all()
    deliveries = db.scalars(select(DigestDelivery).where(DigestDelivery.digest_run_id.in_([r.id for r in runs]))
                            .order_by(DigestDelivery.created_at, DigestDelivery.id)).all() if runs else []
    names = names_for(db, deliveries) if can_manage else {}
    items = [digests.run_view(r, [d for d in deliveries if d.digest_run_id == r.id], actor.user.id, names, can_manage) for r in runs]
    return dict(items=items, total=total, offset=offset, limit=limit)


@router.post('/patients/{patient_id}/digests')
def create_digest(patient_id: UUID, data: DigestRequest, response: Response,
                  actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    """Create the digest for a finished week now. A week already generated is returned unchanged (200)."""
    patient = locked_patient(db, str(patient_id))
    permissions.require(db, actor.user.id, patient.id, Scope.CIRCLE_MANAGE)
    permissions.require(db, actor.user.id, patient.id, Scope.ADHERENCE_READ)
    now = utcnow()
    week = data.week_start
    if week is None:
        today = now.astimezone(ZoneInfo(patient.timezone)).date()
        week = today - timedelta(days=today.weekday() + 7)
    run, created = digests.generate(db, patient, week, now, requested_by=actor.user.id)
    deliveries = db.scalars(select(DigestDelivery).where(DigestDelivery.digest_run_id == run.id)
                            .order_by(DigestDelivery.created_at, DigestDelivery.id)).all()
    view = digests.run_view(run, deliveries, actor.user.id, names_for(db, deliveries), True)
    db.commit()
    response.status_code = 201 if created else 200
    return view
