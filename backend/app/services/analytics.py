"""CC-10 adherence analytics: the one canonical denominator used by the dashboard AND the weekly digest.

Contract (docs/contracts.md section 4): the period is [start, end) on scheduled_at. A dose is *eligible* when it is
a fixed-time dose, is not cancelled, was scheduled inside the period and its grace window has ended (grace_until <=
as_of). Skipped, missed and still-unconfirmed doses stay in the denominator. Adherence = eligible doses currently
taken / eligible doses; with nothing eligible the result is None ("No doses due"), never 0%. On-time adherence uses
the same denominator but only counts doses whose taken action happened at or before grace_until.
Services flush but never commit; the caller owns the transaction.
"""
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import and_, select

from app.models.adherence import AdherenceRecord
from app.models.doses import DoseEvent
from app.models.medicines import Medicine, PrescriptionItem
from app.services.schedules import local_time_to_utc

COUNTS = ('eligible', 'taken', 'on_time', 'skipped', 'missed', 'unconfirmed')


def percent(part: int, whole: int) -> str | None:
    """One decimal place, half-up. None (not 0) when nothing was eligible."""
    if whole == 0:
        return None
    return str((Decimal(part) * 100 / Decimal(whole)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))


def local_period(zone: ZoneInfo, first_day: date, end_day: date) -> tuple[datetime, datetime]:
    """UTC instants for the patient-local days [first_day, end_day)."""
    return local_time_to_utc(first_day, time(0, 0), zone), local_time_to_utc(end_day, time(0, 0), zone)


def new_tally() -> dict:
    return {name: 0 for name in COUNTS}


def add_to(tally: dict, status: str, on_time: bool) -> None:
    tally['eligible'] += 1
    if status == 'taken':
        tally['taken'] += 1
        tally['on_time'] += int(on_time)
    elif status == 'skipped':
        tally['skipped'] += 1
    elif status == 'missed':
        tally['missed'] += 1
    else:  # pending after its grace window: the missed-dose handling has not run yet
        tally['unconfirmed'] += 1


def finish(tally: dict) -> dict:
    return dict(tally, adherence_percent=percent(tally['taken'], tally['eligible']),
                on_time_percent=percent(tally['on_time'], tally['eligible']))


def eligible_rows(session, patient_id: str, start: datetime, end: datetime, as_of: datetime):
    """Every eligible dose with the time its 'taken' action happened (None if not taken)."""
    return session.execute(
        select(DoseEvent.scheduled_at, DoseEvent.grace_until, DoseEvent.status,
               PrescriptionItem.medicine_id, AdherenceRecord.occurred_at)
        .join(PrescriptionItem, PrescriptionItem.id == DoseEvent.prescription_item_id)
        .outerjoin(AdherenceRecord, and_(AdherenceRecord.dose_event_id == DoseEvent.id,
                                         AdherenceRecord.action == 'taken'))
        .where(DoseEvent.patient_id == str(patient_id), DoseEvent.status != 'cancelled',
               PrescriptionItem.schedule_kind == 'fixed_times',
               DoseEvent.scheduled_at >= start, DoseEvent.scheduled_at < end, DoseEvent.grace_until <= as_of)
        .order_by(DoseEvent.scheduled_at, DoseEvent.id)).all()


def totals(session, patient_id: str, start: datetime, end: datetime, as_of: datetime) -> dict:
    """Period totals only. The digest and the dashboard both end up here, so they cannot disagree."""
    tally = new_tally()
    for _, grace_until, status, _, taken_at in eligible_rows(session, patient_id, start, end, as_of):
        add_to(tally, status, taken_at is not None and taken_at <= grace_until)
    return finish(tally)


def summary(session, patient, start: datetime, end: datetime, as_of: datetime, with_medicines: bool) -> dict:
    """Dashboard view: totals plus a per-day series and an optional per-medicine breakdown."""
    zone = ZoneInfo(patient.timezone)
    overall, per_day, per_medicine = new_tally(), {}, {}
    day = start.astimezone(zone).date()
    while local_period(zone, day, day + timedelta(days=1))[0] < end:
        per_day[day] = new_tally()
        day += timedelta(days=1)
    for scheduled_at, grace_until, status, medicine_id, taken_at in eligible_rows(session, patient.id, start, end, as_of):
        on_time = taken_at is not None and taken_at <= grace_until
        add_to(overall, status, on_time)
        add_to(per_day[scheduled_at.astimezone(zone).date()], status, on_time)
        add_to(per_medicine.setdefault(medicine_id, new_tally()), status, on_time)
    result = dict(period_start=start, period_end=end, timezone=patient.timezone, as_of=as_of, **finish(overall),
                  by_day=[dict(date=d.isoformat(), **finish(t)) for d, t in per_day.items()], by_medicine=None)
    if with_medicines:
        names = {m.id: m for m in session.scalars(select(Medicine).where(Medicine.id.in_(list(per_medicine))))} if per_medicine else {}
        rows = [dict(medicine_id=mid, name=names[mid].brand_name, generic_name=names[mid].generic_name, **finish(t))
                for mid, t in per_medicine.items()]
        result['by_medicine'] = sorted(rows, key=lambda r: (r['name'].lower(), r['medicine_id']))
    return result
