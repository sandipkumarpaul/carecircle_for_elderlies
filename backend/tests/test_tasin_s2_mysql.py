"""CC-07 dose reminder and confirmation tests against real MySQL."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select, func
from sqlalchemy.orm import Session

from app.models.adherence import AdherenceRecord
from app.models.doses import DoseEvent
from app.models.identity import AuditEvent, utcnow
from app.schemas.contracts import RecordAdherenceCommand
from app.services.adherence import adherence_service
from tests.test_tanjila_mysql import catalogue, item, check, confirm

pytestmark = pytest.mark.mysql


@pytest.fixture
def due_dose(catalogue, db_engine):
    """Confirm a prescription, then move its first dose so it is due now."""
    c, user, p, meds = catalogue
    assert confirm(c, p, check(c, p, [item(meds['Demo Alpha'])])).status_code == 200
    now = utcnow()
    with Session(db_engine) as db, db.begin():
        event = db.scalars(select(DoseEvent).order_by(DoseEvent.scheduled_at)).first()
        assert event is not None
        event.scheduled_at = now - timedelta(minutes=5)
        event.grace_until = now + timedelta(minutes=25)
        dose_id = event.id
        # Keep only this one dose so the due list is predictable.
        db.execute(delete(DoseEvent).where(DoseEvent.id != dose_id))
    return c, user, p, dose_id


def act(client, patient, dose_id, action, key=None):
    return client.post(f'/api/v1/patients/{patient["id"]}/doses/{dose_id}/adherence',
                       json={'action': action, 'idempotency_key': str(key or uuid4())})


def records(db_engine):
    with Session(db_engine) as db:
        return db.scalar(select(func.count()).select_from(AdherenceRecord))


def move_grace(db_engine, dose_id, grace_until):
    with Session(db_engine) as db, db.begin():
        db.get(DoseEvent, dose_id).grace_until = grace_until


def test_due_reminder_lists_dose_and_taken_removes_it(due_dose, db_engine):
    c, _, p, dose_id = due_dose
    due = c.get(f'/api/v1/patients/{p["id"]}/doses/due').json()['items']
    assert [d['id'] for d in due] == [dose_id]
    assert due[0]['state'] == 'due' and due[0]['can_snooze'] and due[0]['medicine_name'] == 'Demo Alpha'
    response = act(c, p, dose_id, 'taken')
    assert response.status_code == 200, response.text
    assert c.get(f'/api/v1/patients/{p["id"]}/doses/due').json()['items'] == []
    with Session(db_engine) as db:
        assert db.get(DoseEvent, dose_id).status == 'taken'
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action == 'dose.taken')) == 1


def test_skipped_is_recorded_and_dose_cannot_be_confirmed_again(due_dose, db_engine):
    c, _, p, dose_id = due_dose
    assert act(c, p, dose_id, 'skipped').status_code == 200
    assert act(c, p, dose_id, 'taken').status_code == 409
    with Session(db_engine) as db:
        assert db.get(DoseEvent, dose_id).status == 'skipped'
    assert records(db_engine) == 1


def test_snooze_limit_is_two(due_dose, db_engine):
    c, _, p, dose_id = due_dose
    assert act(c, p, dose_id, 'snoozed').status_code == 200
    due = c.get(f'/api/v1/patients/{p["id"]}/doses/due').json()['items'][0]
    assert due['state'] == 'snoozed' and due['snooze_count'] == 1 and due['can_snooze']
    assert act(c, p, dose_id, 'snoozed').status_code == 200
    third = act(c, p, dose_id, 'snoozed')
    assert third.status_code == 409 and 'limit' in third.text.lower()
    with Session(db_engine) as db:
        event = db.get(DoseEvent, dose_id)
        assert event.snooze_count == 2 and event.status == 'pending'
    assert c.get(f'/api/v1/patients/{p["id"]}/doses/due').json()['items'][0]['can_snooze'] is False
    # Snoozing never blocks the real answer.
    assert act(c, p, dose_id, 'taken').status_code == 200
    assert records(db_engine) == 3


def test_snooze_never_runs_past_grace_window(due_dose, db_engine):
    c, _, p, dose_id = due_dose
    grace = utcnow() + timedelta(minutes=3)
    move_grace(db_engine, dose_id, grace)
    assert act(c, p, dose_id, 'snoozed').status_code == 200
    with Session(db_engine) as db:
        assert db.get(DoseEvent, dose_id).snoozed_until <= grace


def test_after_grace_no_snooze_but_late_taken_is_preserved(due_dose, db_engine):
    c, _, p, dose_id = due_dose
    move_grace(db_engine, dose_id, utcnow() - timedelta(minutes=1))
    due = c.get(f'/api/v1/patients/{p["id"]}/doses/due').json()['items'][0]
    assert due['state'] == 'overdue' and due['can_snooze'] is False
    assert act(c, p, dose_id, 'snoozed').status_code == 409
    late = act(c, p, dose_id, 'taken')
    assert late.status_code == 200, late.text
    with Session(db_engine) as db:
        event = db.get(DoseEvent, dose_id)
        record = db.scalar(select(AdherenceRecord))
        assert event.status == 'taken' and record.action == 'taken'
        assert record.occurred_at > event.grace_until


def test_missed_only_after_grace_and_blocks_later_answers(due_dose, db_engine):
    _, user, p, dose_id = due_dose
    def missed(now):
        command = RecordAdherenceCommand(patient_id=p['id'], dose_event_id=dose_id, actor_user_id=None,
                                         action='missed', occurred_at=now, idempotency_key=uuid4())
        with Session(db_engine) as db, db.begin():
            return adherence_service.record(db, command, now)
    with pytest.raises(HTTPException) as early:
        missed(utcnow())
    assert early.value.status_code == 409
    move_grace(db_engine, dose_id, utcnow() - timedelta(minutes=1))
    missed(utcnow())
    with Session(db_engine) as db:
        assert db.get(DoseEvent, dose_id).status == 'missed'


def test_duplicate_confirmation_returns_original_record(due_dose, db_engine):
    c, _, p, dose_id = due_dose
    key = uuid4()
    first = act(c, p, dose_id, 'taken', key)
    again = act(c, p, dose_id, 'taken', key)
    assert first.status_code == again.status_code == 200
    assert first.json()['record_id'] == again.json()['record_id']
    # The same key cannot be reused for a different answer.
    assert act(c, p, dose_id, 'skipped', key).status_code == 409
    assert records(db_engine) == 1


def test_concurrent_retries_create_one_record(due_dose, db_engine):
    c, _, p, dose_id = due_dose
    key = uuid4()
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: act(c, p, dose_id, 'taken', key), range(3)))
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    assert len({r.json()['record_id'] for r in results}) == 1
    assert records(db_engine) == 1


def test_concurrent_different_answers_have_one_winner(due_dose, db_engine):
    c, _, p, dose_id = due_dose
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda action: act(c, p, dose_id, action), ['taken', 'skipped']))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert records(db_engine) == 1


def test_other_users_cannot_see_or_confirm_doses(due_dose, accounts, db_engine):
    _, _, p, dose_id = due_dose
    stranger, _ = accounts('Stranger')
    assert stranger.get(f'/api/v1/patients/{p["id"]}/doses/due').status_code in (403, 404)
    assert act(stranger, p, dose_id, 'taken').status_code in (403, 404)
    assert records(db_engine) == 0
