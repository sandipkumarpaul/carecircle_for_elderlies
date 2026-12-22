"""CC-10 weekly adherence digest. Services flush but never commit; the caller owns the transaction.

A digest covers one completed patient-local week (Monday 00:00 to the next Monday 00:00) and is produced after
Monday 09:00 patient-local time. UNIQUE(patient_id, week_start) means a week is generated once; UNIQUE(digest_run,
recipient) means each authorized recipient gets one email per week. Email is sent by `python -m app.dispatch_digest`
(never inline in a request) and is at-least-once: a crash after the mail server accepts a message can resend it.
The numbers come from services/analytics.totals, the same function the dashboard uses.
"""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import exists, select

from app.models import AuditEvent, DigestDelivery, DigestRun, DoseEvent, Membership, Patient, User
from app.models.identity import AlertPreference
from app.schemas.contracts import Scope
from app.services.access import permissions
from app.services.analytics import local_period, percent, totals
from app.services.schedules import local_time_to_utc

DIGEST_TIME = time(9, 0)           # contract: weekly digest Monday 09:00 patient local
RETRY_MINUTES = (1, 5, 15)         # contract: retries after 1/5/15 minutes, then visibly failed
COUNT_FIELDS = ('eligible', 'taken', 'on_time', 'skipped', 'missed', 'unconfirmed')


def week_bounds(week_start: date, zone: ZoneInfo):
    return local_period(zone, week_start, week_start + timedelta(days=7))


def latest_due_week(now: datetime, zone: ZoneInfo) -> date:
    """Monday of the most recent week whose digest is due (completed week, after Monday 09:00 local)."""
    local = now.astimezone(zone)
    monday = local.date() - timedelta(days=local.weekday())
    if now < local_time_to_utc(monday, DIGEST_TIME, zone):
        monday -= timedelta(days=7)
    return monday - timedelta(days=7)


def recipients(session, patient: Patient) -> list[str]:
    """Owner and accepted members who may read adherence data; the circle is rechecked again at send time."""
    users = set(session.scalars(select(Membership.user_id).where(
        Membership.patient_id == patient.id, Membership.revoked_at.is_(None), Membership.accepted_at.is_not(None))))
    if patient.user_id:
        users.add(patient.user_id)
    allowed = []
    for user_id in sorted(users):
        try:
            permissions.require(session, user_id, patient.id, Scope.ADHERENCE_READ)
        except HTTPException:
            continue
        allowed.append(user_id)
    return allowed


def generate(session, patient: Patient, week_start: date, now: datetime, requested_by: str | None = None):
    """Create the digest for one week. Caller holds the patient lock. Returns (run, created)."""
    if week_start.weekday() != 0:
        raise HTTPException(422, 'A digest week starts on a Monday')
    zone = ZoneInfo(patient.timezone)
    start, end = week_bounds(week_start, zone)
    if end > now:
        raise HTTPException(409, 'That week has not finished yet')
    existing = session.scalar(select(DigestRun).where(DigestRun.patient_id == patient.id, DigestRun.week_start == week_start))
    if existing:
        return existing, False
    current = totals(session, patient.id, start, end, now)
    prior_start, prior_end = week_bounds(week_start - timedelta(days=7), zone)
    prior = totals(session, patient.id, prior_start, prior_end, now)
    run = DigestRun(patient_id=patient.id, week_start=week_start, timezone=patient.timezone, period_start=start,
                    period_end=end, as_of=now, generated_at=now, requested_by=requested_by,
                    status='generated' if current['eligible'] else 'no_doses',
                    previous_eligible=prior['eligible'], previous_taken=prior['taken'],
                    **{name: current[name] for name in COUNT_FIELDS})
    session.add(run)
    session.flush()
    if run.status == 'generated':  # a week with nothing due has nothing to report, so nobody is emailed
        for user_id in recipients(session, patient):
            session.add(DigestDelivery(digest_run_id=run.id, patient_id=patient.id, recipient_user_id=user_id, due_at=now))
    session.add(AuditEvent(patient_id=patient.id, actor_user_id=requested_by, action='digest.generated',
                           resource_type=run.__tablename__, resource_id=run.id, occurred_at=now))
    session.flush()
    return run, True


def patients_due_for_generation(session, now: datetime) -> list[str]:
    """Patients with a schedule whose latest completed week has no digest yet (catches up after downtime)."""
    due = []
    has_doses = exists().where(DoseEvent.patient_id == Patient.id)
    for patient_id, zone_name in session.execute(select(Patient.id, Patient.timezone).where(has_doses)).all():
        week = latest_due_week(now, ZoneInfo(zone_name))
        if not session.scalar(select(DigestRun.id).where(DigestRun.patient_id == patient_id, DigestRun.week_start == week)):
            due.append(patient_id)
    return sorted(due)


def patients_with_due_deliveries(session, now: datetime) -> list[str]:
    return sorted(set(session.scalars(select(DigestDelivery.patient_id).where(
        DigestDelivery.status == 'pending', DigestDelivery.due_at <= now))))


def message(patient: Patient, run: DigestRun):
    """Email text. Totals only: no medicine names or readings leave the app by email."""
    zone = ZoneInfo(run.timezone)
    last_day = run.week_start + timedelta(days=6)
    unmatched = run.missed + run.unconfirmed
    lines = [f'Weekly medicine adherence for {patient.display_name}',
             f'Week: {run.week_start:%a %d %b %Y} to {last_day:%a %d %b %Y} ({zone.key})', '',
             f'Doses due: {run.eligible}',
             f'Taken: {run.taken} ({percent(run.taken, run.eligible)}%)',
             f'Taken on time: {run.on_time} ({percent(run.on_time, run.eligible)}%)',
             f'Skipped: {run.skipped}',
             f'Missed or not confirmed: {unmatched}']
    before = percent(run.previous_taken, run.previous_eligible)
    if before is not None:
        change = float(percent(run.taken, run.eligible)) - float(before)
        lines.append(f'Compared with the previous week ({before}%): {change:+.1f} percentage points')
    lines += ['', 'These numbers count only doses whose confirmation window had ended when this digest was made. '
              'Sign in to CareCircle for the day-by-day detail. This is a reminder tool, not medical advice.']
    return 'CareCircle weekly adherence digest', '\n'.join(lines)


def quiet_until(session, delivery: DigestDelivery, now: datetime):
    """CC-18 personal quiet hours: a non-critical email waits until the recipient's quiet window ends."""
    pref = session.scalar(select(AlertPreference).where(AlertPreference.patient_id == delivery.patient_id,
                                                        AlertPreference.user_id == delivery.recipient_user_id))
    if not pref or pref.quiet_start is None:
        return None
    zone = ZoneInfo(pref.timezone)
    local = now.astimezone(zone)
    clock = local.strftime('%H:%M')
    start, end = pref.quiet_start, pref.quiet_end
    if not (start <= clock < end if start < end else clock >= start or clock < end):
        return None
    day = local.date() + timedelta(days=int(start > end and clock >= start))
    until = local_time_to_utc(day, time.fromisoformat(end), zone)
    if until <= now:  # second pass through a DST overlap
        until = datetime.combine(day, time.fromisoformat(end)).replace(tzinfo=zone, fold=1).astimezone(timezone.utc)
    return until


def dispatch_patient(session, patient_id: str, now: datetime, sender) -> int:
    """Send due digest emails for one patient. Caller holds the patient lock and commits."""
    sent = 0
    patient = session.get(Patient, patient_id)
    for delivery in session.scalars(select(DigestDelivery).where(
            DigestDelivery.patient_id == patient_id, DigestDelivery.status == 'pending',
            DigestDelivery.due_at <= now).order_by(DigestDelivery.due_at, DigestDelivery.id)).all():
        try:  # access is rechecked immediately before sending: revoked or disabled people get nothing
            permissions.require(session, delivery.recipient_user_id, patient_id, Scope.ADHERENCE_READ)
        except HTTPException:
            delivery.status = 'cancelled'
            continue
        wait = quiet_until(session, delivery, now)
        if wait is not None:
            delivery.due_at = wait
            continue
        run = session.get(DigestRun, delivery.digest_run_id)
        user = session.get(User, delivery.recipient_user_id)
        try:
            sender.send(user.email_normalized, *message(patient, run))
        except Exception as exc:  # the mail server refused or was unreachable
            delivery.attempts += 1
            delivery.last_error = type(exc).__name__[:200]
            if delivery.attempts > len(RETRY_MINUTES):
                delivery.status = 'failed'
            else:
                delivery.due_at = now + timedelta(minutes=RETRY_MINUTES[delivery.attempts - 1])
            continue
        delivery.attempts += 1
        delivery.status, delivery.sent_at, delivery.last_error = 'sent', now, None
        sent += 1
    session.flush()
    return sent


def run_view(run: DigestRun, deliveries: list, viewer_id: str, names: dict, can_manage: bool) -> dict:
    mine = next((d for d in deliveries if d.recipient_user_id == viewer_id), None)
    view = dict(id=run.id, week_start=run.week_start.isoformat(), week_end=(run.week_start + timedelta(days=6)).isoformat(),
                timezone=run.timezone, status=run.status, generated_at=run.generated_at, as_of=run.as_of,
                requested_by_me=run.requested_by == viewer_id,
                adherence_percent=percent(run.taken, run.eligible), on_time_percent=percent(run.on_time, run.eligible),
                previous_adherence_percent=percent(run.previous_taken, run.previous_eligible),
                delivery_counts={s: sum(d.status == s for d in deliveries) for s in ('pending', 'sent', 'failed', 'cancelled')},
                my_delivery=dict(status=mine.status, attempts=mine.attempts, sent_at=mine.sent_at) if mine else None,
                **{name: getattr(run, name) for name in COUNT_FIELDS})
    if can_manage:  # who was emailed is circle information, so it is limited to circle managers
        view['deliveries'] = [dict(name=names.get(d.recipient_user_id, 'Former member'), status=d.status, attempts=d.attempts,
                                   sent_at=d.sent_at, next_attempt_at=d.due_at if d.status == 'pending' else None,
                                   last_error=d.last_error) for d in deliveries]
    return view
