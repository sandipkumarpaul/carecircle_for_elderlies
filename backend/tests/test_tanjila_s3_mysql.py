"""CC-13 symptom diary: validation, history, temporal associations and access boundaries."""
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Membership
from app.models.identity import AuditEvent, utcnow
from app.models.medicines import PrescriptionItem, PrescriptionVersion
from app.models.symptoms import Symptom
from app.schemas.symptoms import AssociationInput, SymptomCreate, SymptomSettingsInput
from app.services.symptoms import associations
from tests.test_sandip_mysql import accept, invite
from tests.test_tanjila_mysql import catalogue, check, confirm, item  # noqa: F401 (fixture)

pytestmark = pytest.mark.mysql


def iso(moment):
    return moment.isoformat().replace('+00:00', 'Z')


# ---------------------------------------------------------------- validation and rule (no DB)

def valid(**changes):
    return dict(occurred_at=iso(utcnow()), description='Dizziness after breakfast', severity='mild') | changes


def test_valid_symptom_input_trims_text():
    data = SymptomCreate(**valid(description='  Headache  ', notes='   '))
    assert data.description == 'Headache' and data.notes is None


@pytest.mark.parametrize('changes', [
    {'severity': 'critical'}, {'severity': None}, {'description': ''}, {'description': '   '},
    {'description': 'x' * 501}, {'notes': 'x' * 1001}, {'occurred_at': '2026-12-01T10:00:00'},
    {'unexpected': True},
])
def test_invalid_symptom_input_rejected(changes):
    with pytest.raises(ValidationError):
        SymptomCreate(**valid(**changes))


@pytest.mark.parametrize('days', [0, 91, -1])
def test_window_bounds(days):
    with pytest.raises(ValidationError):
        SymptomSettingsInput(association_window_days=days)


def test_association_input_allows_clear():
    assert AssociationInput(related_item_id=None).related_item_id is None


def change(item_id, when):
    return dict(item_id=item_id, changed_at=when, kind='started', medicine_label='Demo', version_number=1)


def test_association_rule_is_inclusive_bounded_and_nearest_first():
    symptom = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
    changes = [change('a', symptom - timedelta(days=14)), change('b', symptom - timedelta(days=14, seconds=1)),
               change('c', symptom - timedelta(hours=6)), change('d', symptom + timedelta(minutes=1)),
               change('e', symptom)]
    result = associations(symptom, changes, 14)
    assert [c['item_id'] for c in result] == ['e', 'c', 'a']
    assert [c['days_after'] for c in result] == [0.0, 0.2, 14.0]
    assert [c['item_id'] for c in associations(symptom, changes, 1)] == ['e', 'c']


# ---------------------------------------------------------------- helpers

def base(patient):
    return f'/api/v1/patients/{patient["id"]}'


def record(client, patient, **changes):
    return client.post(f'{base(patient)}/symptoms', json=valid(**changes))


def backdate(db_engine, version_id, days):
    """Move a confirmed version and its items into the past, as if confirmed `days` ago."""
    when = utcnow() - timedelta(days=days)
    with Session(db_engine) as db, db.begin():
        db.get(PrescriptionVersion, version_id).effective_from = when
        for row in db.scalars(select(PrescriptionItem).where(PrescriptionItem.prescription_version_id == version_id)):
            row.start_date = when.date() - timedelta(days=1)
    return when


def started_alpha(catalogue, db_engine, days=3):
    c, _, p, meds = catalogue
    version = confirm(c, p, check(c, p, [item(meds['Demo Alpha'])])).json()['version_id']
    backdate(db_engine, version, days)
    with Session(db_engine) as db:
        item_id = db.scalar(select(PrescriptionItem.id).where(PrescriptionItem.prescription_version_id == version))
    return version, item_id


# ---------------------------------------------------------------- diary and history

def test_record_history_filters_and_audit(owner, db_engine):
    c, user, p = owner
    now = utcnow()
    first = record(c, p, occurred_at=iso(now - timedelta(days=2)), severity='severe', notes='Lasted an hour')
    assert first.status_code == 201, first.text
    body = first.json()
    assert body['severity'] == 'severe' and body['recorded_by_name'] == 'Patient'
    assert body['recorded_at'] and body['possible_side_effect'] is False and body['flagged_association'] is None
    record(c, p, occurred_at=iso(now - timedelta(hours=1)), severity='mild')
    record(c, p, occurred_at=iso(now - timedelta(days=10)), severity='moderate')
    listing = c.get(f'{base(p)}/symptoms').json()
    assert listing['total'] == 3 and listing['association_window_days'] == 14
    assert [s['severity'] for s in listing['items']] == ['mild', 'severe', 'moderate']  # newest first
    assert 'not a diagnosis' in listing['disclaimer']
    assert c.get(f'{base(p)}/symptoms?severity=severe').json()['total'] == 1
    period = c.get(f'{base(p)}/symptoms', params={'from': iso(now - timedelta(days=3)), 'to': iso(now)}).json()
    assert period['total'] == 2
    assert c.get(f'{base(p)}/symptoms?limit=1&offset=1').json()['items'][0]['severity'] == 'severe'
    assert c.get(f'{base(p)}/symptoms', params={'from': iso(now), 'to': iso(now - timedelta(days=1))}).status_code == 422
    assert c.get(f'{base(p)}/symptoms?severity=fatal').status_code == 422
    assert c.get(f'{base(p)}/symptoms/{body["id"]}').json()['notes'] == 'Lasted an hour'
    with Session(db_engine) as db:
        actions = list(db.scalars(select(AuditEvent.action).where(AuditEvent.patient_id == p['id'])))
        assert actions.count('symptom.recorded') == 3


def test_future_and_invalid_entries_are_not_saved(owner, db_engine):
    c, _, p = owner
    assert record(c, p, occurred_at=iso(utcnow() + timedelta(hours=1))).status_code == 422
    assert record(c, p, severity='unknown').status_code == 422
    assert record(c, p, description='').status_code == 422
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(Symptom)) == 0


# ---------------------------------------------------------------- associations

def test_new_medicine_association_window_flag_and_clear(catalogue, db_engine):
    c, _, p, meds = catalogue
    _, item_id = started_alpha(catalogue, db_engine, days=3)
    after = record(c, p, occurred_at=iso(utcnow() - timedelta(hours=1))).json()
    before = record(c, p, occurred_at=iso(utcnow() - timedelta(days=6))).json()
    [candidate] = after['possible_associations']
    assert candidate['item_id'] == item_id and candidate['kind'] == 'started'
    assert 'Demo Alpha' in candidate['medicine_label'] and 2.5 < candidate['days_after'] < 3.5
    assert before['possible_associations'] == []

    # A narrower configured window removes the association; restoring it brings it back.
    assert c.put(f'{base(p)}/symptom-settings', json={'association_window_days': 2}).json() == {'association_window_days': 2}
    assert c.get(f'{base(p)}/symptoms/{after["id"]}').json()['possible_associations'] == []
    assert c.put(f'{base(p)}/symptom-settings', json={'association_window_days': 91}).status_code == 422
    c.put(f'{base(p)}/symptom-settings', json={'association_window_days': 7})
    assert c.get(f'{base(p)}/symptom-settings').json()['association_window_days'] == 7

    url = f'{base(p)}/symptoms/{after["id"]}/association'
    assert c.put(f'{base(p)}/symptoms/{before["id"]}/association', json={'related_item_id': item_id}).status_code == 422
    flagged = c.put(url, json={'related_item_id': item_id})
    assert flagged.status_code == 200, flagged.text
    assert flagged.json()['possible_side_effect'] is True
    assert flagged.json()['flagged_association']['item_id'] == item_id
    assert c.put(url, json={'related_item_id': item_id}).json() == flagged.json()   # idempotent retry
    cleared = c.put(url, json={'related_item_id': None}).json()
    assert cleared['possible_side_effect'] is False and cleared['flagged_association'] is None
    with Session(db_engine) as db:
        row = db.get(Symptom, after['id'])
        assert row.related_item_id is None and row.description == 'Dizziness after breakfast'
        actions = list(db.scalars(select(AuditEvent.action).where(AuditEvent.resource_id == after['id'])))
        assert actions.count('symptom.association_flagged') == 1 and actions.count('symptom.association_cleared') == 1


def test_dose_revision_is_an_association_and_unchanged_items_are_not(catalogue, db_engine):
    c, _, p, meds = catalogue
    old, old_item = started_alpha(catalogue, db_engine, days=30)
    review = c.post(f'{base(p)}/interaction-check', json=dict(
        items=[item(meds['Demo Alpha']) | {'quantity_per_dose': '2', 'start_date': str(utcnow().date())}],
        replaces_version_id=old, change_reason='Clinician increased dose')).json()
    new = confirm(c, p, review).json()['version_id']
    backdate(db_engine, new, 1)
    symptom = record(c, p, occurred_at=iso(utcnow() - timedelta(minutes=30))).json()
    [candidate] = symptom['possible_associations']
    assert candidate['kind'] == 'revised' and candidate['version_number'] == 2
    assert candidate['item_id'] != old_item   # The 30-day-old start is outside the 14-day window.


def test_flag_cannot_reference_another_patients_item(catalogue, accounts, db_engine):
    c, _, p, meds = catalogue
    _, item_id = started_alpha(catalogue, db_engine)
    other, _ = accounts('OtherPatient')
    q = other.post('/api/v1/patients', json=dict(display_name='Other', timezone='Asia/Dhaka', kind='self', consent=True,
                   consent_basis='I consent to this synthetic test profile.')).json()
    theirs = record(other, q).json()
    assert other.put(f'{base(q)}/symptoms/{theirs["id"]}/association', json={'related_item_id': item_id}).status_code == 422
    mine = record(c, p).json()
    assert other.get(f'{base(q)}/symptoms/{mine["id"]}').status_code == 404
    assert c.get(f'{base(p)}/symptoms/{theirs["id"]}').status_code == 404


# ---------------------------------------------------------------- authorization

def test_scopes_outsider_and_revocation(catalogue, accounts, db_engine):
    c, _, p, meds = catalogue
    started_alpha(catalogue, db_engine)
    entry = record(c, p, occurred_at=iso(utcnow() - timedelta(hours=1))).json()
    owner = (c, None, p)

    reader, reader_user = accounts('SymptomReader')
    accept(reader, invite(owner, reader_user['email'], ['symptoms:read'])[0])
    listing = reader.get(f'{base(p)}/symptoms').json()
    assert listing['total'] == 1 and listing['medicine_details_visible'] is False
    assert listing['items'][0]['possible_associations'] == []
    assert record(reader, p).status_code == 403
    assert reader.put(f'{base(p)}/symptom-settings', json={'association_window_days': 3}).status_code == 403
    assert reader.put(f'{base(p)}/symptoms/{entry["id"]}/association', json={'related_item_id': None}).status_code == 403

    writer, writer_user = accounts('SymptomWriter')
    accept(writer, invite(owner, writer_user['email'], ['symptoms:write'])[0])
    assert record(writer, p).status_code == 201
    candidate = c.get(f'{base(p)}/symptoms/{entry["id"]}').json()['possible_associations'][0]['item_id']
    assert writer.put(f'{base(p)}/symptoms/{entry["id"]}/association', json={'related_item_id': candidate}).status_code == 403

    full, full_user = accounts('SymptomCaregiver')
    accept(full, invite(owner, full_user['email'], ['symptoms:write', 'medicines:read'])[0])
    assert full.get(f'{base(p)}/symptoms').json()['medicine_details_visible'] is True
    assert full.put(f'{base(p)}/symptoms/{entry["id"]}/association', json={'related_item_id': candidate}).status_code == 200

    nobody, nobody_user = accounts('NoSymptomScope')
    accept(nobody, invite(owner, nobody_user['email'], ['vitals:read'])[0])
    assert nobody.get(f'{base(p)}/symptoms').status_code == 403

    outsider, _ = accounts('Outsider')
    assert outsider.get(f'{base(p)}/symptoms').status_code == 404
    assert outsider.get(f'{base(p)}/symptoms/{entry["id"]}').status_code == 404
    assert record(outsider, p).status_code == 404

    with Session(db_engine) as db, db.begin():
        db.scalar(select(Membership).where(Membership.user_id == full_user['id'])).revoked_at = utcnow()
    assert full.get(f'{base(p)}/symptoms').status_code == 404
    assert record(full, p).status_code == 404
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(Symptom)) == 2


def test_unauthenticated_and_missing_csrf_denied(owner):
    c, _, p = owner
    token = c.headers.pop('X-CSRF-Token')
    assert record(c, p).status_code == 403
    c.headers['X-CSRF-Token'] = token
    c.cookies.clear()
    assert c.get(f'{base(p)}/symptoms').status_code == 401
