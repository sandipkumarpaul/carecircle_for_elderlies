"""CC-20 business rules: access/change audit, private expiring export and verified erasure (Sandip).

Callers own the transaction: this module flushes but never commits.
"""
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import delete, func, not_, or_, select, update

from app.models import (
    AdherenceRecord, Alert, Appointment, AuditEvent, Base, DigestRun, DoseEvent, EmergencyContact, EmergencyProfile,
    ErasureReceipt, FamilyTask, Invite, Medicine, Membership, Patient, Prescription, PrescriptionItem,
    PrescriptionVersion, PrivacyExport, RiskPrediction, SosEvent, SummarySnapshot, Symptom, SymptomSettings, User, Vital, VitalThreshold,
)
from app.models.medicines import OcrDraft
from app.schemas.contracts import Scope
from app.services.access import permissions
from app.services.alerts import SOURCE_SCOPE
from app.services.circle import audit
from app.services.emergency import card_for_viewer

# ---------------------------------------------------------------- audit

VIEW_WINDOW = timedelta(minutes=10)  # repeated views (page refreshes) inside this window are one entry
NOT_SENSITIVE = {'alert-preferences'}  # the viewer's own settings, not patient data


def record_access(session, actor_id, patient_id, method, path, started):
    """Record a view, or a submission that the feature's own service did not already audit.

    Only the area name and IDs are stored: never the request body, the query string or a value.
    """
    area, _, rest = path.partition(f'/patients/{patient_id}/')[2].partition('/')
    if not area or area in NOT_SENSITIVE or not session.get(Patient, str(patient_id)):
        return
    mine = select(AuditEvent.id).where(AuditEvent.patient_id == str(patient_id), AuditEvent.actor_user_id == actor_id)
    if method == 'GET':
        action = f'{area}.viewed'
        seen = mine.where(AuditEvent.action == action, AuditEvent.occurred_at > started - VIEW_WINDOW)
    else:
        action, seen = f'{area}.submitted', mine.where(AuditEvent.occurred_at >= started)
    if session.scalar(seen.limit(1)):
        return
    resource_id = str(patient_id)
    try:
        resource_id = str(UUID(rest.split('/')[0]))
    except ValueError:
        pass  # a collection route: the patient is the resource
    session.add(AuditEvent(patient_id=str(patient_id), actor_user_id=actor_id, action=action,
                           resource_type=area if resource_id != str(patient_id) else 'patients', resource_id=resource_id))


IS_VIEW = or_(AuditEvent.action.like('%viewed'), AuditEvent.action.like('%downloaded'), AuditEvent.action == 'alert_read')


def audit_log(session, patient_id, kind, offset, limit):
    base = select(AuditEvent, User.display_name).outerjoin(User, User.id == AuditEvent.actor_user_id).where(
        AuditEvent.patient_id == str(patient_id))
    if kind:
        base = base.where(IS_VIEW if kind == 'view' else not_(IS_VIEW))
    total = session.scalar(select(func.count()).select_from(base.with_only_columns(AuditEvent.id).subquery()))
    rows = session.execute(base.order_by(AuditEvent.occurred_at.desc(), AuditEvent.id).offset(offset).limit(limit))
    return [dict(id=e.id, occurred_at=e.occurred_at, actor_name=name, action=e.action,
                 resource_type=e.resource_type, resource_id=e.resource_id) for e, name in rows], total


# ---------------------------------------------------------------- export

# One line per exported section: name, model, and the scope the requester needs to include it.
SECTIONS = (
    ('prescriptions', Prescription, Scope.MEDICINES_READ),
    ('prescription_versions', PrescriptionVersion, Scope.MEDICINES_READ),
    ('prescription_items', PrescriptionItem, Scope.MEDICINES_READ),
    ('scanned_prescription_text', OcrDraft, Scope.MEDICINES_READ),
    ('scheduled_doses', DoseEvent, Scope.ADHERENCE_READ),
    ('dose_responses', AdherenceRecord, Scope.ADHERENCE_READ),
    ('weekly_digests', DigestRun, Scope.ADHERENCE_READ),
    ('adherence_risk_scores', RiskPrediction, Scope.ADHERENCE_READ),
    ('vitals', Vital, Scope.VITALS_READ),
    ('vital_thresholds', VitalThreshold, Scope.VITALS_READ),
    ('symptoms', Symptom, Scope.SYMPTOMS_READ),
    ('symptom_settings', SymptomSettings, Scope.SYMPTOMS_READ),
    ('appointments', Appointment, Scope.APPOINTMENTS_READ),
    ('doctor_summaries', SummarySnapshot, Scope.SUMMARY_READ),
    ('family_tasks', FamilyTask, Scope.TASKS_READ),
    ('alerts', Alert, Scope.ALERTS_READ),
    ('sos_events', SosEvent, Scope.ALERTS_READ),
    ('emergency_profile', EmergencyProfile, Scope.ALERTS_READ),
    ('emergency_contacts', EmergencyContact, Scope.CIRCLE_MANAGE),
    ('caregivers', Membership, Scope.CIRCLE_MANAGE),
    ('invitations', Invite, Scope.CIRCLE_MANAGE),
    ('access_and_change_log', AuditEvent, Scope.PRIVACY_MANAGE),
)
# Secrets and internal bookkeeping that would mean nothing, or too much, outside the app.
NEVER_EXPORTED = {'patient_id', 'token_hash', 'client_key', 'idempotency_key', 'dedupe_key', 'updated_at', 'content', 'sha256'}


def plain(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value) if isinstance(value, Decimal) else value


def build_export(session, patient, scopes, now):
    """Everything about this patient that the requester may already read, as plain JSON data."""
    people, medicines = {}, {}

    def person(user_id):
        if user_id not in people:
            user = session.get(User, user_id)
            people[user_id] = user.display_name if user else None
        return people[user_id]

    def medicine(medicine_id):
        if medicine_id not in medicines:
            m = session.get(Medicine, medicine_id)
            medicines[medicine_id] = f'{m.brand_name} ({m.generic_name}) {m.strength} {m.form}'
        return medicines[medicine_id]

    def row_view(row):
        shown = {}
        for column in row.__table__.columns:
            value = getattr(row, column.key)
            if column.key in NEVER_EXPORTED:
                continue
            if value is not None and column.references(User.__table__.c.id):
                shown[column.key.removesuffix('_id')] = person(value)
            elif column.references(Medicine.__table__.c.id):
                shown['medicine'] = medicine(value)
            else:
                shown[column.key] = plain(value)
        return shown

    profile = dict(display_name=patient.display_name, timezone=patient.timezone,
                   consent_recorded_at=plain(patient.consent_recorded_at), consent_basis=patient.consent_basis)
    if Scope.MEDICINES_READ.value in scopes:
        profile['reported_allergies'] = list(patient.allergies or [])
    result = dict(format='carecircle-export-v1', generated_at=now.isoformat(), patient=profile, sections={},
                  not_included=[name for name, _, scope in SECTIONS if scope.value not in scopes])
    for name, model, scope in SECTIONS:
        if scope.value not in scopes:
            continue
        query = select(model).where(model.patient_id == patient.id).order_by(model.created_at, model.id)
        if model is Alert:  # an alert is only readable together with the record it is about
            query = query.where(Alert.source_type.in_([s for s, need in SOURCE_SCOPE.items() if need.value in scopes]))
        rows = [row_view(row) for row in session.scalars(query)]
        if model is SosEvent:
            for row in rows:
                row['health_snapshot'] = card_for_viewer(row['health_snapshot'], scopes)
                if Scope.LOCATION_READ.value not in scopes:
                    for field in ('latitude', 'longitude', 'accuracy_m'):
                        row.pop(field)
        result['sections'][name] = rows
    return result


def export_view(row, now):
    status = 'withdrawn' if row.withdrawn_at else 'expired' if row.expires_at <= now else 'ready'
    return dict(id=row.id, status=status, created_at=row.created_at, expires_at=row.expires_at, size_bytes=row.size_bytes)


def create_export(session, actor, patient, data, now):
    scopes = permissions.context(session, actor.id, patient.id)[2]
    # A new file replaces this person's earlier one, so at most one readable copy exists.
    session.execute(update(PrivacyExport).where(PrivacyExport.patient_id == patient.id,
                    PrivacyExport.requested_by == actor.id, PrivacyExport.content.is_not(None))
                    .values(content=None, withdrawn_at=now))
    content = json.dumps(build_export(session, patient, scopes, now), ensure_ascii=False, indent=2)
    row = PrivacyExport(patient_id=patient.id, requested_by=actor.id, scopes=sorted(scopes), content=content,
                        size_bytes=len(content.encode()), expires_at=now + timedelta(hours=data.expires_in_hours))
    session.add(row)
    session.flush()
    audit(session, actor, patient, 'privacy.export_created', row)
    session.flush()
    return row


def own_exports(session, actor, patient_id):
    """Exports are private to the person who made them, even from other privacy managers."""
    return list(session.scalars(select(PrivacyExport).where(PrivacyExport.patient_id == str(patient_id),
        PrivacyExport.requested_by == actor.id).order_by(PrivacyExport.created_at.desc(), PrivacyExport.id).limit(20)))


def open_export(session, actor, patient, export_id, now):
    """Recheck owner, expiry and current access on every download, then return the file body."""
    row = session.scalar(select(PrivacyExport).where(PrivacyExport.id == str(export_id),
        PrivacyExport.patient_id == patient.id, PrivacyExport.requested_by == actor.id))
    if not row:
        raise HTTPException(404, 'Export not found')
    scopes = permissions.context(session, actor.id, patient.id)[2]
    if row.withdrawn_at or row.expires_at <= now or not set(row.scopes) <= scopes or row.content is None:
        raise HTTPException(410, 'This export has expired or was withdrawn. Create a new one.')
    audit(session, actor, patient, 'privacy.export_downloaded', row)
    session.flush()
    return row.content


def delete_expired_exports(session, now):
    """Remove the file body of every expired export; the small history row stays."""
    return session.execute(update(PrivacyExport).where(PrivacyExport.expires_at <= now,
                           PrivacyExport.content.is_not(None)).values(content=None)).rowcount


# ---------------------------------------------------------------- erasure

def owned_rows(patient_id):
    """[(table, condition)] for every table holding this patient's data, children before parents.

    Worked out from the models rather than a hand-written list, so a table added later by any
    feature (for example doctor share links) is erased too: a table belongs to the patient if it
    has a patient_id, or if it points at a table that does.
    """
    owned = {}
    for table in Base.metadata.sorted_tables:  # parents first
        if 'patient_id' in table.c:
            owned[table] = table.c.patient_id == patient_id
            continue
        links = [fk.parent.in_(select(fk.column).where(owned[fk.column.table]))
                 for fk in table.foreign_keys if fk.column.table in owned]
        if links:
            owned[table] = or_(*links)
    return list(reversed(owned.items()))


def can_erase(actor, patient, scopes):
    # A person's own profile can only be erased by that person. A dependent profile has no
    # account of its own, so its privacy manager decides.
    return patient.user_id == actor.id or (patient.user_id is None and Scope.PRIVACY_MANAGE.value in scopes)


def erase(session, actor, patient, data, now):
    """Delete the patient and all associated data, prove nothing is left, and write a receipt.

    Runs in one transaction under the patient lock: either everything is gone or nothing changed.
    """
    if not can_erase(actor, patient, permissions.context(session, actor.id, patient.id)[2]):
        raise HTTPException(403, 'Only the patient can erase their own profile')
    if data.confirm_name.strip() != patient.display_name:
        raise HTTPException(422, 'Type the patient name exactly as shown to confirm')
    patient_id, tables, removed = patient.id, owned_rows(patient.id), {}
    session.expunge(patient)
    for table, condition in tables:
        # Break links between rows of the same table (a revision points at the version before it).
        own_links = {fk.parent.name: None for fk in table.foreign_keys if fk.column.table is table and fk.parent.nullable}
        if own_links:
            session.execute(update(table).where(condition).values(own_links))
        count = session.execute(delete(table).where(condition)).rowcount
        if count:
            removed[table.name] = count
    session.execute(delete(Patient.__table__).where(Patient.__table__.c.id == patient_id))
    left = [table.name for table, condition in tables
            if session.scalar(select(func.count()).select_from(table).where(condition))]
    if left or session.scalar(select(func.count()).select_from(Patient).where(Patient.id == patient_id)):
        raise HTTPException(500, 'Erasure could not be verified, so nothing was deleted')
    receipt = ErasureReceipt(patient_ref=patient_id, requested_by=actor.id, completed_at=now, removed_counts=removed)
    session.add(receipt)
    session.flush()
    return receipt


def receipt_view(row):
    return dict(id=row.id, status='completed', patient_ref=row.patient_ref, completed_at=row.completed_at,
                removed_counts=row.removed_counts, removed_total=sum(row.removed_counts.values()))


def receipts(session, actor):
    return list(session.scalars(select(ErasureReceipt).where(ErasureReceipt.requested_by == actor.id)
                                .order_by(ErasureReceipt.completed_at.desc(), ErasureReceipt.id)))
