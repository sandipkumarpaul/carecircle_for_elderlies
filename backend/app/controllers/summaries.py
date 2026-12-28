"""CC-15 routes (Saif): doctor summary PDF, expiring revocable share links, and the public token route"""
from datetime import date, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.dependencies import Actor, current_actor
from app.core.database import get_db
from app.models import ShareLink, SummarySnapshot
from app.models.identity import utcnow
from app.schemas.analytics import ShareRequest, SummaryRequest
from app.schemas.contracts import Scope
from app.services import analytics, summaries
from app.services.access import permissions
from app.services.circle import audit, locked_patient

router = APIRouter(prefix='/api/v1', tags=['summaries'])
public_router = APIRouter(prefix='/api/v1', tags=['summaries'])
MAX_DAYS = 92
PDF_HEADERS = {'Cache-Control': 'no-store', 'Content-Disposition': 'inline; filename="carecircle-summary.pdf"'}


def snapshot_with_shares(db, row, now):
    links = list(db.scalars(select(ShareLink).where(ShareLink.snapshot_id == row.id).order_by(ShareLink.created_at.desc(), ShareLink.id)))
    stats = summaries.share_stats(db, links)
    view = summaries.snapshot_view(row)
    view['shares'] = [summaries.share_view(l, *stats.get(l.id, (0, None)), now=now) for l in links]
    return view


@router.get('/patients/{patient_id}/summaries')
def list_summaries(patient_id: UUID, actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    permissions.require(db, actor.user.id, patient_id, Scope.SUMMARY_READ)
    now = utcnow()
    rows = db.scalars(select(SummarySnapshot).where(SummarySnapshot.patient_id == str(patient_id))
                      .order_by(SummarySnapshot.generated_at.desc(), SummarySnapshot.id).limit(20)).all()
    scopes = permissions.context(db, actor.user.id, patient_id)[2]
    readable = set(summaries.readable_sections(scopes))
    return dict(items=[dict(snapshot_with_shares(db, r, now), downloadable=set(r.sections) <= readable) for r in rows])


@router.post('/patients/{patient_id}/summaries', status_code=201)
def create_summary(patient_id: UUID, data: SummaryRequest, actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient = locked_patient(db, str(patient_id))
    permissions.require(db, actor.user.id, patient.id, Scope.SUMMARY_CREATE)
    now = utcnow()
    zone = ZoneInfo(patient.timezone)
    tomorrow = now.astimezone(zone).date() + timedelta(days=1)
    if (data.period_start is None) != (data.period_end is None):
        raise HTTPException(422, 'Give both start and end dates, or neither')
    start_day, end_day = data.period_start, data.period_end
    if start_day is None:
        end_day, start_day = tomorrow, tomorrow - timedelta(days=30)
    if start_day >= end_day:
        raise HTTPException(422, 'The start date must be before the end date')
    if end_day > tomorrow:
        raise HTTPException(422, 'The end date cannot be after tomorrow')
    if (end_day - start_day).days > MAX_DAYS:
        raise HTTPException(422, f'Choose a period of at most {MAX_DAYS} days')
    start, end = analytics.local_period(zone, start_day, end_day)
    row = summaries.create_snapshot(db, actor.user, patient, start, end, now)
    view = summaries.snapshot_view(row)
    db.commit()
    return view


@router.get('/patients/{patient_id}/summaries/{summary_id}/pdf')
def download_summary(patient_id: UUID, summary_id: UUID, actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    permissions.require(db, actor.user.id, patient_id, Scope.SUMMARY_READ)
    row = summaries.get_snapshot(db, patient_id, summary_id)
    summaries.require_sections(db, actor.user.id, patient_id, row)
    patient = permissions.context(db, actor.user.id, patient_id)[0]
    audit(db, actor.user, patient, 'summaries.downloaded', row)
    content = row.content
    db.commit()
    return Response(content, media_type='application/pdf', headers=PDF_HEADERS)


@router.post('/patients/{patient_id}/summaries/{summary_id}/shares', status_code=201)
def create_share(patient_id: UUID, summary_id: UUID, data: ShareRequest, actor: Actor = Depends(current_actor),
                 db: Session = Depends(get_db)):
    patient = locked_patient(db, str(patient_id))
    permissions.require(db, actor.user.id, patient.id, Scope.SUMMARY_CREATE)
    row = summaries.get_snapshot(db, patient.id, summary_id)
    summaries.require_sections(db, actor.user.id, patient.id, row)
    link, token = summaries.create_share(db, actor.user, patient, row, data.expires_in_hours, utcnow())
    view = dict(summaries.share_view(link), token=token, path=f'/api/v1/shares/{token}')
    db.commit()
    return view


@router.post('/patients/{patient_id}/summaries/{summary_id}/shares/{share_id}/revoke')
def revoke_share(patient_id: UUID, summary_id: UUID, share_id: UUID, actor: Actor = Depends(current_actor),
                 db: Session = Depends(get_db)):
    patient = locked_patient(db, str(patient_id))
    permissions.require(db, actor.user.id, patient.id, Scope.SUMMARY_CREATE)
    row = summaries.get_snapshot(db, patient.id, summary_id)
    link = db.scalar(select(ShareLink).where(ShareLink.id == str(share_id), ShareLink.snapshot_id == row.id))
    if not link:
        raise HTTPException(404, 'Share link not found')
    now = utcnow()
    summaries.revoke_share(db, actor.user, patient, link, now)
    view = summaries.share_view(link, now=now)
    db.commit()
    return view


@public_router.get('/shares/{token}')
def open_share(token: str, db: Session = Depends(get_db)):
    """Public and read-only"""
    now = utcnow()
    outcome, snapshot, _ = summaries.open_share(db, token, now) if 8 <= len(token) <= 200 else ('unknown', None, None)
    content = snapshot.content if outcome == 'served' else None
    db.commit()
    if outcome == 'served':
        return Response(content, media_type='application/pdf', headers=PDF_HEADERS)
    if outcome == 'unknown':
        raise HTTPException(404, 'This link is not valid.')
    raise HTTPException(410, 'This link has expired or was withdrawn.')
