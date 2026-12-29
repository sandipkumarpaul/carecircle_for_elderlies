"""Sprint 4 integration (Tanjila): the required cross-feature scenarios in docs/features.md, on real MySQL.

Single-feature rules stay in each member's own test file. These tests follow one patient's data through several
features, and check that the features agree with each other.
"""
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import dispatch_checkins, dispatch_digest, dispatch_sos
from app.main import app
from app.models import AdherenceRecord, Alert, Delivery, DoseEvent
from app.models.identity import utcnow
from app.services.circle import locked_patient
from scripts.run_missed_dose_jobs import run_once as missed_dose_job
from tests.test_sandip_s3_mysql import Capture, add_contact, base, sos
from tests.test_sandip_s4_mysql import join
from tests.test_tanjila_mysql import catalogue, check, confirm, item  # noqa: F401 (fixture)

pytestmark = pytest.mark.mysql
ALL_READS = ['medicines:read', 'adherence:read', 'vitals:read', 'symptoms:read', 'appointments:read', 'tasks:read',
             'alerts:read']


# ---------------------------------------------------------------- helpers

def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


@pytest.fixture
def care(catalogue, db_engine):
    """A patient taking Demo Alpha at 08:00 and 20:00, confirmed through the normal warning review."""
    client, user, patient, medicines = catalogue
    proposed = item(medicines['Demo Alpha']) | dict(times_local=['08:00', '20:00'])
    version = ok(confirm(client, patient, check(client, patient, [proposed])))['version_id']
    return SimpleNamespace(client=client, user=user, patient=patient, medicines=medicines, version=version,
                           url=base(patient), engine=db_engine, circle=(client, user, patient))


def past_doses(care, *hours_ago):
    """Move the first generated doses into the past, as if that much time had gone by. Returns their IDs."""
    now = utcnow()
    with Session(care.engine) as db, db.begin():
        events = db.scalars(select(DoseEvent).where(DoseEvent.status == 'pending', DoseEvent.scheduled_at > now)
                            .order_by(DoseEvent.scheduled_at).limit(len(hours_ago))).all()
        for event, hours in zip(events, hours_ago, strict=True):
            event.scheduled_at = now - timedelta(hours=hours)
            event.grace_until = event.scheduled_at + timedelta(minutes=30)
        return [event.id for event in events]


def answer(care, dose_id, action, client=None, key=None):
    return (client or care.client).post(f'{care.url}/doses/{dose_id}/adherence',
                                        json=dict(action=action, idempotency_key=str(key or uuid4())))


def dashboard(care, client=None):
    return ok((client or care.client).get(f'{care.url}/analytics/adherence'))


def revise(care, **changes):
    proposed = item(care.medicines['Demo Alpha']) | dict(times_local=['08:00', '20:00']) | changes
    review = ok(care.client.post(f'{care.url}/interaction-check', json=dict(
        items=[proposed], replaces_version_id=care.version, change_reason='Dose changed by doctor')))
    return ok(confirm(care.client, care.patient, review))['version_id']


def item_id(care):
    """The prescription item that the pending doses come from."""
    with Session(care.engine) as db:
        return db.scalar(select(DoseEvent.prescription_item_id).where(DoseEvent.status == 'pending').limit(1))


def refill(care, quantity, threshold='0', client=None, key=None):
    return (client or care.client).post(f'{care.url}/stock/{item_id(care)}/refills', json=dict(
        quantity=str(quantity), low_stock_threshold=str(threshold), idempotency_key=str(key or uuid4())))


def stock(care, client=None):
    return ok((client or care.client).get(f'{care.url}/stock'))['items'][0]


def dose_rows(care):
    with Session(care.engine) as db:
        return {d.id: (d.status, d.scheduled_at, d.quantity, d.prescription_item_id)
                for d in db.scalars(select(DoseEvent).where(DoseEvent.patient_id == care.patient['id']))}


def open_link(token):
    """Open a doctor share link as someone who is not signed in."""
    with TestClient(app) as anonymous:
        return anonymous.get(f'/api/v1/shares/{token}')


def pdf_text(response):
    assert response.status_code == 200 and response.content.startswith(b'%PDF'), response.text
    return response.content.decode('latin-1').replace('\\(', '(').replace('\\)', ')')


# ---------------------------------------------------------------- 1. patient isolation on every route

def patient_routes():
    """Every (method, path) below /patients/{patient_id}, read from the running app so new routes are included."""
    return [(method.upper(), path) for path, methods in app.openapi()['paths'].items()
            if '/patients/{patient_id}' in path for method in methods]


def valid_bodies(medicine_id):
    """Valid input for write routes, so that a refusal is about access and not about the form."""
    return {
        '/allergies': dict(generic_names=['x']),
        '/interaction-check': dict(items=[dict(medicine_id=medicine_id, quantity_per_dose='1', unit='tablet',
            start_date='2030-01-01', schedule_kind='as_needed', times_local=[], timezone='Asia/Dhaka')]),
        '/prescriptions/confirm': dict(check_id=str(uuid4()), acknowledged_warning_ids=[]),
        '/prescriptions/{prescription_id}/stop': dict(expected_version_id=str(uuid4()), reason='Stop'),
        '/doses/{dose_event_id}/adherence': dict(action='taken', idempotency_key=str(uuid4())),
        '/vitals': dict(kind='sugar', unit='mmol/L', value='7'),
        '/symptoms': dict(description='x', severity='mild', occurred_at=utcnow().isoformat()),
        '/symptoms/{symptom_id}/association': dict(related_item_id=None),
        '/symptom-settings': dict(association_window_days=7),
        '/tasks': dict(title='x'),
        '/sos': dict(client_key=str(uuid4())),
        '/emergency-contacts': dict(name='x', email='x@example.com', relationship='Son', consent=True),
        '/emergency-profile': dict(blood_group='O+', conditions='x', share_card_with_contacts=False, escalation_minutes=5),
        '/alert-preferences': dict(timezone='UTC'),
        '/digests': {}, '/privacy/exports': {}, '/summaries': {}, '/summaries/{summary_id}/shares': {},
        '/checkins': dict(response='x'),
        '/stock/{prescription_item_id}/refills': dict(quantity='5', idempotency_key=str(uuid4())),
        '/privacy/erasures': dict(confirm_name='Synthetic Patient', understood=True),
        '/circle/invites': dict(email='x@example.com', role='secondary', scopes=['tasks:read'], consent=True),
        '/circle/members/{member_id}': dict(role='secondary', scopes=['tasks:read']),
    }


def call_every_route(client, patient_id, bodies):
    results = {}
    for method, path in patient_routes():
        tail = path.partition('{patient_id}')[2]
        url = path.replace('{patient_id}', patient_id).replace('{action}', 'acknowledge').replace('{kind}', 'bp').replace('{item_index}', '0')
        url = re.sub(r'\{\w+\}', lambda _: str(uuid4()), url)
        body = None if method in ('GET', 'DELETE') else bodies.get(tail, {})
        results[method, tail] = client.request(method, url, json=body).status_code
    return results


def test_every_patient_route_refuses_outsiders_revoked_members_and_anonymous_users(care, accounts):
    revoked, _, member = join(care.circle, accounts, 'Revoked', ALL_READS + ['tasks:write', 'alerts:write'])
    assert revoked.get(f'{care.url}/doses').status_code == 200
    assert care.client.delete(f'{care.url}/circle/members/{member}').status_code == 204
    outsider, _ = accounts('Outsider')
    bodies = valid_bodies(care.medicines['Demo Alpha']['id'])
    before = dose_rows(care)
    for client in (outsider, revoked):
        results = call_every_route(client, care.patient['id'], bodies)
        assert len(results) >= 50
        assert {route: code for route, code in results.items() if route[0] == 'GET' and code != 404} == {}
        assert {route: code for route, code in results.items() if route[1] in bodies and code != 404} == {}
        # Routes without a sample body (uploads, or added later) may refuse the form first, but never succeed.
        assert {route: code for route, code in results.items() if code not in (404, 403, 422)} == {}
    with TestClient(app) as anonymous:
        assert set(call_every_route(anonymous, care.patient['id'], bodies).values()) <= {401, 403}
    assert dose_rows(care) == before


def test_another_patients_record_ids_do_not_work_under_your_own_profile(care, accounts):
    c, url = care.client, care.url
    [dose] = past_doses(care, 0.1)
    task = ok(c.post(f'{url}/tasks', json=dict(title='Private task')), 201)['id']
    symptom = ok(c.post(f'{url}/symptoms', json=dict(description='Private', severity='mild', occurred_at=utcnow().isoformat())), 201)['id']
    export = ok(c.post(f'{url}/privacy/exports', json={}), 201)['id']
    summary = ok(c.post(f'{url}/summaries', json={}), 201)['id']
    link = ok(c.post(f'{url}/summaries/{summary}/shares', json={}), 201)
    sos(c, care.patient)
    alert = ok(c.get(f'{url}/alerts'))['items'][0]['id']
    prescription = ok(c.get(f'{url}/prescription-history'))['items'][0]
    other, _ = accounts('Other')
    mine = base(ok(other.post('/api/v1/patients', json=dict(display_name='Other', timezone='Asia/Dhaka', kind='self',
                consent=True, consent_basis='I consent to this synthetic test profile.')), 201))
    before = dose_rows(care)
    attempts = [
        other.post(f'{mine}/doses/{dose}/adherence', json=dict(action='taken', idempotency_key=str(uuid4()))),
        other.post(f'{mine}/tasks/{task}/claim'), other.get(f'{mine}/symptoms/{symptom}'),
        other.post(f'{mine}/alerts/{alert}/acknowledge'), other.get(f'{mine}/privacy/exports/{export}/download'),
        other.get(f'{mine}/summaries/{summary}/pdf'), other.post(f'{mine}/summaries/{summary}/shares', json={}),
        other.post(f'{mine}/summaries/{summary}/shares/{link["id"]}/revoke'),
        other.post(f'{mine}/prescriptions/{prescription["prescription_id"]}/stop', json=dict(expected_version_id=care.version, reason='Stop')),
        other.post(f'{mine}/interaction-check', json=dict(items=[item(care.medicines['Demo Alpha'])],
                   replaces_version_id=care.version, change_reason='Change')),
    ]
    assert [r.status_code for r in attempts] == [404] * len(attempts)
    assert dose_rows(care) == before
    for path in ('doses', 'doses/due', 'prescriptions', 'prescription-history', 'symptoms', 'tasks', 'alerts', 'vitals', 'sos',
                 'summaries', 'risk'):
        assert ok(other.get(f'{mine}/{path}'))['items'] == [], path
    assert open_link(link['token']).status_code == 200  # the other patient's attempt to withdraw it did nothing


# ---------------------------------------------------------------- 2. prescription -> doses -> taken -> analytics

def test_confirmed_prescription_flows_through_doses_to_every_adherence_figure(care, accounts):
    assert ok(care.client.get(f'{care.url}/doses'))['total'] in range(26, 29)  # 14 days, minus today's elapsed times
    assert dashboard(care)['eligible'] == 0 and dashboard(care)['adherence_percent'] is None
    on_time, late, skipped, unanswered = past_doses(care, 0.2, 2, 3, 4)
    helper, _, _ = join(care.circle, accounts, 'Helper', ['adherence:write'])
    assert {d['id'] for d in ok(helper.get(f'{care.url}/doses/due'))['items']} == {on_time, late, skipped, unanswered}
    key = uuid4()
    first = ok(answer(care, on_time, 'taken', helper, key))
    assert ok(answer(care, on_time, 'taken', helper, key))['record_id'] == first['record_id']
    ok(answer(care, late, 'taken')); ok(answer(care, skipped, 'skipped'))
    with Session(care.engine) as db, db.begin():  # the on-time dose's window has now ended too
        db.get(DoseEvent, on_time).grace_until = utcnow()
    figures = dashboard(care)
    assert {k: figures[k] for k in ('eligible', 'taken', 'on_time', 'skipped', 'missed', 'unconfirmed')} == dict(
        eligible=4, taken=2, on_time=1, skipped=1, missed=0, unconfirmed=1)
    assert (figures['adherence_percent'], figures['on_time_percent']) == ('50.0', '25.0')
    assert [m['name'] for m in figures['by_medicine']] == ['Demo Alpha'] and figures['by_medicine'][0]['taken'] == 2
    assert missed_dose_job(care.engine)[0] == 1  # marking it missed moves it between columns, not out of the total
    after = dashboard(care)
    assert (after['eligible'], after['missed'], after['unconfirmed'], after['adherence_percent']) == (4, 1, 0, '50.0')
    # A caregiver without medicine access sees the same totals but no medicine names.
    assert dashboard(care, helper)['taken'] == 2 and dashboard(care, helper)['by_medicine'] is None


def test_stock_follows_the_same_answers_as_the_adherence_figures(care, accounts):
    helper, _, _ = join(care.circle, accounts, 'Helper', ['adherence:read', 'adherence:write', 'alerts:read'])
    on_time, late, skipped, unanswered = past_doses(care, 0.2, 2, 3, 4)
    ok(refill(care, 5, threshold=3))
    assert helper.get(f'{care.url}/stock').status_code == 403  # may answer doses, may not see medicines
    key = uuid4()
    for _ in range(2):  # a retry of the same answer must not use a second tablet
        ok(answer(care, on_time, 'taken', helper, key))
    ok(answer(care, skipped, 'skipped'))
    assert missed_dose_job(care.engine)[0] == 2 and stock(care)['available_quantity'] == '4.000'
    ok(answer(care, late, 'taken'))  # answered after it was marked missed
    with Session(care.engine) as db, db.begin():  # the on-time dose's window has now ended too
        db.get(DoseEvent, on_time).grace_until = utcnow()
    figures, now = dashboard(care), stock(care)
    assert figures['taken'] == 2 and (now['available_quantity'], now['is_low_stock']) == ('3.000', True)
    moves = ok(care.client.get(f'{care.url}/stock/{item_id(care)}/transactions'))['items']
    assert sorted((m['transaction_type'], m['quantity'], m['dose_event_id']) for m in moves if m['dose_event_id']) == sorted(
        ('consumption', '1.000', dose) for dose in (on_time, late))
    assert len(moves) == 3
    low = lambda who: [a['type'] for a in ok(who.get(f'{care.url}/alerts'))['items'] if a['type'] == 'low_stock']
    assert low(care.client) == ['low_stock'] and low(helper) == []  # the alert needs medicine access too


def test_empty_stock_never_blocks_a_truthful_taken_answer(care):
    first, second = past_doses(care, 2, 1)
    ok(refill(care, 1))
    ok(answer(care, first, 'taken')); ok(answer(care, second, 'taken'))
    assert dashboard(care)['taken'] == 2 and stock(care)['is_low_stock'] is True
    with Session(care.engine) as db:  # both answers fall on one day, so there is one alert
        assert db.scalar(select(func.count()).select_from(Alert).where(Alert.type == 'low_stock')) == 1


def test_two_people_answering_one_dose_use_stock_once(care, accounts):
    helper, _, _ = join(care.circle, accounts, 'Helper', ['adherence:write'])
    dose, = past_doses(care, 0.2)
    ok(refill(care, 5))
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda c: answer(care, dose, 'taken', c), (care.client, helper)))
    assert codes == [200, 409] and stock(care)['available_quantity'] == '4.000'


def test_stock_is_erased_with_the_profile(care):
    dose, = past_doses(care, 0.2)
    ok(refill(care, 5)); ok(answer(care, dose, 'taken'))
    removed = ok(care.client.post(f'{care.url}/privacy/erasures', json=dict(
        confirm_name='Synthetic Patient', understood=True)), 201)['removed_counts']
    assert (removed['medicine_stocks'], removed['stock_transactions']) == (1, 2)


# ---------------------------------------------------------------- 3. revise and stop

def test_revision_and_stop_cancel_only_future_doses_and_reach_the_other_features(care, accounts):
    helper, helper_user, _ = join(care.circle, accounts, 'Helper', ALL_READS)
    taken, skipped, open_dose = past_doses(care, 5, 3, 0.1)
    ok(answer(care, taken, 'taken')); ok(answer(care, skipped, 'skipped'))
    history, figures, before = {taken, skipped, open_dose}, dashboard(care), dose_rows(care)

    second = revise(care, quantity_per_dose='2')
    after = dose_rows(care)
    assert {i: after[i] for i in history} == {i: before[i] for i in history}
    assert {after[i][0] for i in set(before) - history} == {'cancelled'}
    new = [after[i] for i in set(after) - set(before)]
    assert new and {(status, quantity) for status, _, quantity, _ in new} == {('pending', 2)}
    assert {d['quantity'] for d in ok(care.client.get(f'{care.url}/doses'))['items']} == {'2.000'}
    assert dashboard(care) | dict(as_of=None) == figures | dict(as_of=None)
    # CC-13 offers the revision as a possible association; CC-16 puts the new dose on the health card; CC-18 tells the circle.
    symptom = ok(care.client.post(f'{care.url}/symptoms', json=dict(description='Dizzy', severity='mild', occurred_at=utcnow().isoformat())), 201)
    assert symptom['possible_associations'][0]['kind'] == 'revised'
    card = ok(care.client.get(f'{care.url}/health-card'))
    assert [m['dose'] for m in card.get('card', card)['medicines']] == ['2 tablet']
    assert [a['type'] for a in ok(helper.get(f'{care.url}/alerts'))['items']] == ['prescription_changed']
    ok(answer(care, open_dose, 'taken'))  # a dose already due under the old version can still be answered

    root = ok(care.client.get(f'{care.url}/prescription-history'))['items'][0]['prescription_id']
    ok(care.client.post(f'{care.url}/prescriptions/{root}/stop', json=dict(expected_version_id=second, reason='Course finished')))
    assert ok(care.client.get(f'{care.url}/doses'))['total'] == 0
    card = ok(care.client.get(f'{care.url}/health-card'))
    assert card.get('card', card)['medicines'] == []
    assert ok(care.client.post(f'{care.url}/doses/refresh'))['horizon_days'] == 14  # a refresh does not bring them back
    assert ok(care.client.get(f'{care.url}/doses'))['total'] == 0
    assert {i: dose_rows(care)[i][0] for i in history} == {taken: 'taken', skipped: 'skipped', open_dose: 'taken'}


# ---------------------------------------------------------------- 4. missed dose -> alert -> escalation -> acknowledgement

def test_missed_dose_raises_one_alert_and_acknowledging_stops_the_chain(care, accounts):
    helper, _, _ = join(care.circle, accounts, 'Helper', ['alerts:write', 'adherence:read'])
    blind, _, _ = join(care.circle, accounts, 'NoAdherence', ['alerts:read'])
    [dose] = past_doses(care, 1)
    assert [missed_dose_job(care.engine) for _ in range(3)] == [(1, 0), (0, 0), (0, 0)]
    [alert] = ok(helper.get(f'{care.url}/alerts'))['items']
    assert (alert['type'], alert['source_id'], alert['status']) == ('missed_dose', dose, 'open')
    assert ok(blind.get(f'{care.url}/alerts'))['items'] == []
    later = utcnow() + timedelta(minutes=61)
    assert missed_dose_job(care.engine, later)[1] == 1 and missed_dose_job(care.engine, later)[1] == 0
    ok(helper.post(f'{care.url}/alerts/{alert["id"]}/acknowledge'))
    assert missed_dose_job(care.engine, later + timedelta(hours=5))[1] == 0
    with Session(care.engine) as db:
        assert db.scalar(select(func.count()).select_from(Alert).where(Alert.type == 'missed_dose')) == 1
        deliveries = db.scalars(select(Delivery).where(Delivery.template_key == 'missed_dose')).all()
        assert len(deliveries) == 4 and {d.status for d in deliveries} == {'cancelled'}  # two people, two stages


def test_late_answer_after_the_missed_job_is_kept_with_the_missed_history(care):
    """Contract section 4: missed accepts a late taken or skipped, and never erases the missed log."""
    late, skipped = past_doses(care, 2, 3)
    assert missed_dose_job(care.engine)[0] == 2
    assert {d['id'] for d in ok(care.client.get(f'{care.url}/doses/due'))['items']} == {late, skipped}
    ok(answer(care, late, 'taken')); ok(answer(care, skipped, 'skipped'))
    assert answer(care, late, 'skipped').status_code == 409
    figures = dashboard(care)
    assert [figures[k] for k in ('eligible', 'taken', 'on_time', 'skipped', 'missed')] == [2, 1, 0, 1, 0]
    with Session(care.engine) as db:
        log = db.scalars(select(AdherenceRecord.action).where(AdherenceRecord.dose_event_id == late)).all()
        assert set(db.scalars(select(Alert.status).where(Alert.type == 'missed_dose'))) == {'resolved'}
        assert 'pending' not in set(db.scalars(select(Delivery.status).where(Delivery.template_key == 'missed_dose')))
    assert sorted(log) == ['missed', 'taken']
    assert missed_dose_job(care.engine, utcnow() + timedelta(hours=2)) == (0, 0)  # nothing left to escalate


def test_missed_checkin_alerts_only_permitted_people_once_and_is_erased_with_the_profile(care, accounts):
    """CC-17 with CC-01 access, the CC-18 alert centre and CC-20 erasure."""
    helper, _, _ = join(care.circle, accounts, 'Helper', ['alerts:write', 'adherence:read'])
    blind, _, _ = join(care.circle, accounts, 'NoAdherence', ['alerts:read'])
    late = utcnow().astimezone(ZoneInfo(care.patient['timezone'])).replace(hour=22)
    assert [dispatch_checkins.run_once(care.engine, late) for _ in range(2)] == [1, 0]
    assert [a['type'] for a in ok(helper.get(f'{care.url}/alerts'))['items']] == ['checkin_missed']
    assert ok(blind.get(f'{care.url}/alerts'))['items'] == [] and blind.get(f'{care.url}/checkins').status_code == 403
    assert helper.post(f'{care.url}/checkins', json=dict(response='Fine')).status_code == 403  # may read, not answer
    ok(care.client.post(f'{care.url}/checkins', json=dict(response='Fine')))
    assert care.client.post(f'{care.url}/checkins', json=dict(response='Again')).status_code == 409
    assert [c['response'] for c in ok(helper.get(f'{care.url}/checkins'))] == ['Fine']
    receipt = ok(care.client.post(f'{care.url}/privacy/erasures', json=dict(confirm_name='Synthetic Patient', understood=True)), 201)
    assert receipt['removed_counts']['daily_checkins'] == 1


# ---------------------------------------------------------------- 5. restarts, retries and concurrency

def test_two_missed_dose_jobs_at_once_do_not_duplicate_anything(care):
    past_doses(care, 1, 2, 3)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: missed_dose_job(care.engine), range(2)))
    assert sum(missed for missed, _ in results) == 3
    with Session(care.engine) as db:
        assert db.scalar(select(func.count()).select_from(AdherenceRecord)) == 3
        assert db.scalar(select(func.count()).select_from(Alert).where(Alert.type == 'missed_dose')) == 3


def test_missed_dose_job_waits_for_an_answer_that_is_being_saved(care):
    """Requests lock the patient and then the dose. The job must use the same order, or the two can deadlock."""
    [dose] = past_doses(care, 1)
    with ThreadPoolExecutor(1) as pool, Session(care.engine) as request:
        locked_patient(request, care.patient['id'])
        job = pool.submit(missed_dose_job, care.engine)
        pytest.raises(TimeoutError, job.result, timeout=1)  # waiting for the request
        event = request.scalar(select(DoseEvent).where(DoseEvent.id == dose).with_for_update())
        event.status = 'taken'
        request.commit()
        assert job.result(timeout=10) == (0, 0)
    assert dose_rows(care)[dose][0] == 'taken'


def test_sos_retries_and_parallel_senders_send_each_email_once(care, accounts):
    join(care.circle, accounts, 'Helper', ['alerts:read'])
    add_contact(care.client, care.patient)
    key = uuid4()
    with ThreadPoolExecutor(3) as pool:
        events = [r.json() for r in pool.map(lambda _: sos(care.client, care.patient, key), range(3))]
    assert len({e['id'] for e in events}) == 1
    sender, later = Capture(), utcnow() + timedelta(minutes=6)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: dispatch_sos.run_once(care.engine, sender, later), range(2)))
    dispatch_sos.run_once(care.engine, sender, later)  # restart
    recipients = [to for to, _, _ in sender.sent]
    assert len(recipients) == len(set(recipients)) and 'contact@example.com' in recipients


# ---------------------------------------------------------------- 6. revocation

def test_revoking_a_caregiver_stops_pending_deliveries_and_later_escalations(care, accounts):
    helper, user, member = join(care.circle, accounts, 'Helper', ['alerts:write', 'adherence:read', 'tasks:write'])
    past_doses(care, 1)
    missed_dose_job(care.engine)
    task = ok(helper.post(f'{care.url}/tasks', json=dict(title='Refill')), 201)['id']
    ok(helper.post(f'{care.url}/tasks/{task}/claim'))
    assert care.client.delete(f'{care.url}/circle/members/{member}').status_code == 204
    assert missed_dose_job(care.engine, utcnow() + timedelta(hours=2))[1] == 1
    with Session(care.engine) as db:
        theirs = db.scalars(select(Delivery).where(Delivery.recipient_user_id == user['id'])).all()
        assert theirs and 'pending' not in {d.status for d in theirs}
        assert db.scalar(select(func.count()).select_from(Delivery).where(
            Delivery.recipient_user_id == care.user['id'], Delivery.status == 'pending')) == 2
    assert ok(care.client.get(f'{care.url}/tasks'))['items'][0]['status'] == 'open'
    for path in ('alerts', 'tasks', 'doses/due', 'analytics/adherence'):
        assert helper.get(f'{care.url}/{path}').status_code == 404


@pytest.mark.parametrize('how', ['revoke', 'narrow', 'withdraw', 'erase'])
def test_doctor_share_link_ends_with_the_access_behind_it(care, accounts, how):
    """CC-01 access changes, a CC-15 withdrawal and CC-20 erasure each end a link that was working."""
    scopes = ['adherence:read', 'symptoms:read', 'summary:read', 'summary:create']
    maker, _, member = join(care.circle, accounts, 'Maker', scopes)
    ok(care.client.post(f'{care.url}/symptoms', json=dict(description='Private dizziness', severity='mild', occurred_at=utcnow().isoformat())), 201)
    summary = ok(maker.post(f'{care.url}/summaries', json={}), 201)
    share = ok(maker.post(f'{care.url}/summaries/{summary["id"]}/shares', json={}), 201)
    assert 'Private dizziness' in pdf_text(open_link(share['token']))
    if how == 'revoke':
        assert care.client.delete(f'{care.url}/circle/members/{member}').status_code == 204
    elif how == 'narrow':
        ok(care.client.patch(f'{care.url}/circle/members/{member}', json=dict(role='secondary', scopes=scopes[1:])))
    elif how == 'withdraw':  # the patient may withdraw a link that a caregiver made
        ok(care.client.post(f'{care.url}/summaries/{summary["id"]}/shares/{share["id"]}/revoke'))
    else:
        ok(care.client.post(f'{care.url}/privacy/erasures', json=dict(confirm_name='Synthetic Patient', understood=True)), 201)
    refused = open_link(share['token'])
    assert refused.status_code == (404 if how == 'erase' else 410)
    assert b'%PDF' not in refused.content and 'dizziness' not in refused.text
    if how != 'erase':
        log = ok(care.client.get(f'{care.url}/audit?limit=100'))['items']
        assert [e['action'] for e in log].count('summaries.shared_view_downloaded') == 1  # only the view that was served


# ---------------------------------------------------------------- 7. the same period gives the same figures everywhere

def test_dashboard_digest_email_and_export_agree_and_stay_in_scope(care, accounts):
    zone = ZoneInfo(care.patient['timezone'])
    today = utcnow().astimezone(zone).date()
    monday = today - timedelta(days=today.weekday() + 7)
    noon = utcnow().astimezone(zone).replace(hour=12, minute=0, second=0, microsecond=0)
    hours = [(utcnow() - (noon - timedelta(days=(today - monday).days - n))).total_seconds() / 3600 for n in range(4)]
    taken, late, skipped, _ = past_doses(care, *hours)
    ok(answer(care, taken, 'taken')); ok(answer(care, late, 'taken')); ok(answer(care, skipped, 'skipped'))
    missed_dose_job(care.engine)
    reader, _, _ = join(care.circle, accounts, 'Reader', ['adherence:read'])
    primary, _, _ = join(care.circle, accounts, 'Primary', ['circle:manage', 'privacy:manage', 'adherence:read'], 'primary')

    fields = ('eligible', 'taken', 'on_time', 'skipped', 'missed', 'unconfirmed', 'adherence_percent')
    page = ok(care.client.get(f'{care.url}/analytics/adherence?start={monday}&end={monday + timedelta(days=7)}'))
    digest = ok(care.client.post(f'{care.url}/digests', json=dict(week_start=monday.isoformat())), 201)
    assert {f: page[f] for f in fields} == {f: digest[f] for f in fields}
    assert (page['eligible'], page['taken'], page['adherence_percent']) == (4, 2, '50.0')
    sender = Capture()
    dispatch_digest.run_once(care.engine, sender, utcnow()); dispatch_digest.run_once(care.engine, sender, utcnow())
    assert len(sender.sent) == 3 and all('Taken: 2 (50.0%)' in body and 'Demo Alpha' not in body for _, _, body in sender.sent)

    def exported(client):
        export = ok(client.post(f'{care.url}/privacy/exports', json={}), 201)['id']
        return ok(client.get(f'{care.url}/privacy/exports/{export}/download'))
    full, limited = exported(care.client), exported(primary)
    for data in (full, limited):
        statuses = [d['status'] for d in data['sections']['scheduled_doses'] if d['status'] != 'pending']
        assert sorted(statuses) == ['missed', 'skipped', 'taken', 'taken']
        assert data['sections']['weekly_digests'][0]['taken'] == 2
    assert 'Demo Alpha' in str(full['sections'])
    assert 'Demo Alpha' not in str(limited) and 'prescriptions' in limited['not_included']
    assert reader.post(f'{care.url}/privacy/exports', json={}).status_code == 403


def test_doctor_summary_agrees_with_the_other_features_and_stays_in_scope(care, accounts):
    late, skipped, _ = past_doses(care, 2, 3, 4)
    missed_dose_job(care.engine)
    ok(answer(care, late, 'taken')); ok(answer(care, skipped, 'skipped'))
    revise(care, quantity_per_dose='2')
    symptom = ok(care.client.post(f'{care.url}/symptoms', json=dict(description='Dizzy', severity='mild', occurred_at=utcnow().isoformat())), 201)
    ok(care.client.put(f'{care.url}/symptoms/{symptom["id"]}/association', json=dict(related_item_id=symptom['possible_associations'][0]['item_id'])))
    figures = dashboard(care)
    assert [figures[f] for f in ('eligible', 'taken', 'on_time', 'skipped', 'missed')] == [3, 1, 0, 1, 1]
    adherence = 'Doses due: 3. Taken: 1 (33.3%). Taken on time: 0 (0.0%). Skipped: 1. Missed: 1. Not yet confirmed: 0.'
    assert (figures['adherence_percent'], figures['on_time_percent']) == ('33.3', '0.0')

    tomorrow = utcnow().astimezone(ZoneInfo(care.patient['timezone'])).date() + timedelta(days=1)
    period = dict(period_start=(tomorrow - timedelta(days=7)).isoformat(), period_end=tomorrow.isoformat())  # the dashboard's default
    limited, _, _ = join(care.circle, accounts, 'Limited', ['adherence:read', 'summary:read', 'summary:create'])

    def shared_pdf(client):
        summary = ok(client.post(f'{care.url}/summaries', json=period), 201)
        token = ok(client.post(f'{care.url}/summaries/{summary["id"]}/shares', json={}), 201)['token']
        return re.sub(r"\) Tj .*?\(", ' ', re.sub(r"\) Tj T\* .*?\(", ' ', pdf_text(open_link(token)), flags=re.S), flags=re.S)
    full, narrow = shared_pdf(care.client), shared_pdf(limited)
    for text in (full, narrow):
        assert all(part in text for part in adherence.split('. ')), text
    assert '2 tablet' in full and '1 tablet' not in full  # the revised dose, as on the health card
    assert 'possible link to Demo Alpha' in full and 'not a diagnosis' in full
    assert 'Demo Alpha' not in narrow and 'Dizzy' not in narrow and 'Not included in this summary' in narrow


# ---------------------------------------------------------------- operator commands

def test_missed_dose_command_runs_from_the_backend_folder(care):
    """The documented operator command must start by itself, not only inside pytest."""
    past_doses(care, 1)
    backend = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, '-m', 'scripts.run_missed_dose_jobs'], cwd=backend, env=os.environ,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert 'Missed doses processed: 1' in result.stdout
