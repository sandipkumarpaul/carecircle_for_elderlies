"""CC-10 adherence analytics and weekly digest: canonical denominator, digest-once rules and retries (real MySQL)."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from email import message_from_bytes
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import dispatch_digest
from app.models import AdherenceRecord, AuditEvent, DigestDelivery, DigestRun, DoseEvent, Membership, Patient, User
from app.models.identity import AlertPreference
from app.models.medicines import Medicine, PrescriptionItem
from app.schemas.analytics import DigestRequest
from app.services import analytics, digests
from app.services.email import FileOutbox
from tests.test_sandip_mysql import accept, invite
from tests.test_tanjila_mysql import catalogue, check, confirm, item

pytestmark = pytest.mark.mysql
DHAKA = ZoneInfo('Asia/Dhaka')
WEEK = date(2026, 11, 9)                         # a Monday; the week 9-15 November
SEND_AT = datetime(2026, 11, 16, 10, 0, tzinfo=DHAKA).astimezone(timezone.utc)  # Monday 10:00 Dhaka, after 09:00


def at(day, hour=8, minute=0):
    return datetime(2026, 11, day, hour, minute, tzinfo=DHAKA).astimezone(timezone.utc)


# ---------------------------------------------------------------- pure rules (no database)

@pytest.mark.parametrize('part,whole,expected', [(0, 0, None), (0, 4, '0.0'), (4, 4, '100.0'), (1, 3, '33.3'),
                                                  (2, 3, '66.7'), (1, 8, '12.5'), (1, 16, '6.3'), (5, 6, '83.3')])
def test_percent_is_one_decimal_half_up_and_none_for_zero_denominator(part, whole, expected):
    assert analytics.percent(part, whole) == expected


def test_digest_week_is_the_last_completed_week_after_monday_nine():
    dhaka = ZoneInfo('Asia/Dhaka')
    before = datetime(2026, 11, 16, 8, 59, tzinfo=dhaka).astimezone(timezone.utc)
    after = datetime(2026, 11, 16, 9, 0, tzinfo=dhaka).astimezone(timezone.utc)
    sunday = datetime(2026, 11, 15, 23, 59, tzinfo=dhaka).astimezone(timezone.utc)
    assert digests.latest_due_week(before, dhaka) == date(2026, 11, 2)
    assert digests.latest_due_week(after, dhaka) == date(2026, 11, 9)
    assert digests.latest_due_week(sunday, dhaka) == date(2026, 11, 2)


def test_week_length_follows_the_patients_daylight_saving_change():
    zone = ZoneInfo('America/New_York')
    start, end = digests.week_bounds(date(2026, 3, 2), zone)  # clocks go forward on 8 March
    assert (end - start) == timedelta(hours=167)
    start, end = digests.week_bounds(date(2026, 10, 26), zone)  # clocks go back on 1 November
    assert (end - start) == timedelta(hours=169)


def test_digest_request_rejects_unknown_fields():
    DigestRequest(week_start='2026-11-09')
    with pytest.raises(ValidationError):
        DigestRequest(week_start='2026-11-09', recipients=['x@example.com'])


# ---------------------------------------------------------------- helpers

def path(patient):
    return f'/api/v1/patients/{patient["id"]}'


@pytest.fixture
def world(catalogue, db_engine):
    """A patient with two confirmed medicines whose generated doses are removed, so each test seeds its own."""
    client, user, patient, meds = catalogue
    review = check(client, patient, [item(meds['Demo Alpha']), {**item(meds['Demo Beta']), 'times_local': ['20:00']}])
    assert confirm(client, patient, review).status_code == 200
    with Session(db_engine) as db, db.begin():
        items = {db.get(Medicine, i.medicine_id).brand_name: i.id for i in db.scalars(select(PrescriptionItem))}
        db.query(DoseEvent).delete()
    return SimpleNamespace(client=client, user=user, patient=patient, alpha=items['Demo Alpha'], beta=items['Demo Beta'], engine=db_engine)


def add_dose(world, when, status, taken_after=None, grace=30, item_id=None):
    """One dose. taken_after: minutes after the scheduled time that 'taken' was recorded (None = no action)."""
    with Session(world.engine) as db, db.begin():
        event = DoseEvent(patient_id=world.patient['id'], prescription_item_id=item_id or world.alpha, scheduled_at=when,
                          quantity=Decimal('1'), unit='tablet', status=status, grace_until=when + timedelta(minutes=grace))
        db.add(event)
        db.flush()
        action = {'taken': 'taken', 'skipped': 'skipped', 'missed': 'missed'}.get(status)
        if action:
            stamp = when + timedelta(minutes=taken_after if taken_after is not None else 5)
            db.add(AdherenceRecord(patient_id=event.patient_id, dose_event_id=event.id, action=action,
                                   actor_user_id=None if action == 'missed' else world.user['id'],
                                   occurred_at=stamp, idempotency_key=str(uuid4())))
        return event.id


def seed_week(world):
    """The reference week: 5 eligible doses (2 taken, 1 of them on time; 1 skipped, 1 missed, 1 unconfirmed) + 1 cancelled."""
    add_dose(world, at(9), 'taken', taken_after=10)      # on time
    add_dose(world, at(10), 'taken', taken_after=90)     # taken late (after the 30 minute window)
    add_dose(world, at(11), 'skipped')
    add_dose(world, at(12), 'missed', taken_after=31)
    add_dose(world, at(13), 'pending')                   # nobody answered and the worker has not marked it missed
    add_dose(world, at(14), 'cancelled')                 # prescription revised: not part of the denominator
    # The week before: two doses, both taken on time.
    add_dose(world, at(2), 'taken', taken_after=1)
    add_dose(world, at(3), 'taken', taken_after=2)


def join(world, accounts, name, scopes):
    """Invite a new synthetic account to the care circle with the given scopes; returns (client, user)."""
    member, user = accounts(name)
    with Session(world.engine) as db:
        address = db.get(User, user['id']).email_normalized
    token, _ = invite((world.client, world.user, world.patient), address, scopes)
    assert accept(member, token).status_code == 200
    return member, user


def totals(world, start, end, as_of):
    with Session(world.engine) as db:
        return analytics.totals(db, world.patient['id'], start, end, as_of)


# ---------------------------------------------------------------- canonical denominator

def test_zero_eligible_returns_none_not_zero_percent(world):
    week = digests.week_bounds(WEEK, DHAKA)
    result = totals(world, *week, SEND_AT)
    assert result['eligible'] == 0 and result['adherence_percent'] is None and result['on_time_percent'] is None
    add_dose(world, at(14), 'cancelled')                                       # only cancelled doses
    add_dose(world, SEND_AT + timedelta(days=1), 'pending')                    # future dose, outside the period too
    assert totals(world, *week, SEND_AT)['adherence_percent'] is None


def test_cancelled_skipped_missed_late_taken_and_unmatured_doses(world):
    seed_week(world)
    add_dose(world, at(15, 23, 50), 'pending')   # grace ends Monday 00:20, still before SEND_AT, so it counts
    result = totals(world, *digests.week_bounds(WEEK, DHAKA), SEND_AT)
    assert {k: result[k] for k in analytics.COUNTS} == dict(eligible=6, taken=2, on_time=1, skipped=1, missed=1, unconfirmed=2)
    assert result['adherence_percent'] == '33.3' and result['on_time_percent'] == '16.7'


def test_a_dose_whose_grace_has_not_ended_is_not_eligible_until_it_has(world):
    event_time = at(15, 12)
    add_dose(world, event_time, 'pending')
    week = digests.week_bounds(WEEK, DHAKA)
    grace_end = event_time + timedelta(minutes=30)
    assert totals(world, *week, grace_end - timedelta(seconds=1))['eligible'] == 0
    assert totals(world, *week, grace_end)['eligible'] == 1            # grace_until == as_of is included


def test_period_is_start_inclusive_and_end_exclusive_on_scheduled_time(world):
    start, end = digests.week_bounds(WEEK, DHAKA)
    add_dose(world, start, 'taken')                                    # exactly at the start: in
    add_dose(world, end, 'taken')                                      # exactly at the end: out
    add_dose(world, start - timedelta(seconds=1), 'taken')             # just before: out
    assert totals(world, start, end, SEND_AT + timedelta(days=2))['eligible'] == 1


def test_late_confirmation_changes_current_adherence(world):
    event_id = add_dose(world, at(13), 'pending')
    week = digests.week_bounds(WEEK, DHAKA)
    assert totals(world, *week, SEND_AT)['taken'] == 0
    with Session(world.engine) as db, db.begin():
        db.get(DoseEvent, event_id).status = 'taken'
        db.add(AdherenceRecord(patient_id=world.patient['id'], dose_event_id=event_id, action='taken',
                               actor_user_id=world.user['id'], occurred_at=at(13, 12), idempotency_key=str(uuid4())))
    late = totals(world, *week, SEND_AT)
    assert (late['eligible'], late['taken'], late['on_time']) == (1, 1, 0) and late['adherence_percent'] == '100.0'


def test_as_needed_items_are_excluded(world):
    add_dose(world, at(9), 'taken')
    add_dose(world, at(10), 'taken', item_id=world.beta)
    with Session(world.engine) as db, db.begin():
        db.execute(update(PrescriptionItem).where(PrescriptionItem.id == world.beta).values(schedule_kind='as_needed'))
    assert totals(world, *digests.week_bounds(WEEK, DHAKA), SEND_AT)['eligible'] == 1


def test_other_patients_doses_never_count(world, accounts, db_engine):
    other_client, _ = accounts('Other')
    other = other_client.post('/api/v1/patients', json=dict(display_name='Other Person', timezone='Asia/Dhaka', kind='self',
                              consent=True, consent_basis='I consent to this synthetic test profile.')).json()
    add_dose(world, at(9), 'taken')
    with Session(db_engine) as db:
        assert analytics.totals(db, other['id'], *digests.week_bounds(WEEK, DHAKA), SEND_AT)['eligible'] == 0


def test_summary_has_local_days_per_medicine_and_matches_totals(world):
    seed_week(world)
    add_dose(world, at(10, 20), 'taken', item_id=world.beta)           # a second medicine on Tuesday evening
    start, end = digests.week_bounds(WEEK, DHAKA)
    with Session(world.engine) as db:
        patient = db.get(Patient, world.patient['id'])
        full = analytics.summary(db, patient, start, end, SEND_AT, True)
        hidden = analytics.summary(db, patient, start, end, SEND_AT, False)
    assert full['eligible'] == totals(world, start, end, SEND_AT)['eligible'] == 6
    assert [d['date'] for d in full['by_day']] == [(WEEK + timedelta(days=i)).isoformat() for i in range(7)]
    assert full['by_day'][5]['adherence_percent'] is None and full['by_day'][5]['eligible'] == 0   # cancelled day
    assert full['by_day'][6]['eligible'] == 0                                                      # nothing scheduled
    assert full['by_day'][1]['eligible'] == 2 and full['by_day'][1]['taken'] == 2                  # late + evening dose
    for key in ('eligible', 'taken', 'on_time', 'skipped', 'missed', 'unconfirmed'):
        assert sum(d[key] for d in full['by_day']) == full[key] == sum(m[key] for m in full['by_medicine'])
    assert {m['name'] for m in full['by_medicine']} == {'Demo Alpha', 'Demo Beta'}
    assert hidden['by_medicine'] is None


def test_days_follow_the_patients_timezone_not_utc(world):
    add_dose(world, datetime(2026, 11, 10, 20, 0, tzinfo=timezone.utc), 'taken')   # 02:00 on the 11th in Dhaka
    with Session(world.engine) as db:
        patient = db.get(Patient, world.patient['id'])
        result = analytics.summary(db, patient, *digests.week_bounds(WEEK, DHAKA), SEND_AT, False)
    assert [d['eligible'] for d in result['by_day']] == [0, 0, 1, 0, 0, 0, 0]


# ---------------------------------------------------------------- analytics endpoint

def recent_doses(world):
    now = datetime.now(timezone.utc)
    add_dose(world, now - timedelta(hours=3), 'taken', taken_after=5)
    add_dose(world, now - timedelta(hours=2), 'skipped')
    add_dose(world, now + timedelta(hours=5), 'pending')                # not due yet


def test_endpoint_default_period_and_response_shape(world):
    recent_doses(world)
    body = world.client.get(f'{path(world.patient)}/analytics/adherence').json()
    assert (body['eligible'], body['taken'], body['skipped']) == (2, 1, 1) and body['adherence_percent'] == '50.0'
    assert len(body['by_day']) == 7 and body['timezone'] == 'Asia/Dhaka'
    assert [m['name'] for m in body['by_medicine']] == ['Demo Alpha']


def test_endpoint_with_nothing_due_says_null(world):
    body = world.client.get(f'{path(world.patient)}/analytics/adherence').json()
    assert body['eligible'] == 0 and body['adherence_percent'] is None and body['on_time_percent'] is None


def test_endpoint_matches_service_for_explicit_period(world):
    seed_week(world)
    start, end = digests.week_bounds(WEEK, DHAKA)
    body = world.client.get(f'{path(world.patient)}/analytics/adherence', params=dict(start='2026-11-09', end='2026-11-16')).json()
    expected = totals(world, start, end, datetime.now(timezone.utc))
    assert {k: body[k] for k in expected} == expected


@pytest.mark.parametrize('params', [dict(start='2026-11-09'), dict(end='2026-11-16'),
                                    dict(start='2026-11-16', end='2026-11-09'), dict(start='2026-11-09', end='2026-11-09'),
                                    dict(start='2026-01-01', end='2026-11-16'), dict(start='2026-11-09', end='2099-01-01'),
                                    dict(start='not-a-date', end='2026-11-16')])
def test_endpoint_rejects_bad_periods(world, params):
    assert world.client.get(f'{path(world.patient)}/analytics/adherence', params=params).status_code == 422


def test_endpoint_scopes(world, accounts):
    recent_doses(world)
    url = f'{path(world.patient)}/analytics/adherence'
    outsider, _ = accounts('Outsider')
    assert outsider.get(url).status_code == 404
    for email, scopes, expected, names in [('nobody', ['vitals:read'], 403, None), ('doses', ['adherence:read'], 200, False),
                                           ('both', ['adherence:read', 'medicines:read'], 200, True)]:
        member, _ = join(world, accounts, email, scopes)
        response = member.get(url)
        assert response.status_code == expected
        if expected == 200:
            assert (response.json()['by_medicine'] is not None) is names
    assert world.client.get(f'/api/v1/patients/{uuid4()}/analytics/adherence').status_code == 404


# ---------------------------------------------------------------- digest creation and the once-per-period rules

def post_digest(world, client=None, week='2026-11-09'):
    return (client or world.client).post(f'{path(world.patient)}/digests', json=dict(week_start=week) if week else {})


def runs(world):
    with Session(world.engine) as db:
        return db.scalars(select(DigestRun)).all(), db.scalars(select(DigestDelivery)).all()


def test_digest_matches_dashboard_numbers_and_is_created_once(world):
    seed_week(world)
    first = post_digest(world)
    assert first.status_code == 201, first.text
    again = post_digest(world)
    assert again.status_code == 200 and again.json()['id'] == first.json()['id']
    body = first.json()
    dash = world.client.get(f'{path(world.patient)}/analytics/adherence', params=dict(start='2026-11-09', end='2026-11-16')).json()
    for key in ('eligible', 'taken', 'on_time', 'skipped', 'missed', 'unconfirmed', 'adherence_percent', 'on_time_percent'):
        assert body[key] == dash[key], key
    assert (body['eligible'], body['adherence_percent'], body['previous_adherence_percent']) == (5, '40.0', '100.0')
    assert (body['week_start'], body['week_end'], body['status']) == ('2026-11-09', '2026-11-15', 'generated')
    run_rows, delivery_rows = runs(world)
    assert len(run_rows) == 1 and len(delivery_rows) == 1 and delivery_rows[0].recipient_user_id == world.user['id']


def test_digest_numbers_are_frozen_after_generation(world):
    event_id = add_dose(world, at(13), 'pending')
    assert post_digest(world).json()['taken'] == 0
    with Session(world.engine) as db, db.begin():                      # a late confirmation arrives afterwards
        db.get(DoseEvent, event_id).status = 'taken'
        db.add(AdherenceRecord(patient_id=world.patient['id'], dose_event_id=event_id, action='taken',
                               actor_user_id=world.user['id'], occurred_at=at(13, 12), idempotency_key=str(uuid4())))
    dash = world.client.get(f'{path(world.patient)}/analytics/adherence', params=dict(start='2026-11-09', end='2026-11-16')).json()
    stored = world.client.get(f'{path(world.patient)}/digests').json()['items'][0]
    assert dash['taken'] == 1 and stored['taken'] == 0                 # the dashboard is current, the digest is a snapshot


def test_week_with_nothing_due_creates_a_run_but_emails_nobody(world):
    add_dose(world, at(14), 'cancelled')
    body = post_digest(world).json()
    assert body['status'] == 'no_doses' and body['eligible'] == 0 and body['adherence_percent'] is None
    assert runs(world)[1] == []


@pytest.mark.parametrize('week,code', [('2026-11-10', 422), ('2099-01-05', 409)])
def test_only_finished_mondays_are_accepted(world, week, code):
    assert post_digest(world, week=week).status_code == code


def test_default_week_is_the_last_completed_week(world):
    today = datetime.now(DHAKA).date()
    monday = today - timedelta(days=today.weekday() + 7)
    add_dose(world, datetime(monday.year, monday.month, monday.day, 8, tzinfo=DHAKA).astimezone(timezone.utc), 'taken')
    response = post_digest(world, week=None)
    assert response.status_code == 201 and response.json()['week_start'] == monday.isoformat()
    assert response.json()['eligible'] == 1


def test_digest_recipients_are_only_members_who_may_read_adherence(world, accounts):
    seed_week(world)
    for name, scopes in [('reader', ['adherence:read']), ('writer', ['adherence:write']), ('vitals', ['vitals:read']), ('plain', [])]:
        join(world, accounts, name, scopes)
    assert post_digest(world).status_code == 201
    with Session(world.engine) as db:
        names = {db.get(User, d.recipient_user_id).display_name for d in db.scalars(select(DigestDelivery))}
    assert names == {'Patient', 'reader', 'writer'}


def test_creating_a_digest_needs_circle_management(world, accounts):
    seed_week(world)
    member, user = join(world, accounts, 'reader', ['adherence:read'])
    assert post_digest(world, client=member).status_code == 403
    outsider, _ = accounts('outsider')
    assert post_digest(world, client=outsider).status_code == 404
    assert runs(world)[0] == []


def test_listing_shows_my_delivery_to_everyone_and_all_deliveries_only_to_managers(world, accounts):
    seed_week(world)
    member, user = join(world, accounts, 'reader', ['adherence:read'])
    post_digest(world)
    manager = world.client.get(f'{path(world.patient)}/digests').json()
    reader = member.get(f'{path(world.patient)}/digests').json()
    assert manager['total'] == reader['total'] == 1
    assert sorted(d['name'] for d in manager['items'][0]['deliveries']) == ['Patient', 'reader']
    assert 'deliveries' not in reader['items'][0] and reader['items'][0]['my_delivery']['status'] == 'pending'
    assert reader['items'][0]['delivery_counts']['pending'] == 2


def test_generation_is_audited(world):
    seed_week(world)
    post_digest(world)
    with Session(world.engine) as db:
        event = db.scalar(select(AuditEvent).where(AuditEvent.action == 'digest.generated'))
    assert event.actor_user_id == world.user['id'] and event.resource_type == 'digest_runs'


# ---------------------------------------------------------------- sending, retry tracking, access recheck

class Flaky:
    """A mail sender that fails the first `failures` calls, then works. Records what it sent."""
    def __init__(self, failures=0):
        self.failures, self.sent = failures, []

    def send(self, to, subject, body):
        if self.failures:
            self.failures -= 1
            raise ConnectionError('mail server unreachable')
        self.sent.append((to, subject, body))


def dispatch(world, sender, now):
    with Session(world.engine) as db, db.begin():
        from app.services.circle import locked_patient
        locked_patient(db, world.patient['id'])
        return digests.dispatch_patient(db, world.patient['id'], now, sender)


def delivery(world):
    with Session(world.engine) as db:
        return db.scalar(select(DigestDelivery))


def test_email_goes_out_once_with_the_same_numbers_and_no_medicine_names(world, tmp_path):
    seed_week(world)
    post_digest(world)
    outbox = FileOutbox(tmp_path, 'carecircle@example.test')
    now = datetime.now(timezone.utc)
    assert dispatch(world, outbox, now) == 1
    assert dispatch(world, outbox, now + timedelta(minutes=1)) == 0           # a second pass sends nothing new
    files = list(tmp_path.glob('*.eml'))
    assert len(files) == 1
    mail = message_from_bytes(files[0].read_bytes())
    body = mail.get_payload(decode=True).decode()
    assert mail['Subject'] == 'CareCircle weekly adherence digest' and 'Synthetic Patient' not in mail['Subject']
    assert 'Doses due: 5' in body and 'Taken: 2 (40.0%)' in body and 'Taken on time: 1 (20.0%)' in body
    assert 'Skipped: 1' in body and 'Missed or not confirmed: 2' in body and '-60.0 percentage points' in body
    assert 'Demo Alpha' not in body and 'Demo compound' not in body and 'not medical advice' in body
    row = delivery(world)
    assert row.status == 'sent' and row.attempts == 1 and row.sent_at is not None


def test_failed_sends_are_retried_after_1_5_and_15_minutes_then_marked_failed(world):
    seed_week(world)
    post_digest(world)
    sender, now = Flaky(failures=99), datetime.now(timezone.utc)
    for wait in (1, 5, 15):
        assert dispatch(world, sender, now) == 0
        row = delivery(world)
        assert row.status == 'pending' and row.last_error == 'ConnectionError'
        assert row.due_at == now + timedelta(minutes=wait)
        assert dispatch(world, sender, now + timedelta(minutes=wait) - timedelta(seconds=1)) == 0   # not yet due
        assert delivery(world).attempts == row.attempts
        now = now + timedelta(minutes=wait)
    assert dispatch(world, sender, now) == 0
    row = delivery(world)
    assert row.status == 'failed' and row.attempts == 4
    assert dispatch(world, Flaky(), now + timedelta(hours=1)) == 0                  # failed rows are not retried forever
    shown = world.client.get(f'{path(world.patient)}/digests').json()['items'][0]
    assert shown['deliveries'][0]['status'] == 'failed' and shown['deliveries'][0]['attempts'] == 4
    assert shown['delivery_counts']['failed'] == 1


def test_a_retry_that_succeeds_marks_the_delivery_sent(world):
    seed_week(world)
    post_digest(world)
    sender, now = Flaky(failures=1), datetime.now(timezone.utc)
    assert dispatch(world, sender, now) == 0
    assert dispatch(world, sender, now + timedelta(minutes=1)) == 1
    row = delivery(world)
    assert (row.status, row.attempts, row.last_error) == ('sent', 2, None) and len(sender.sent) == 1


def test_revoked_member_gets_nothing(world, accounts):
    seed_week(world)
    member, user = join(world, accounts, 'reader', ['adherence:read'])
    post_digest(world)
    with Session(world.engine) as db, db.begin():
        db.execute(update(Membership).where(Membership.user_id == user['id']).values(revoked_at=datetime.now(timezone.utc)))
    sender = Flaky()
    assert dispatch(world, sender, datetime.now(timezone.utc)) == 1
    with Session(world.engine) as db:
        owner_email = db.get(User, world.user['id']).email_normalized
    assert [to for to, *_ in sender.sent] == [owner_email]
    with Session(world.engine) as db:
        states = sorted(d.status for d in db.scalars(select(DigestDelivery)))
    assert states == ['cancelled', 'sent']


def test_quiet_hours_defer_the_email_until_they_end(world):
    seed_week(world)
    post_digest(world)
    now = datetime(2026, 11, 20, 3, 0, tzinfo=timezone.utc)                      # 09:00 in Dhaka
    with Session(world.engine) as db, db.begin():
        db.add(AlertPreference(patient_id=world.patient['id'], user_id=world.user['id'], timezone='Asia/Dhaka',
                               quiet_start='22:00', quiet_end='10:00'))
        db.execute(update(DigestDelivery).values(due_at=now - timedelta(minutes=1)))
    sender = Flaky()
    assert dispatch(world, sender, now) == 0 and sender.sent == []
    assert delivery(world).due_at == datetime(2026, 11, 20, 4, 0, tzinfo=timezone.utc)   # 10:00 Dhaka
    assert dispatch(world, sender, datetime(2026, 11, 20, 4, 1, tzinfo=timezone.utc)) == 1


# ---------------------------------------------------------------- scheduled worker

def test_worker_creates_each_weeks_digest_once_and_sends_it_once(world, tmp_path):
    seed_week(world)
    outbox = FileOutbox(tmp_path, 'carecircle@example.test')
    nine = SEND_AT - timedelta(hours=1)                                         # Monday 09:00 Dhaka
    # At 08:59 the digest for 9-15 Nov is not due yet; the latest due week is the one before it (2-8 Nov).
    assert dispatch_digest.run_once(world.engine, outbox, nine - timedelta(minutes=1)) == (1, 1)
    assert dispatch_digest.run_once(world.engine, outbox, nine) == (1, 1)       # 09:00: now 9-15 Nov is due
    assert dispatch_digest.run_once(world.engine, outbox, SEND_AT) == (0, 0)
    assert dispatch_digest.run_once(world.engine, outbox, SEND_AT + timedelta(days=2)) == (0, 0)
    with Session(world.engine) as db:
        assert sorted(db.scalars(select(DigestRun.week_start))) == [date(2026, 11, 2), date(2026, 11, 9)]
    assert len(list(tmp_path.glob('*.eml'))) == 2
    assert post_digest(world).status_code == 200                                # the manual button finds the scheduled run


def test_worker_catches_up_after_downtime_with_only_the_latest_week(world, tmp_path):
    seed_week(world)
    later = SEND_AT + timedelta(days=21)
    outbox = FileOutbox(tmp_path, 'carecircle@example.test')
    assert dispatch_digest.run_once(world.engine, outbox, later)[0] == 1
    with Session(world.engine) as db:
        assert db.scalar(select(DigestRun.week_start)) == date(2026, 11, 30)


def test_two_workers_at_once_still_create_one_digest_and_one_email_each(world, tmp_path):
    seed_week(world)
    sender = Flaky()
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: dispatch_digest.run_once(world.engine, sender, SEND_AT), range(4)))
    run_rows, delivery_rows = runs(world)
    assert len(run_rows) == 1 and len(delivery_rows) == 1 and len(sender.sent) == 1
    assert sum(created for created, _ in results) == 1 and sum(sent for _, sent in results) == 1


def test_patients_without_a_schedule_get_no_digest(world):
    assert dispatch_digest.run_once(world.engine, Flaky(), SEND_AT) == (0, 0)
    assert runs(world) == ([], [])
