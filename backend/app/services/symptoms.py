"""CC-13 business rules: symptom diary entries and temporal medicine associations (Tanjila).

An association only says that a symptom started within N days after a medicine was started or
its dose instructions were revised. It is a prompt to discuss with a clinician, never a diagnosis.
Callers own the transaction: this module flushes but never commits.
"""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select

from app.models.identity import User
from app.models.medicines import Medicine, PrescriptionItem, PrescriptionVersion
from app.models.symptoms import Symptom, SymptomSettings
from app.schemas.symptoms import DEFAULT_WINDOW_DAYS
from app.services.circle import audit

FUTURE_TOLERANCE = timedelta(minutes=5)
DOSE_FIELDS = ('quantity_per_dose', 'unit', 'schedule_kind', 'times_local', 'meal_relation')
DISCLAIMER = ('A possible association only means the symptom began soon after a medicine change. '
              'It is not a diagnosis; discuss it with a clinician before changing any medicine.')


# ---------------------------------------------------------------- settings

def window_days(session, patient_id):
    row = session.scalar(select(SymptomSettings).where(SymptomSettings.patient_id == str(patient_id)))
    return row.association_window_days if row else DEFAULT_WINDOW_DAYS


def save_settings(session, actor, patient, data):
    row = session.scalar(select(SymptomSettings).where(SymptomSettings.patient_id == patient.id))
    if row is None:
        row = SymptomSettings(patient_id=patient.id, updated_by=actor.id,
                              association_window_days=data.association_window_days)
        session.add(row)
    else:
        row.association_window_days = data.association_window_days
        row.updated_by = actor.id
    session.flush()
    audit(session, actor, patient, 'symptom_settings.saved', row)
    session.flush()
    return dict(association_window_days=row.association_window_days)


# ---------------------------------------------------------------- medicine changes

def _start_instant(item):
    """Local midnight of the item's start date, as an aware UTC datetime."""
    local = datetime.combine(item.start_date, time.min, tzinfo=ZoneInfo(item.timezone))
    return local.astimezone(timezone.utc)


def _dose_signature(item):
    return tuple(str(getattr(item, field)) for field in DOSE_FIELDS)


def medicine_changes(session, patient_id):
    """Every confirmed medicine start or dose revision for a patient, oldest first.

    A version's item is a 'started' change when its medicine was absent from the previous
    version, and a 'revised' change when the dose fields differ. Unchanged items are ignored.
    """
    versions = {v.id: v for v in session.scalars(select(PrescriptionVersion).where(
        PrescriptionVersion.patient_id == str(patient_id), PrescriptionVersion.status == 'confirmed'))}
    if not versions:
        return []
    items_by_version = {}
    previous_ids = {v.previous_version_id for v in versions.values() if v.previous_version_id}
    for item in session.scalars(select(PrescriptionItem).where(
            PrescriptionItem.prescription_version_id.in_(set(versions) | previous_ids))):
        items_by_version.setdefault(item.prescription_version_id, []).append(item)
    medicine_ids = {i.medicine_id for items in items_by_version.values() for i in items}
    medicines = {m.id: m for m in session.scalars(select(Medicine).where(Medicine.id.in_(medicine_ids)))}
    changes = []
    for version in versions.values():
        before = {i.medicine_id: i for i in items_by_version.get(version.previous_version_id, [])}
        for item in items_by_version.get(version.id, []):
            old = before.get(item.medicine_id)
            if old is None:
                kind = 'started'
            elif _dose_signature(old) != _dose_signature(item):
                kind = 'revised'
            else:
                continue
            medicine = medicines[item.medicine_id]
            changes.append(dict(
                item_id=item.id, version_id=version.id, version_number=version.version_number,
                medicine_id=medicine.id,
                medicine_label=f'{medicine.brand_name} ({medicine.generic_name}) {medicine.strength} {medicine.form}',
                kind=kind, changed_at=max(version.effective_from, _start_instant(item))))
    changes.sort(key=lambda c: (c['changed_at'], c['item_id']))
    return changes


def associations(occurred_at, changes, days):
    """Pure rule: changes on or before the symptom and no more than `days` earlier, nearest first."""
    window = timedelta(days=days)
    result = []
    for change in changes:
        gap = occurred_at - change['changed_at']
        if timedelta(0) <= gap <= window:
            result.append(change | dict(days_after=round(gap.total_seconds() / 86400, 1)))
    result.sort(key=lambda c: (-c['changed_at'].timestamp(), c['item_id']))
    return result


# ---------------------------------------------------------------- views

def names_for(session, symptoms):
    ids = {s.recorded_by for s in symptoms} | {s.association_flagged_by for s in symptoms if s.association_flagged_by}
    if not ids:
        return {}
    return {u.id: u.display_name for u in session.scalars(select(User).where(User.id.in_(ids)))}


def _public_change(change):
    return {key: change[key] for key in ('item_id', 'version_number', 'medicine_label', 'kind', 'changed_at', 'days_after')
            if key in change}


def view(symptom, names, changes, days, show_medicines):
    """Serialise one entry. Medicine details appear only for viewers who may read medicines."""
    flagged = None
    candidates = []
    if show_medicines:
        candidates = [_public_change(c) for c in associations(symptom.occurred_at, changes, days)]
        if symptom.related_item_id:
            match = next((c for c in changes if c['item_id'] == symptom.related_item_id), None)
            flagged = _public_change(match) if match else dict(item_id=symptom.related_item_id)
    return dict(
        id=symptom.id, occurred_at=symptom.occurred_at, description=symptom.description,
        severity=symptom.severity, notes=symptom.notes,
        recorded_by=symptom.recorded_by, recorded_by_name=names.get(symptom.recorded_by, 'Unknown'),
        recorded_at=symptom.created_at,
        possible_side_effect=symptom.possible_side_effect,
        flagged_association=flagged,
        association_flagged_by_name=names.get(symptom.association_flagged_by) if symptom.association_flagged_by else None,
        association_flagged_at=symptom.association_flagged_at,
        possible_associations=candidates,
    )


# ---------------------------------------------------------------- queries and commands

def get_or_404(session, patient_id, symptom_id):
    symptom = session.scalar(select(Symptom).where(
        Symptom.id == str(symptom_id), Symptom.patient_id == str(patient_id)))
    if not symptom:
        raise HTTPException(404, 'Symptom entry not found')
    return symptom


def history(session, patient_id, severity, start, end, offset, limit):
    if start and end and start > end:
        raise HTTPException(422, 'The start of the period must be before its end')
    query = select(Symptom).where(Symptom.patient_id == str(patient_id))
    if severity:
        query = query.where(Symptom.severity == severity)
    if start:
        query = query.where(Symptom.occurred_at >= start)
    if end:
        query = query.where(Symptom.occurred_at <= end)
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    rows = session.scalars(query.order_by(Symptom.occurred_at.desc(), Symptom.created_at.desc(), Symptom.id).offset(offset).limit(limit)).all()
    return rows, total


def record(session, actor, patient, data, now):
    if data.occurred_at > now + FUTURE_TOLERANCE:
        raise HTTPException(422, 'A symptom cannot be recorded in the future')
    symptom = Symptom(patient_id=patient.id, recorded_by=actor.id, occurred_at=data.occurred_at,
                      description=data.description, severity=data.severity, notes=data.notes,
                      possible_side_effect=False)
    session.add(symptom)
    session.flush()
    audit(session, actor, patient, 'symptom.recorded', symptom)
    session.flush()
    return symptom


def set_association(session, actor, patient, symptom, data, now):
    """Flag one current candidate as a possible association, or clear the flag."""
    if data.related_item_id is None:
        if symptom.related_item_id is None:
            return symptom
        symptom.related_item_id = None
        symptom.possible_side_effect = False
        symptom.association_flagged_by = actor.id
        symptom.association_flagged_at = now
        session.flush()
        audit(session, actor, patient, 'symptom.association_cleared', symptom)
        session.flush()
        return symptom
    item_id = str(data.related_item_id)
    if symptom.related_item_id == item_id:
        return symptom   # Retrying the same flag changes nothing.
    candidates = associations(symptom.occurred_at, medicine_changes(session, patient.id),
                              window_days(session, patient.id))
    if item_id not in {c['item_id'] for c in candidates}:
        raise HTTPException(422, 'Choose one of the listed possible associations')
    symptom.related_item_id = item_id
    symptom.possible_side_effect = True
    symptom.association_flagged_by = actor.id
    symptom.association_flagged_at = now
    session.flush()
    audit(session, actor, patient, 'symptom.association_flagged', symptom)
    session.flush()
    return symptom
