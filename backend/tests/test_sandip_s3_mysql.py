"""CC-16 SOS and health card: validation, snapshot, consented location, quiet-hour bypass,
contact escalation, acknowledgement cancellation and access boundaries."""
from datetime import timedelta
from email import message_from_bytes, policy
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.dispatch_sos import run_once
from app.models import Alert, AlertRecipient, Delivery
from app.models.emergency import SosContactEmail, SosEvent
from app.models.identity import AlertPreference, AuditEvent, utcnow
from app.schemas.emergency import EmergencyContactInput, EmergencyProfileInput, SosInput
from app.services.alerts import AlertService
from app.services.email import FileOutbox
from tests.test_sandip_mysql import accept, invite
from tests.test_tanjila_mysql import catalogue, check, confirm, item  # noqa: F401 (fixture)

pytestmark = pytest.mark.mysql


class Capture:
    """Test sender: records messages instead of sending them; can be told to fail."""
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, to, subject, body):
        if self.fail:
            raise ConnectionRefusedError('mail server down')
        self.sent.append((to, subject, body))


def base(patient):
    return f'/api/v1/patients/{patient["id"]}'


def sos(client, patient, key=None, **body):
    return client.post(f'{base(patient)}/sos', json=dict(client_key=str(key or uuid4())) | body)


def add_contact(client, patient, email='contact@example.com', name='Rahim'):
    return client.post(f'{base(patient)}/emergency-contacts',
                       json=dict(name=name, email=email, relationship='Son', consent=True))


def profile(client, patient, **body):
    return client.put(f'{base(patient)}/emergency-profile',
                      json=dict(blood_group='O+', conditions='Type 2 diabetes', share_card_with_contacts=False,
                                escalation_minutes=5) | body)


# ---------------------------------------------------------------- validation (no DB)

@pytest.mark.parametrize('body', [
    dict(share_location=True), dict(share_location=True, latitude=23.8),
    dict(latitude=23.8, longitude=90.4), dict(accuracy_m=10),
    dict(share_location=True, latitude=91, longitude=90), dict(share_location=True, latitude=23, longitude=181),
    dict(unexpected=True),
])
def test_invalid_sos_input(body):
    with pytest.raises(ValidationError):
        SosInput(client_key=uuid4(), **body)


def test_valid_sos_input_with_and_without_location():
    assert SosInput(client_key=uuid4()).share_location is False
    assert SosInput(client_key=uuid4(), share_location=True, latitude=23.78, longitude=90.41, accuracy_m=25).latitude == 23.78


@pytest.mark.parametrize('body', [dict(blood_group='C+'), dict(escalation_minutes=0), dict(escalation_minutes=61),
                                  dict(conditions='x' * 501)])
def test_invalid_profile_input(body):
    with pytest.raises(ValidationError):
        EmergencyProfileInput(**body)


@pytest.mark.parametrize('body', [dict(consent=False), dict(email='not-an-email'), dict(name='  '), dict(relationship='')])
def test_invalid_contact_input(body):
    with pytest.raises(ValidationError):
        EmergencyContactInput(**(dict(name='Rahim', email='r@example.com', relationship='Son', consent=True) | body))


# ---------------------------------------------------------------- SOS and health card

def test_one_action_records_snapshot_critical_alert_and_escalation(catalogue, db_engine):
    c, user, p, meds = catalogue
    assert c.put(f'{base(p)}/allergies', json={'generic_names': ['penicillin']}).status_code == 200
    assert confirm(c, p, check(c, p, [item(meds["Demo Alpha"])])).status_code == 200
    assert c.post(f'{base(p)}/vitals', json=dict(kind='bp', unit='mmHg', value='130', secondary_value='85')).status_code == 201
    assert profile(c, p).status_code == 200
    assert add_contact(c, p).status_code == 201
    result = sos(c, p)
    assert result.status_code == 201, result.text
    body = result.json()
    card = body['health_snapshot']
    assert card['patient_name'] == 'Synthetic Patient' and card['blood_group'] == 'O+'
    assert card['allergies'] == ['penicillin'] and card['conditions'] == 'Type 2 diabetes'
    assert card['medicines'][0]['name'].startswith('Demo Alpha') and card['medicines'][0]['times'] == ['08:00']
    assert card['vitals'][0]['kind'] == 'bp' and card['vitals'][0]['secondary_value'] == '85.00'
    assert body['status'] == 'open' and body['location'] is None and body['location_shared'] is False
    assert 'does not contact an ambulance' in body['notice']
    assert body['contact_emails'][0]['status'] == 'pending' and body['contact_emails'][0]['contact_name'] == 'Rahim'
    with Session(db_engine) as db:
        alert = db.get(Alert, body['alert_id'])
        assert (alert.type, alert.severity, alert.source_type) == ('sos', 'critical', 'sos_event')
        channels = sorted(db.scalars(select(Delivery.channel).where(Delivery.patient_id == p['id'])))
        assert channels == ['email', 'in_app']
        row = db.scalar(select(SosContactEmail))
        event = db.get(SosEvent, body['id'])
        assert row.due_at - event.triggered_at == timedelta(minutes=5)
        assert 'sos.triggered' in db.scalars(select(AuditEvent.action).where(AuditEvent.patient_id == p['id'])).all()
    feed = c.get(f'{base(p)}/alerts').json()
    assert feed['items'][0]['type'] == 'sos' and feed['items'][0]['severity'] == 'critical'


def test_retried_press_is_idempotent(owner, db_engine):
    c, _, p = owner
    key = uuid4()
    first, second = sos(c, p, key), sos(c, p, key)
    assert first.status_code == 201 and second.status_code == 200
    assert first.json()['id'] == second.json()['id']
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(SosEvent)) == 1
        assert db.scalar(select(func.count()).select_from(Alert)) == 1
    assert c.get(f'{base(p)}/sos').json()['total'] == 1


def test_location_needs_consent_and_location_scope(owner, accounts, db_engine):
    c, _, p = owner
    assert sos(c, p, latitude=23.78, longitude=90.41).status_code == 422
    shared = sos(c, p, share_location=True, latitude=23.780573, longitude=90.279239, accuracy_m=30).json()
    assert shared['location'] == dict(latitude=23.780573, longitude=90.279239, accuracy_m=30)
    assert sos(c, p).json()['location'] is None
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(SosEvent).where(SosEvent.latitude.is_(None))) == 1
    viewer, _ = accounts('Viewer')
    token, _ = invite(owner, viewer_email(viewer), ['alerts:read'])
    assert accept(viewer, token).status_code == 200
    items = viewer.get(f'{base(p)}/sos').json()['items']
    assert all(i['location'] is None for i in items) and any(i['location_shared'] for i in items)
    assert all(i['health_snapshot']['medicines'] is None and i['health_snapshot']['allergies'] is None
               and i['health_snapshot']['vitals'] is None for i in items)


def viewer_email(client):
    return client.get('/api/v1/auth/me').json()['email']


# ---------------------------------------------------------------- delivery and escalation

def test_critical_sos_email_bypasses_quiet_hours(owner, accounts, db_engine):
    c, _, p = owner
    helper, helper_user = accounts('Helper')
    token, _ = invite(owner, viewer_email(helper), ['alerts:write'])
    assert accept(helper, token).status_code == 200
    now = utcnow()
    quiet = dict(timezone='UTC', quiet_start=(now - timedelta(hours=1)).strftime('%H:%M'),
                 quiet_end=(now + timedelta(hours=1)).strftime('%H:%M'))
    assert helper.put(f'{base(p)}/alert-preferences', json=quiet).status_code == 200
    sos(c, p)
    with Session(db_engine) as db:
        delivery = db.scalar(select(Delivery).where(Delivery.recipient_user_id == helper_user['id'],
                                                    Delivery.channel == 'email'))
        assert AlertService().delivery_allowed(db, delivery, utcnow()) is True
    capture = Capture()
    assert run_once(db_engine, capture) == 2  # patient and helper, nobody deferred by quiet hours
    assert sorted(to for to, _, _ in capture.sent) == sorted([viewer_email(c), viewer_email(helper)])
    assert all(subject == 'CareCircle emergency SOS alert' for _, subject, _ in capture.sent)
    assert run_once(db_engine, capture) == 0  # already sent, not repeated
    with Session(db_engine) as db:
        assert db.scalar(select(AlertPreference.quiet_start)) is not None


def test_unacknowledged_sos_reaches_contact_after_delay(owner, db_engine):
    c, _, p = owner
    add_contact(c, p, 'first@example.com')
    add_contact(c, p, 'second@example.com', 'Karim')
    profile(c, p, share_card_with_contacts=False, escalation_minutes=2)
    event = sos(c, p, share_location=True, latitude=23.78, longitude=90.41).json()
    contacts = {'first@example.com', 'second@example.com'}
    capture = Capture()
    run_once(db_engine, capture, utcnow())  # before the delay: only the care circle is emailed
    assert capture.sent and not [m for m in capture.sent if m[0] in contacts]
    run_once(db_engine, capture, utcnow() + timedelta(minutes=3))
    contact_mail = [m for m in capture.sent if m[0] in contacts]
    assert len(contact_mail) == 2
    to, subject, body = contact_mail[0]
    assert subject == 'CareCircle emergency SOS'  # no health data in the subject
    assert 'Synthetic Patient pressed the SOS button' in body and 'does not contact an ambulance' in body
    assert 'openstreetmap.org/?mlat=23.78' in body
    assert 'Blood group' not in body  # no card without consent
    statuses = {e['status'] for e in c.get(f'{base(p)}/sos').json()['items'][0]['contact_emails']}
    assert statuses == {'sent'}
    assert run_once(db_engine, capture, utcnow() + timedelta(minutes=10)) == 0
    assert event['status'] == 'open'


def test_card_included_only_with_sharing_consent(catalogue, db_engine):
    c, _, p, meds = catalogue
    confirm(c, p, check(c, p, [item(meds['Demo Alpha'])]))
    add_contact(c, p)
    profile(c, p, share_card_with_contacts=True)
    sos(c, p)
    capture = Capture()
    run_once(db_engine, capture, utcnow() + timedelta(minutes=6))
    body = next(b for to, _, b in capture.sent if to == 'contact@example.com')
    assert 'Blood group: O+' in body and 'Medicine: Demo Alpha' in body and 'openstreetmap' not in body


@pytest.mark.parametrize('action', ['acknowledge', 'resolve'])
def test_acknowledgement_cancels_contact_email(owner, db_engine, action):
    c, _, p = owner
    add_contact(c, p)
    event = sos(c, p).json()
    assert c.post(f'{base(p)}/alerts/{event["alert_id"]}/{action}').status_code == 200
    capture = Capture()
    run_once(db_engine, capture, utcnow() + timedelta(minutes=6))
    assert capture.sent == []
    item_ = c.get(f'{base(p)}/sos').json()['items'][0]
    assert item_['contact_emails'][0]['status'] == 'cancelled' and item_['status'] != 'open'


def test_gate_cancels_if_closed_without_central_cancel(owner, db_engine):
    """Dispatcher rechecks alert state immediately before sending."""
    c, _, p = owner
    add_contact(c, p)
    event = sos(c, p).json()
    with Session(db_engine) as db, db.begin():
        db.get(Alert, event['alert_id']).status = 'resolved'
    capture = Capture()
    run_once(db_engine, capture, utcnow() + timedelta(minutes=6))
    assert not [m for m in capture.sent if m[0] == 'contact@example.com']
    with Session(db_engine) as db:
        assert db.scalar(select(SosContactEmail.status)) == 'cancelled'


def test_removed_contact_is_not_emailed(owner, db_engine):
    c, _, p = owner
    contact = add_contact(c, p).json()
    sos(c, p)
    assert c.delete(f'{base(p)}/emergency-contacts/{contact["id"]}').status_code == 204
    capture = Capture()
    run_once(db_engine, capture, utcnow() + timedelta(minutes=6))
    assert not [m for m in capture.sent if m[0] == 'contact@example.com']
    assert c.get(f'{base(p)}/health-card').json()['contacts'] == []


def test_mail_failure_retries_then_fails_visibly(owner, db_engine):
    c, _, p = owner
    add_contact(c, p)
    sos(c, p)
    when = utcnow() + timedelta(minutes=6)
    for minutes in (0, 1, 5, 15):
        when += timedelta(minutes=minutes)
        run_once(db_engine, Capture(fail=True), when)
    with Session(db_engine) as db:
        row = db.scalar(select(SosContactEmail))
        assert (row.status, row.attempts, row.last_error) == ('failed', 4, 'ConnectionRefusedError')


def test_file_outbox_writes_email(tmp_path):
    path = FileOutbox(tmp_path, 'carecircle@example.test').send('r@example.com', 'CareCircle emergency SOS', 'Body text')
    message = message_from_bytes(path.read_bytes(), policy=policy.default)
    assert message['To'] == 'r@example.com' and message.get_content().strip() == 'Body text'


# ---------------------------------------------------------------- profile, contacts and access

def test_profile_and_contacts_rules(owner):
    c, _, p = owner
    card = c.get(f'{base(p)}/health-card').json()
    assert card['profile']['escalation_minutes'] == 5 and card['can_manage'] and card['can_trigger']
    assert profile(c, p, conditions='   ').json()['conditions'] is None
    for n in range(3):
        assert add_contact(c, p, f'c{n}@example.com').status_code == 201
    assert add_contact(c, p, 'C0@example.com').status_code == 409  # duplicate, case-insensitive
    assert add_contact(c, p, 'c3@example.com').status_code == 409  # at most three
    assert len(c.get(f'{base(p)}/health-card').json()['contacts']) == 3


def test_access_boundaries(owner, accounts, db_engine):
    c, _, p = owner
    contact = add_contact(c, p).json()
    reader, _ = accounts('Reader')
    token, _ = invite(owner, viewer_email(reader), ['alerts:read'])
    accept(reader, token)
    card = reader.get(f'{base(p)}/health-card').json()
    assert card['contacts'][0]['email'] is None and card['can_trigger'] is False
    assert sos(reader, p).status_code == 403
    assert profile(reader, p).status_code == 403
    assert add_contact(reader, p, 'x@example.com').status_code == 403
    assert reader.delete(f'{base(p)}/emergency-contacts/{contact["id"]}').status_code == 403
    outsider, _ = accounts('Outsider')
    for response in (outsider.get(f'{base(p)}/health-card'), outsider.get(f'{base(p)}/sos'), sos(outsider, p)):
        assert response.status_code == 404
    # Another patient's contact cannot be removed through this patient's URL.
    other, _ = accounts('Other')
    other_patient = other.post('/api/v1/patients', json=dict(display_name='Other', timezone='Asia/Dhaka', kind='self',
                               consent=True, consent_basis='I consent to this synthetic test profile.')).json()
    assert other.delete(f'{base(other_patient)}/emergency-contacts/{contact["id"]}').status_code == 404
    # CSRF is required for an SOS.
    token_header = c.headers.pop('X-CSRF-Token')
    assert sos(c, p).status_code == 403
    c.headers['X-CSRF-Token'] = token_header
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(SosEvent)) == 0


def test_revoked_member_loses_sos_access_and_alert(owner, accounts, db_engine):
    c, _, p = owner
    helper, helper_user = accounts('Helper')
    token, _ = invite(owner, viewer_email(helper), ['alerts:write'])
    assert accept(helper, token).status_code == 200
    members = c.get(f'{base(p)}/circle').json()['members']
    member_id = next(m['id'] for m in members if m['user_id'] == helper_user['id'])
    assert c.delete(f'{base(p)}/circle/members/{member_id}').status_code in (200, 204)
    assert sos(helper, p).status_code == 404
    assert helper.get(f'{base(p)}/sos').status_code == 404
    sos(c, p)
    with Session(db_engine) as db:
        users = set(db.scalars(select(AlertRecipient.user_id)))
        assert helper_user['id'] not in users
