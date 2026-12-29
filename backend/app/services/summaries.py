"""CC-15 doctor summary and share links"""
import hashlib
import secrets
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select

from app.core.security import digest
from app.models import AuditEvent, Membership, ShareAccessLog, ShareLink, SummarySnapshot, Symptom, Vital
from app.models.identity import utcnow
from app.models.medicines import Medicine, PrescriptionItem, PrescriptionVersion
from app.schemas.contracts import Scope
from app.services import analytics, summary_pdf
from app.services import medicines as medicine_service
from app.services.access import permissions
from app.services.circle import audit

SECTION_SCOPE = dict(medicines=Scope.MEDICINES_READ, adherence=Scope.ADHERENCE_READ, vitals=Scope.VITALS_READ,
                     symptoms=Scope.SYMPTOMS_READ)
VITAL_LABELS = dict(bp='Blood pressure', sugar='Blood sugar', weight='Weight', spo2='Oxygen saturation')
MAX_SYMPTOMS = 60


def readable_sections(scopes) -> list[str]:
    return [name for name, scope in SECTION_SCOPE.items() if scope.value in scopes]


def number(value) -> str:
    return format(Decimal(value).normalize(), 'f')


def reading(v) -> str:
    base = f'{number(v.value)}/{number(v.secondary_value)}' if v.secondary_value is not None else number(v.value)
    return f'{base} {v.unit}'


def collect(session, patient, sections: list[str], start: datetime, end: datetime, now: datetime) -> dict:
    zone = ZoneInfo(patient.timezone)
    local = lambda t: t.astimezone(zone).strftime('%d %b %Y %H:%M')  # noqa: E731
    last_day = (end.astimezone(zone) - timedelta(seconds=1)).date()
    data = dict(patient_name=patient.display_name, timezone=patient.timezone, sections=sections,
                period_label=f'{start.astimezone(zone):%d %b %Y} to {last_day:%d %b %Y}', generated_label=local(now))
    if 'medicines' in sections:
        data['allergies'] = list(patient.allergies or [])
        current = medicine_service.active_items(session, patient.id, now)  # same meaning of "current" as the medicines screen
        rows = sorted(((i, m) for i, m, _ in current), key=lambda r: (r[1].brand_name, r[0].id))
        data['medicines'] = [dict(
            name=m.brand_name, generic_name=m.generic_name, strength=m.strength,
            dose=f'{number(i.quantity_per_dose)} {i.unit}', times=', '.join(i.times_local) if i.times_local else 'As needed',
            notes='; '.join(x for x in (i.meal_relation.replace('_', ' '), i.instructions or '') if x)) for i, m in rows]
    if 'adherence' in sections:
        data['adherence'] = analytics.summary(session, patient, start, end, now, 'medicines' in sections)
    if 'vitals' in sections:
        kinds = {}
        for v in session.scalars(select(Vital).where(Vital.patient_id == patient.id, Vital.observed_at >= start,
                                                     Vital.observed_at < end).order_by(Vital.observed_at, Vital.id)):
            kinds.setdefault(v.kind, []).append(v)
        data['vitals'] = [dict(
            label=VITAL_LABELS.get(kind, kind), count=len(items), latest=f'{reading(items[-1])} on {local(items[-1].observed_at)}',
            range=f"{reading(min(items, key=lambda x: x.value))} - {reading(max(items, key=lambda x: x.value))}")
            for kind, items in sorted(kinds.items())]
    if 'symptoms' in sections:
        names = {}
        in_period = (Symptom.patient_id == patient.id, Symptom.occurred_at >= start, Symptom.occurred_at < end)
        data['symptoms_total'] = session.scalar(select(func.count()).select_from(Symptom).where(*in_period))
        newest = session.scalars(select(Symptom).where(*in_period).order_by(Symptom.occurred_at.desc(), Symptom.id.desc()).limit(MAX_SYMPTOMS))
        entries = sorted(newest, key=lambda s: (s.occurred_at, s.id))  # keep the newest entries, shown oldest first
        if 'medicines' in sections:
            ids = {s.related_item_id for s in entries if s.related_item_id}
            if ids:
                names = {i.id: m.brand_name for i, m in session.execute(select(PrescriptionItem, Medicine).join(
                    Medicine, Medicine.id == PrescriptionItem.medicine_id).where(PrescriptionItem.id.in_(ids)))}
        data['symptoms'] = [dict(
            when=local(s.occurred_at), severity=s.severity, flagged=s.possible_side_effect,
            text=s.description + (f" (possible link to {names.get(s.related_item_id, 'a medicine')})" if s.possible_side_effect else ''))
            for s in entries]
    return data


def create_snapshot(session, actor, patient, start: datetime, end: datetime, now: datetime) -> SummarySnapshot:
    scopes = permissions.context(session, actor.id, patient.id)[2]
    sections = readable_sections(scopes)
    if not sections:
        raise HTTPException(403, 'Your care-circle access does not include any records for a summary')
    pdf = summary_pdf.build(collect(session, patient, sections, start, end, now))
    row = SummarySnapshot(patient_id=patient.id, created_by=actor.id, period_start=start, period_end=end, timezone=patient.timezone,
                          sections=sections, storage_key='database', content=pdf, size_bytes=len(pdf),
                          sha256=hashlib.sha256(pdf).hexdigest(), generated_at=now)
    session.add(row)
    session.flush()
    audit(session, actor, patient, 'summaries.created', row)
    session.flush()
    return row


def get_snapshot(session, patient_id, snapshot_id) -> SummarySnapshot:
    row = session.scalar(select(SummarySnapshot).where(SummarySnapshot.id == str(snapshot_id), SummarySnapshot.patient_id == str(patient_id)))
    if not row:
        raise HTTPException(404, 'Summary not found')
    return row


def require_sections(session, user_id, patient_id, snapshot):
    """The caller must be able to read every domain the summary contains"""
    scopes = permissions.context(session, user_id, patient_id)[2]
    if not set(snapshot.sections) <= set(readable_sections(scopes)):
        raise HTTPException(403, 'Your care-circle access does not include everything in this summary')


def snapshot_view(row, shares=()):
    return dict(id=row.id, period_start=row.period_start, period_end=row.period_end, timezone=row.timezone, sections=row.sections,
                generated_at=row.generated_at, size_bytes=row.size_bytes, created_by=row.created_by,
                shares=[share_view(s, n, last) for s, n, last in shares])


def share_state(link, now) -> str:
    return 'revoked' if link.revoked_at else 'expired' if link.expires_at <= now else 'active'


def share_view(link, accesses=0, last=None, now=None):
    return dict(id=link.id, snapshot_id=link.snapshot_id, status=share_state(link, now or utcnow()), expires_at=link.expires_at,
                revoked_at=link.revoked_at, created_at=link.created_at, accesses=accesses, last_accessed_at=last)


def create_share(session, actor, patient, snapshot, hours: int, now: datetime):
    """Returns (link, raw_token)"""
    token = secrets.token_urlsafe(32)
    link = ShareLink(snapshot_id=snapshot.id, token_hash=digest(token), expires_at=now + timedelta(hours=hours), created_by=actor.id)
    session.add(link)
    session.flush()
    audit(session, actor, patient, 'summaries.share_created', link)
    session.flush()
    return link, token


def share_stats(session, links):
    if not links:
        return {}
    rows = session.execute(select(ShareAccessLog.share_link_id, func.count(), func.max(ShareAccessLog.accessed_at)).where(
        ShareAccessLog.share_link_id.in_([l.id for l in links]), ShareAccessLog.outcome == 'served').group_by(ShareAccessLog.share_link_id))
    return {i: (n, last) for i, n, last in rows}


def revoke_share(session, actor, patient, link, now):
    if link.revoked_at is None:
        link.revoked_at = now
        audit(session, actor, patient, 'summaries.share_revoked', link)
        session.flush()
    return link


def membership_unbroken(session, link) -> bool:
    """A link belongs to the maker's membership as it was when the link was made. Accepting a new invitation resets
    accepted_at on the same row, so a person who was removed and invited back does not bring their old links back."""
    accepted = session.scalar(select(Membership.accepted_at).where(
        Membership.patient_id == session.get(SummarySnapshot, link.snapshot_id).patient_id, Membership.user_id == link.created_by))
    return accepted is not None and accepted <= link.created_at


def open_share(session, token: str, now: datetime):
    """Resolve a public token to (outcome, snapshot)"""
    link = session.scalar(select(ShareLink).where(ShareLink.token_hash == digest(token)).with_for_update())
    if not link:
        return 'unknown', None, None
    snapshot = session.get(SummarySnapshot, link.snapshot_id)
    outcome = 'revoked' if link.revoked_at else 'expired' if link.expires_at <= now else 'served'
    if outcome == 'served':
        try:
            _, role, scopes = permissions.context(session, link.created_by, snapshot.patient_id)
            if not (Scope.SUMMARY_READ.value in scopes and set(snapshot.sections) <= set(readable_sections(scopes))):
                outcome = 'denied'
            elif role != 'patient' and not membership_unbroken(session, link):
                outcome = 'denied'
        except HTTPException:
            outcome = 'denied'
    session.add(ShareAccessLog(share_link_id=link.id, accessed_at=now, outcome=outcome))
    if outcome == 'served':
        session.add(AuditEvent(patient_id=snapshot.patient_id, actor_user_id=None, action='summaries.shared_view_downloaded',
                               resource_type='share_links', resource_id=link.id))
    session.flush()
    return outcome, snapshot, link
