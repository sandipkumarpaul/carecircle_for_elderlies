"""CC-19 family tasks and CC-20 privacy controls: rules, races, revocation, audit, export and erasure."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (Alert, AlertRecipient, AuditEvent, Base, Delivery, ErasureReceipt, FamilyTask, Patient,
                        PrivacyExport, User)
from app.models.identity import utcnow
from app.run_care_jobs import run_once
from app.schemas.privacy import ErasureInput, ExportInput
from app.schemas.tasks import TaskCreate, TaskUpdate
from app.services.privacy import owned_rows
from tests.test_sandip_mysql import accept, invite
from tests.test_sandip_s3_mysql import add_contact, base, profile, sos, viewer_email
from tests.test_tanjila_mysql import catalogue, check, confirm, item  # noqa: F401 (fixture)

pytestmark = pytest.mark.mysql


def join(owner, accounts, name, scopes, role='secondary'):
    """Invite a new account into the owner's circle; returns (client, user, member id)."""
    client, user = accounts(name)
    token, _ = invite(owner, viewer_email(client), scopes, role)
    assert accept(client, token).status_code == 200
    members = owner[0].get(f'{base(owner[2])}/circle').json()['members']
    return client, user, next(m['id'] for m in members if m['user_id'] == user['id'])


def add(client, patient, **body):
    result = client.post(f'{base(patient)}/tasks', json=dict(title='Buy gloves') | body)
    assert result.status_code == 201, result.text
    return result.json()


def act(client, patient, task, action):
    return client.post(f'{base(patient)}/tasks/{task["id"]}/{action}')


def local(patient, delta):
    from zoneinfo import ZoneInfo
    return (utcnow() + delta).astimezone(ZoneInfo(patient['timezone'])).strftime('%Y-%m-%dT%H:%M')


# ---------------------------------------------------------------- CC-19 family tasks

@pytest.mark.parametrize('model, body', [
    (TaskCreate, dict(title='   ')), (TaskCreate, dict(title='x' * 201)), (TaskCreate, dict()),
    (TaskCreate, dict(title='A', due_local='2030-01-01T10:00:00Z')), (TaskCreate, dict(title='A', assignee_id=str(uuid4()))),
    (TaskUpdate, dict()), (TaskUpdate, dict(title=None)), (ExportInput, dict(expires_in_hours=0)),
    (ExportInput, dict(expires_in_hours=73)), (ErasureInput, dict(confirm_name='A', understood=False)),
])
def test_invalid_input(model, body):
    with pytest.raises(ValidationError):
        model(**body)


def test_create_claim_complete_with_due_time_in_patient_timezone(owner, accounts, db_engine):
    c, _, p = owner
    helper, user, _ = join(owner, accounts, 'Helper', ['tasks:write'])
    task = add(c, p, title='  Collect report  ', notes=' ', due_local='2030-01-15T17:30')
    assert (task['title'], task['notes'], task['status']) == ('Collect report', None, 'open')
    assert task['due_at'].startswith('2030-01-15T11:30') and task['due_local'] == '2030-01-15T17:30'  # Dhaka is UTC+6
    assert act(helper, p, task, 'complete').status_code == 409  # must be claimed first
    claimed = act(helper, p, task, 'claim').json()
    assert claimed['assignee_name'] == 'Helper' and claimed['can_complete'] and not claimed['can_edit']
    assert act(helper, p, task, 'claim').status_code == 409
    done = act(helper, p, task, 'complete').json()
    assert done['status'] == 'done' and done['completed_at'] and not done['can_cancel']
    for action in ('claim', 'release', 'complete', 'cancel'):
        assert act(c, p, task, action).status_code == 409
    assert c.get(f'{base(p)}/tasks?status=active').json()['total'] == 0
    assert c.get(f'{base(p)}/tasks?status=done').json()['total'] == 1
    with Session(db_engine) as db:
        actions = set(db.scalars(select(AuditEvent.action).where(AuditEvent.resource_id == task['id'])))
        assert {'task.created', 'task.claimed', 'task.completed'} <= actions


def test_past_due_rejected_and_order_soonest_first(owner):
    c, _, p = owner
    assert c.post(f'{base(p)}/tasks', json=dict(title='Late', due_local='2020-01-01T10:00')).status_code == 422
    add(c, p, title='No date'); add(c, p, title='Later', due_local='2031-01-01T10:00'); add(c, p, title='Sooner', due_local='2030-01-01T10:00')
    assert [t['title'] for t in c.get(f'{base(p)}/tasks').json()['items']] == ['Sooner', 'Later', 'No date']


def test_concurrent_claim_has_one_winner(owner, accounts, db_engine):
    c, _, p = owner
    clients = [c] + [join(owner, accounts, f'Helper{n}', ['tasks:write'])[0] for n in range(3)]
    for _ in range(3):
        task = add(c, p)
        with ThreadPoolExecutor(4) as pool:
            codes = sorted(pool.map(lambda client: act(client, p, task, 'claim').status_code, clients))
        assert codes == [200, 409, 409, 409]
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action == 'task.claimed')) == 3


def test_only_the_right_people_change_a_task(owner, accounts):
    c, _, p = owner
    a, _, _ = join(owner, accounts, 'HelperA', ['tasks:write'])
    b, _, _ = join(owner, accounts, 'HelperB', ['tasks:write'])
    reader, _, _ = join(owner, accounts, 'Reader', ['tasks:read'])
    none, _, _ = join(owner, accounts, 'NoTasks', ['vitals:read'])
    outsider, _ = accounts('Outsider')
    task = add(a, p)
    assert act(a, p, task, 'claim').status_code == 200
    for action in ('complete', 'release', 'cancel'):
        assert act(b, p, task, action).status_code == 403  # neither assignee, creator nor manager
    assert b.patch(f'{base(p)}/tasks/{task["id"]}', json=dict(title='Mine')).status_code == 403
    shown = reader.get(f'{base(p)}/tasks').json()['items'][0]
    assert not any(v for k, v in shown.items() if k.startswith('can_'))
    assert act(reader, p, task, 'claim').status_code == 403
    assert none.get(f'{base(p)}/tasks').status_code == 403
    assert outsider.get(f'{base(p)}/tasks').status_code == 404 and act(outsider, p, task, 'claim').status_code == 404
    edited = a.patch(f'{base(p)}/tasks/{task["id"]}', json=dict(title='Buy masks')).json()
    assert edited['title'] == 'Buy masks' and edited['status'] == 'claimed'
    assert act(c, p, task, 'release').json()['status'] == 'open'  # circle manager
    assert act(b, p, task, 'claim').status_code == 200
    header = c.headers.pop('X-CSRF-Token')
    assert act(c, p, task, 'cancel').status_code == 403
    c.headers['X-CSRF-Token'] = header
    assert act(c, p, task, 'cancel').json()['assignee_name'] is None


def test_task_of_another_patient_is_not_found(owner, accounts):
    c, _, p = owner
    task = add(c, p)
    other, _ = accounts('Other')
    mine = other.post('/api/v1/patients', json=dict(display_name='Other', timezone='Asia/Dhaka', kind='self', consent=True,
                      consent_basis='I consent to this synthetic test profile.')).json()
    assert act(other, mine, task, 'claim').status_code == 404
    assert other.get(f'{base(mine)}/tasks').json()['total'] == 0


@pytest.mark.parametrize('how', ['revoke', 'narrow'])
def test_losing_access_releases_claims_and_hides_tasks(owner, accounts, how):
    c, _, p = owner
    helper, _, member = join(owner, accounts, 'Helper', ['tasks:write'])
    finished, held = add(c, p, title='Finished'), add(c, p, title='Held')
    act(helper, p, finished, 'claim'); act(helper, p, finished, 'complete'); act(helper, p, held, 'claim')
    url = f'{base(p)}/circle/members/{member}'
    if how == 'revoke':
        assert c.delete(url).status_code == 204
    else:
        assert c.patch(url, json=dict(role='secondary', scopes=['vitals:read'])).status_code == 200
    denied = 404 if how == 'revoke' else 403
    assert helper.get(f'{base(p)}/tasks').status_code == denied and act(helper, p, held, 'complete').status_code == denied
    tasks = {t['title']: t for t in c.get(f'{base(p)}/tasks').json()['items']}
    assert tasks['Held']['status'] == 'open' and tasks['Held']['assignee_name'] is None
    assert tasks['Finished']['status'] == 'done' and tasks['Finished']['assignee_name'] == 'Helper'  # history stays true
    assert act(c, p, held, 'claim').status_code == 200


def test_unrelated_access_change_keeps_the_claim(owner, accounts):
    c, _, p = owner
    helper, _, member = join(owner, accounts, 'Helper', ['tasks:write'])
    task = add(c, p)
    act(helper, p, task, 'claim')
    c.patch(f'{base(p)}/circle/members/{member}', json=dict(role='secondary', scopes=['tasks:write', 'vitals:read']))
    assert act(helper, p, task, 'complete').status_code == 200


def test_due_alert_once_to_permitted_people_and_closed_by_completion(owner, accounts, db_engine):
    c, me, p = owner
    helper, user, _ = join(owner, accounts, 'Helper', ['tasks:write', 'alerts:read'])
    _, blind, _ = join(owner, accounts, 'AlertsOnly', ['alerts:read'])
    task = add(c, p, due_local=local(p, timedelta(hours=2)))
    add(c, p, title='No date')
    assert run_once(db_engine)[0] == 0
    later = utcnow() + timedelta(hours=3)
    assert run_once(db_engine, later)[0] == 1 and run_once(db_engine, later)[0] == 0
    with Session(db_engine) as db:
        alert = db.scalar(select(Alert).where(Alert.type == 'task_due'))
        assert set(db.scalars(select(AlertRecipient.user_id).where(AlertRecipient.alert_id == alert.id))) == {me['id'], user['id']}
    # Moving the due time closes the old alert; the new time gets its own.
    c.patch(f'{base(p)}/tasks/{task["id"]}', json=dict(due_local=local(p, timedelta(hours=5))))
    assert run_once(db_engine, later)[0] == 0 and run_once(db_engine, utcnow() + timedelta(hours=6))[0] == 1
    act(helper, p, task, 'claim'); act(helper, p, task, 'complete')
    with Session(db_engine) as db:
        assert set(db.scalars(select(Alert.status))) == {'resolved'}
        assert 'pending' not in set(db.scalars(select(Delivery.status)))


# ---------------------------------------------------------------- CC-20 audit

def test_audit_records_views_and_changes_without_raw_data(catalogue, accounts, db_engine):
    c, _, p, meds = catalogue
    helper, _, _ = join((c, None, p), accounts, 'Helper', ['symptoms:write', 'vitals:read'])
    c.post(f'{base(p)}/vitals', json=dict(kind='sugar', unit='mmol/L', value='7.77'))
    helper.post(f'{base(p)}/symptoms', json=dict(description='SECRET-DIZZY', severity='mild', occurred_at=utcnow().isoformat()))
    assert confirm(c, p, check(c, p, [item(meds['Demo Alpha'])])).status_code == 200
    for _ in range(3):
        assert helper.get(f'{base(p)}/vitals?kind=sugar').status_code == 200
    assert helper.get(f'{base(p)}/prescriptions').status_code == 403
    body = c.get(f'{base(p)}/audit?limit=100').json()
    seen = [(e['actor_name'], e['action']) for e in body['items']]
    assert seen.count(('Helper', 'vitals.viewed')) == 1  # repeats inside ten minutes are one entry
    assert ('Helper', 'symptom.recorded') in seen and ('Helper', 'symptoms.submitted') not in seen  # not recorded twice
    assert any(a == 'medicine_record_confirmed' for _, a in seen) and not any(a == 'prescriptions.submitted' for _, a in seen)
    assert any(a == 'interaction-check.submitted' for _, a in seen)  # this route has no audit of its own
    assert not any('prescriptions' in a and n == 'Helper' for n, a in seen)  # a denied read is not an access
    text = json.dumps(body)
    assert 'SECRET-DIZZY' not in text and '7.77' not in text and 'kind=' not in text
    views = c.get(f'{base(p)}/audit?kind=view&limit=100').json()
    changes = c.get(f'{base(p)}/audit?kind=change&limit=100').json()
    assert views['total'] + changes['total'] == c.get(f'{base(p)}/audit').json()['total']
    assert all('viewed' in e['action'] for e in views['items'])
    assert helper.get(f'{base(p)}/audit').status_code == 403


# ---------------------------------------------------------------- CC-20 export

def new_export(client, patient, **body):
    result = client.post(f'{base(patient)}/privacy/exports', json=body)
    assert result.status_code == 201, result.text
    return result.json()


def download(client, patient, export):
    return client.get(f'{base(patient)}/privacy/exports/{export["id"]}/download')


def test_export_contents_expiry_and_cleanup(catalogue, db_engine):
    c, _, p, meds = catalogue
    confirm(c, p, check(c, p, [item(meds['Demo Alpha'])]))
    add_contact(c, p); profile(c, p); sos(c, p); add(c, p, title='Buy gloves')
    invite((c, None, p), 'pending@example.com')
    first, second = new_export(c, p), new_export(c, p, expires_in_hours=1)
    assert download(c, p, first).status_code == 410  # replaced by the newer file
    response = download(c, p, second)
    assert response.status_code == 200 and 'attachment' in response.headers['content-disposition']
    assert response.headers['cache-control'] == 'no-store'
    data = response.json()
    assert data['patient']['display_name'] == 'Synthetic Patient' and data['not_included'] == []
    sections = data['sections']
    assert sections['prescription_items'][0]['medicine'].startswith('Demo Alpha')
    assert sections['family_tasks'][0]['created_by'] and sections['sos_events'] and sections['scheduled_doses']
    assert sections['invitations'][0]['email_normalized'] == 'pending@example.com'
    assert 'token_hash' not in response.text and 'password' not in response.text and 'client_key' not in response.text
    run_once(db_engine, utcnow() + timedelta(minutes=59))
    assert download(c, p, second).status_code == 200
    assert run_once(db_engine, utcnow() + timedelta(minutes=61))[1] == 1
    with Session(db_engine) as db:
        assert set(db.scalars(select(PrivacyExport.content))) == {None}
        db.get(PrivacyExport, second['id']).expires_at = utcnow() - timedelta(seconds=1); db.commit()
    assert download(c, p, second).status_code == 410
    assert [e['status'] for e in c.get(f'{base(p)}/privacy/exports').json()['items']] == ['expired', 'withdrawn']


def test_expiry_is_enforced_before_cleanup_runs(owner, db_engine):
    c, _, p = owner
    export = new_export(c, p)
    with Session(db_engine) as db, db.begin():
        db.get(PrivacyExport, export['id']).expires_at = utcnow() - timedelta(seconds=1)
    assert download(c, p, export).status_code == 410


def test_export_is_private_scoped_and_withdrawn_with_access(owner, accounts, db_engine):
    c, _, p = owner
    c.post(f'{base(p)}/vitals', json=dict(kind='sugar', unit='mmol/L', value='7.77'))
    sos(c, p, share_location=True, latitude=23.78, longitude=90.41)
    primary, _, member = join(owner, accounts, 'Primary', ['circle:manage', 'privacy:manage', 'alerts:read'], 'primary')
    helper, _, _ = join(owner, accounts, 'Helper', ['vitals:write'])
    export = new_export(primary, p)
    data = download(primary, p, export).json()
    assert 'vitals' in data['not_included'] and 'vitals' not in data['sections']
    event = data['sections']['sos_events'][0]
    assert event['health_snapshot']['vitals'] is None and 'latitude' not in event
    assert download(c, p, export).status_code == 404  # not even the patient opens someone else's file
    assert helper.post(f'{base(p)}/privacy/exports', json={}).status_code == 403
    assert accounts('Outsider')[0].post(f'{base(p)}/privacy/exports', json={}).status_code == 404
    keep = dict(role='primary', scopes=['circle:manage', 'privacy:manage'])
    assert c.patch(f'{base(p)}/circle/members/{member}', json=keep).status_code == 200
    assert download(primary, p, export).status_code == 410
    with Session(db_engine) as db:
        assert db.scalar(select(PrivacyExport.content)) is None


# ---------------------------------------------------------------- CC-20 erasure

def erase(client, patient, name='Synthetic Patient', understood=True):
    return client.post(f'{base(patient)}/privacy/erasures', json=dict(confirm_name=name, understood=understood))


def test_erasure_removes_everything_and_leaves_other_patients(catalogue, accounts, db_engine):
    c, me, p, meds = catalogue
    helper, _, _ = join((c, None, p), accounts, 'Helper', ['tasks:write', 'alerts:write', 'vitals:read'])
    result = confirm(c, p, check(c, p, [item(meds['Demo Alpha'])]))
    version = result.json()['version_id']
    checked = c.post(f'{base(p)}/interaction-check', json=dict(items=[item(meds['Demo Beta'])], replaces_version_id=version,
                     change_reason='Changed by doctor')).json()
    assert confirm(c, p, checked).status_code == 200  # a revision points back at the first version
    add_contact(c, p); profile(c, p); sos(c, p); add(helper, p); new_export(c, p)
    c.post(f'{base(p)}/vitals', json=dict(kind='sugar', unit='mmol/L', value='7.77'))
    helper.put(f'{base(p)}/alert-preferences', json=dict(timezone='UTC'))
    other, _ = accounts('Other')
    kept = other.post('/api/v1/patients', json=dict(display_name='Kept', timezone='Asia/Dhaka', kind='self', consent=True,
                      consent_basis='I consent to this synthetic test profile.')).json()
    add(other, kept); sos(other, kept)

    assert erase(c, p, name='Wrong').status_code == 422 and erase(c, p, understood=False).status_code == 422
    assert erase(helper, p).status_code == 403 and erase(other, p).status_code == 404
    with Session(db_engine) as db:
        assert db.get(Patient, p['id'])
        before = {t.name: db.scalar(select(func.count()).select_from(t).where(cond)) for t, cond in owned_rows(p['id'])}
        others = {t.name: db.scalar(select(func.count()).select_from(t).where(cond)) for t, cond in owned_rows(kept['id'])}
    response = erase(c, p)
    assert response.status_code == 201, response.text
    receipt = response.json()
    assert receipt['removed_counts'] == {name: n for name, n in before.items() if n}
    assert {'prescription_versions', 'alert_recipients', 'privacy_exports', 'audit_events', 'circle_memberships'} <= set(receipt['removed_counts'])
    assert 'Synthetic' not in response.text
    with Session(db_engine) as db:
        assert db.get(Patient, p['id']) is None and db.get(User, me['id'])
        for table in Base.metadata.sorted_tables:  # look everywhere, not only where the service looked
            if 'patient_id' in table.c:
                assert db.scalar(select(func.count()).select_from(table).where(table.c.patient_id == p['id'])) == 0, table.name
        assert {t.name: db.scalar(select(func.count()).select_from(t).where(cond)) for t, cond in owned_rows(kept['id'])} == others
        assert db.scalar(select(func.count()).select_from(ErasureReceipt)) == 1
    for client in (c, helper):
        assert client.get(f'{base(p)}/tasks').status_code == 404
        assert client.get('/api/v1/patients').json()['total'] == 0
    assert erase(c, p).status_code == 404
    assert [r['patient_ref'] for r in c.get('/api/v1/privacy/erasures').json()['items']] == [p['id']]
    assert helper.get('/api/v1/privacy/erasures').json()['items'] == []


def test_who_may_erase(owner, accounts):
    c, _, p = owner
    primary, _, _ = join(owner, accounts, 'Primary', ['circle:manage', 'privacy:manage'], 'primary')
    assert primary.get(f'{base(p)}/privacy/exports').json()['can_erase'] is False
    assert erase(primary, p).status_code == 403  # a person's own profile is theirs to erase
    dependent = primary.post('/api/v1/patients', json=dict(display_name='Dependent', timezone='Asia/Dhaka', kind='dependent',
                             consent=True, consent_basis='I legally represent this synthetic person.')).json()
    assert erase(primary, dependent, name='Dependent').status_code == 201
