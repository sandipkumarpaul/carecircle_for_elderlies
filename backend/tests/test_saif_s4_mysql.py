"""CC-09 adherence risk and CC-15 doctor summary / share links (real MySQL; synthetic data only)"""
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app import dispatch_risk
from app.main import app
from app.ml import features, model as ml, synthetic
from app.models import (Alert, User, AuditEvent, Membership, RiskPrediction, ShareAccessLog, ShareLink, SummarySnapshot)
from app.models.identity import utcnow
from app.services import analytics
from app.models.medicines import PrescriptionItem
from tests.test_saif_mysql import log
from tests.test_saif_s3_mysql import add_dose, join, world  # noqa: F401  (world is a fixture)
from tests.test_tanjila_mysql import catalogue  # noqa: F401
from tests.test_sandip_mysql import accept, invite
from tests.test_tanjila_s3_mysql import iso, record

pytestmark = pytest.mark.mysql
DHAKA = ZoneInfo('Asia/Dhaka')
ALL = ['adherence:read', 'medicines:read', 'vitals:read', 'symptoms:read', 'summary:read', 'summary:create', 'alerts:read']


def path(patient):
    return f'/api/v1/patients/{patient["id"]}'



def dose(day_offset, hour, answered_after=None, base=datetime(2026, 3, 1, tzinfo=timezone.utc)):
    s = base + timedelta(days=day_offset, hours=hour)
    return features.PastDose(s, s + timedelta(minutes=30), None if answered_after is None else s + timedelta(minutes=answered_after))


CUT = datetime(2026, 3, 10, 7, tzinfo=timezone.utc)
HISTORY = [dose(d, h, 5) for d in range(2, 9) for h in (2, 14)]
TARGET = datetime(2026, 3, 10, 8, tzinfo=timezone.utc)


def test_features_ignore_everything_after_the_cutoff():
    base = features.compute(HISTORY, TARGET, DHAKA, CUT)
    future = [dose(9, 20, None), dose(10, 0, 1), features.PastDose(CUT - timedelta(minutes=10), CUT + timedelta(minutes=20), None)]
    assert features.compute(HISTORY + future, TARGET, DHAKA, CUT) == base


def test_an_answer_recorded_after_the_cutoff_counts_as_not_taken():
    old = dose(8, 2, None)
    late = features.PastDose(old.scheduled_at, old.grace_until, CUT + timedelta(hours=3))
    assert features.compute(HISTORY[:-1] + [late], TARGET, DHAKA, CUT) == features.compute(HISTORY[:-1] + [old], TARGET, DHAKA, CUT)


def test_too_little_history_gives_no_features_not_a_guess():
    assert features.compute(HISTORY[:4], TARGET, DHAKA, CUT) is None
    assert features.compute(HISTORY[:5], TARGET, DHAKA, CUT) is not None


def test_miss_streak_and_adherence_respond_to_recent_misses():
    bad = HISTORY[:-3] + [dose(8, 2), dose(8, 14), dose(9, 2)]
    good, worse = features.compute(HISTORY, TARGET, DHAKA, CUT), features.compute(bad, TARGET, DHAKA, CUT)
    assert good['miss_streak'] == 0 and worse['miss_streak'] == 3 and worse['adherence_7d'] < good['adherence_7d']


def test_auc_known_values():
    assert ml.auc([0.1, 0.2, 0.8, 0.9], [0, 0, 1, 1]) == 1.0
    assert ml.auc([0.9, 0.8, 0.2, 0.1], [0, 0, 1, 1]) == 0.0
    assert ml.auc([0.5, 0.5], [0, 1]) == 0.5 and ml.auc([0.1, 0.2], [0, 0]) is None



def test_synthetic_data_depends_only_on_the_seed():
    a = list(synthetic.simulate(7, 5, 30))
    assert a == list(synthetic.simulate(7, 5, 30)) and a != list(synthetic.simulate(8, 5, 30))


SMALL = dict(patients=20, days=40, iterations=40)


def test_training_is_reproducible_time_split_and_labelled_synthetic():
    first, second = ml.train(SMALL), ml.train(SMALL)
    assert first == second
    assert first['synthetic'] is True and 'synthetic' in first['trained_on'] and first['split']['kind'] == 'time'
    assert first['split']['train_examples'] > 0 and first['split']['test_examples'] > 0
    assert first['config']['seed'] == 470


def test_saved_model_is_the_recorded_seed_run_and_beats_the_baseline():
    saved = ml.load()
    assert saved and saved['version'] == ml.VERSION and saved['synthetic'] is True and saved['threshold'] == 0.70
    again = ml.train(saved['config'])
    assert again['weights'] == saved['weights'] and again['evaluation'] == saved['evaluation']
    test = saved['evaluation']['test']
    assert test['brier'] < test['baseline_brier'] and test['auc'] > 0.55
    assert saved['split']['train_before'] > synthetic.START.isoformat()


def test_scores_are_bounded_and_a_missing_or_bad_file_means_unavailable(tmp_path):
    saved = ml.load()
    for extreme in (-1e6, 1e6):
        w = json.loads(json.dumps(saved['weights']))
        w['bias'] = extreme
        assert 0 < ml.score(dict(saved, weights=w), {k: 0.5 for k in features.FEATURES}) < 1
    assert ml.load(tmp_path / 'missing.json') is None
    (tmp_path / 'bad.json').write_text('{not json')
    (tmp_path / 'real.json').write_text(json.dumps(dict(saved, synthetic=False)))
    assert ml.load(tmp_path / 'bad.json') is None and ml.load(tmp_path / 'real.json') is None



def history(world, now, misses=True, count=8):
    """`count` matured doses before now: all missed (or all taken on time)"""
    for k in range(count):
        when = now - timedelta(hours=7 * (k + 2))
        add_dose(world, when, 'missed' if misses else 'taken', taken_after=None if misses else 3)


def upcoming(world, now, minutes=40, item_id=None):
    return add_dose(world, now + timedelta(minutes=minutes), 'pending', item_id=item_id)


def stub(bias):
    saved = ml.load()
    w = json.loads(json.dumps(saved['weights']))
    w['bias'] = bias
    return dict(saved, weights=w)


def rows(engine, model=RiskPrediction):
    with Session(engine) as db:
        return list(db.scalars(select(model)))


def alerts(engine):
    with Session(engine) as db:
        return list(db.scalars(select(Alert).where(Alert.type == 'adherence_risk')))


def test_worker_stores_one_bounded_versioned_score_per_dose_and_is_idempotent(world):
    now = utcnow()
    history(world, now)
    dose_id = upcoming(world, now)
    assert dispatch_risk.run_once(world.engine, now)[0] == 1
    assert dispatch_risk.run_once(world.engine, now + timedelta(minutes=1))[0] == 0
    [row] = rows(world.engine)
    assert row.dose_event_id == dose_id and row.model_version == ml.VERSION and 0 <= row.score <= 1
    assert row.inputs_cutoff_at == now and row.inputs['miss_streak'] == 5


def test_no_prediction_without_enough_history(world):
    now = utcnow()
    history(world, now, count=3)
    upcoming(world, now)
    assert dispatch_risk.run_once(world.engine, now) == (0, 0) and rows(world.engine) == []


def test_no_model_means_unavailable_and_nothing_is_invented(world, monkeypatch, tmp_path):
    now = utcnow()
    history(world, now)
    upcoming(world, now)
    monkeypatch.setattr(ml, 'ARTIFACT', tmp_path / 'none.json')
    assert dispatch_risk.run_once(world.engine, now) == (0, 0) and rows(world.engine) == [] and alerts(world.engine) == []
    body = world.client.get(f'{path(world.patient)}/risk').json()
    assert body['model']['available'] is False and 'unavailable' in body['model']['message'] and body['items'] == []


def test_get_risk_only_reads_stored_scores(world):
    now = utcnow()
    history(world, now)
    upcoming(world, now)
    before = world.client.get(f'{path(world.patient)}/risk').json()
    assert before['model']['available'] and before['model']['synthetic'] and before['items'] == []
    assert rows(world.engine) == []
    dispatch_risk.run_once(world.engine, now)
    after = world.client.get(f'{path(world.patient)}/risk').json()
    [item] = after['items']
    assert item['model_version'] == ml.VERSION and 0 <= float(item['score']) <= 1 and item['medicine_name'] == 'Demo Alpha'
    assert 'synthetic' in after['model']['disclaimer'].lower() and after['model']['evaluation']['auc']


def test_high_score_raises_one_flag_fifteen_minutes_before_and_not_a_second_reminder(world):
    now = utcnow()
    history(world, now)
    dose_id = upcoming(world, now, minutes=40)
    high = stub(10)
    assert dispatch_risk.run_once(world.engine, now, high) == (1, 0)
    assert dispatch_risk.run_once(world.engine, now + timedelta(minutes=24), high) == (0, 0)
    assert alerts(world.engine) == []
    assert dispatch_risk.run_once(world.engine, now + timedelta(minutes=26), high) == (0, 1)
    assert dispatch_risk.run_once(world.engine, now + timedelta(minutes=27), high) == (0, 0)
    [alert] = alerts(world.engine)
    assert alert.source_type == 'risk_prediction' and alert.dedupe_key == f'adherence-risk:{dose_id}'
    [row] = rows(world.engine)
    assert row.flagged_at is not None and alert.source_id == row.id
    with Session(world.engine) as db:
        assert db.scalar(select(func.count()).select_from(Alert).where(Alert.type == 'missed_dose')) == 0
    feed = world.client.get(f'{path(world.patient)}/alerts').json()
    assert [a['type'] for a in feed['items']] == ['adherence_risk']


def test_low_score_late_run_and_answered_doses_are_not_flagged(world):
    now = utcnow()
    history(world, now)
    upcoming(world, now, minutes=40)
    dispatch_risk.run_once(world.engine, now, stub(-10))
    dispatch_risk.run_once(world.engine, now + timedelta(minutes=30), stub(-10))
    assert alerts(world.engine) == []
    other = upcoming(world, now, minutes=45)
    dispatch_risk.run_once(world.engine, now, stub(10))
    dispatch_risk.run_once(world.engine, now + timedelta(minutes=46), stub(10))
    assert alerts(world.engine) == []


def test_score_range_is_enforced_by_the_database(world):
    now = utcnow()
    history(world, now)
    dose_id = upcoming(world, now)
    with pytest.raises((IntegrityError, OperationalError)), Session(world.engine) as db, db.begin():
        db.add(RiskPrediction(patient_id=world.patient['id'], dose_event_id=dose_id, model_version='x', score=1.5,
                              predicted_at=now, inputs_cutoff_at=now, inputs={}))


def test_past_doses_never_include_answers_recorded_after_the_cutoff(world):
    now = utcnow()
    when = now - timedelta(hours=5)
    event = add_dose(world, when, 'taken', taken_after=400)
    from app.services import risk
    with Session(world.engine) as db:
        [past] = risk.past_doses(db, world.patient['id'], now)
        assert past.answered_at is None
        [later] = risk.past_doses(db, world.patient['id'], now + timedelta(hours=3))
        assert later.answered_at is not None


def test_risk_route_permissions_and_medicine_names(world, accounts):
    now = utcnow()
    history(world, now)
    upcoming(world, now)
    dispatch_risk.run_once(world.engine, now)
    nurse, _ = join(world, accounts, 'Nurse', ['adherence:read'])
    assert nurse.get(f'{path(world.patient)}/risk').json()['items'][0]['medicine_name'] is None
    nobody, _ = join(world, accounts, 'Nobody', ['vitals:read'])
    assert nobody.get(f'{path(world.patient)}/risk').status_code == 403
    assert accounts('Outsider')[0].get(f'{path(world.patient)}/risk').status_code == 404
    assert world.client.post(f'{path(world.patient)}/risk', json={}).status_code in (404, 405)



def seed_records(world):
    now = utcnow()
    add_dose(world, now - timedelta(days=2), 'taken', taken_after=5)
    add_dose(world, now - timedelta(days=1), 'missed')
    assert log(world.client, world.patient, 'sugar', '7.1', unit='mmol/L', hours_ago=30).status_code == 201
    assert record(world.client, world.patient, description='Dizziness after breakfast').status_code == 201


def make(client, patient, **body):
    return client.post(f'{path(patient)}/summaries', json=body)


def share(client, patient, summary, **body):
    return client.post(f'{path(patient)}/summaries/{summary["id"]}/shares', json=body)


def pdf_text(content):
    return content.decode('latin-1').replace('\\(', '(').replace('\\)', ')')


def public(token):
    with TestClient(app) as anonymous:
        return anonymous.get(f'/api/v1/shares/{token}')


def downloaded(client, patient, summary):
    return client.get(f'{path(patient)}/summaries/{summary["id"]}/pdf')



def test_summary_pdf_combines_authorized_domains_for_the_period(world):
    seed_records(world)
    response = make(world.client, world.patient)
    assert response.status_code == 201, response.text
    summary = response.json()
    assert summary['sections'] == ['medicines', 'adherence', 'vitals', 'symptoms'] and 'content' not in summary
    pdf = downloaded(world.client, world.patient, summary)
    assert pdf.status_code == 200 and pdf.headers['content-type'] == 'application/pdf' and pdf.headers['cache-control'] == 'no-store'
    assert pdf.content.startswith(b'%PDF')
    text_ = pdf_text(pdf.content)
    for expected in ('Demo Alpha', 'Blood sugar', 'Dizziness after breakfast', 'Medicine adherence', 'Doses due: 2', 'Taken: 1 (50.0%)'):
        assert expected in text_
    with Session(world.engine) as db:
        assert db.scalar(select(AuditEvent).where(AuditEvent.action == 'summaries.downloaded')) is not None


def test_summary_uses_the_dashboard_denominator_for_the_same_period(world):
    seed_records(world)
    add_dose(world, utcnow() - timedelta(days=3), 'skipped')
    add_dose(world, utcnow() - timedelta(days=4), 'cancelled')
    add_dose(world, utcnow() - timedelta(days=5), 'pending')
    summary = make(world.client, world.patient).json()
    today = utcnow().astimezone(DHAKA).date()
    dash = world.client.get(f'{path(world.patient)}/analytics/adherence', params=dict(
        start=(today + timedelta(days=1) - timedelta(days=30)).isoformat(), end=(today + timedelta(days=1)).isoformat())).json()
    body = pdf_text(downloaded(world.client, world.patient, summary).content)
    assert dash['eligible'] == 4 and f"Doses due: {dash['eligible']}. Taken: {dash['taken']} ({dash['adherence_percent']}%)" in body
    assert f"Skipped: {dash['skipped']}. Missed: {dash['missed']}. Not yet confirmed: {dash['unconfirmed']}" in body


def test_summary_only_contains_what_its_creator_may_read(world, accounts):
    seed_records(world)
    helper, _ = join(world, accounts, 'Helper', ['adherence:read', 'summary:read', 'summary:create'])
    summary = make(helper, world.patient).json()
    assert summary['sections'] == ['adherence']
    body = pdf_text(downloaded(helper, world.patient, summary).content)
    assert 'Medicine adherence' in body and 'Demo Alpha' not in body and 'Blood sugar' not in body and 'Dizziness' not in body
    assert 'Not included in this summary: Current medicines, Vital signs, Symptom diary' in body
    none, _ = join(world, accounts, 'Nothing', ['summary:create', 'summary:read'])
    assert make(none, world.patient).status_code == 403


def test_summary_permissions_and_period_validation(world, accounts):
    reader, _ = join(world, accounts, 'Reader', ['adherence:read', 'summary:read'])
    assert make(reader, world.patient).status_code == 403
    assert reader.get(f'{path(world.patient)}/summaries').status_code == 200
    blind, _ = join(world, accounts, 'Blind', ['adherence:read'])
    assert blind.get(f'{path(world.patient)}/summaries').status_code == 403
    assert make(accounts('Outsider')[0], world.patient).status_code == 404
    today = utcnow().astimezone(DHAKA).date()
    bad = [dict(period_start='2026-01-02'), dict(period_start='2026-01-05', period_end='2026-01-05'),
           dict(period_start='2026-01-01', period_end='2026-06-01'), dict(period_start='2026-01-01', period_end=(today + timedelta(days=3)).isoformat()),
           dict(period_start='2026-01-01', period_end='2026-01-05', extra=1)]
    assert [make(world.client, world.patient, **b).status_code for b in bad] == [422] * 5
    ok = make(world.client, world.patient, period_start='2026-11-01', period_end='2026-11-08')
    assert ok.status_code == 201 and 'Period: 01 Nov 2026 to 07 Nov 2026' in pdf_text(downloaded(world.client, world.patient, ok.json()).content)


def test_a_snapshot_never_changes_after_it_is_made(world):
    seed_records(world)
    summary = make(world.client, world.patient).json()
    first = downloaded(world.client, world.patient, summary).content
    add_dose(world, utcnow() - timedelta(hours=30), 'missed')
    assert downloaded(world.client, world.patient, summary).content == first



def test_share_link_is_random_hashed_expiring_and_the_token_is_shown_once(world):
    summary = make(world.client, world.patient).json()
    created = share(world.client, world.patient, summary)
    assert created.status_code == 201
    link = created.json()
    token = link['token']
    assert len(token) >= 43 and link['path'] == f'/api/v1/shares/{token}' and link['status'] == 'active'
    assert abs((datetime.fromisoformat(link['expires_at']).replace(tzinfo=timezone.utc) - utcnow()).total_seconds() - 86400) < 60
    other = share(world.client, world.patient, summary).json()['token']
    assert other != token
    with Session(world.engine) as db:
        stored = db.scalar(select(ShareLink).where(ShareLink.id == link['id']))
        from app.core.security import digest
        assert stored.token_hash == digest(token) and token not in stored.token_hash
        everything = ' '.join(str(dict(r._mapping)) for t in ('share_links', 'share_access_logs', 'audit_events', 'summary_snapshots')
                              for r in db.execute(text(f'SELECT * FROM {t}')) if t != 'summary_snapshots') + \
            str([(s.id, s.sections) for s in db.scalars(select(SummarySnapshot))])
        assert token not in everything and other not in everything
    listing = world.client.get(f'{path(world.patient)}/summaries').json()['items'][0]
    assert token not in json.dumps(listing) and listing['shares'][0]['status'] == 'active' and 'token' not in listing['shares'][0]
    assert share(world.client, world.patient, summary, expires_in_hours=0).status_code == 422
    assert share(world.client, world.patient, summary, expires_in_hours=169).status_code == 422
    assert share(world.client, world.patient, summary, expires_in_hours=2).status_code == 201


def test_public_link_serves_the_frozen_pdf_read_only_and_every_access_is_audited(world):
    seed_records(world)
    summary = make(world.client, world.patient).json()
    token = share(world.client, world.patient, summary).json()['token']
    mine = downloaded(world.client, world.patient, summary).content
    result = public(token)
    assert result.status_code == 200 and result.content == mine
    assert result.headers['cache-control'] == 'no-store' and result.headers['content-type'] == 'application/pdf'
    public(token)
    with Session(world.engine) as db:
        assert [r.outcome for r in db.scalars(select(ShareAccessLog).order_by(ShareAccessLog.accessed_at))] == ['served', 'served']
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action == 'summaries.shared_view_downloaded')) == 2
    listed = world.client.get(f'{path(world.patient)}/summaries').json()['items'][0]['shares'][0]
    assert listed['accesses'] == 2 and listed['last_accessed_at']
    with TestClient(app) as anonymous:
        assert anonymous.post(f'/api/v1/shares/{token}').status_code == 405
        assert anonymous.get(f'{path(world.patient)}/summaries').status_code == 401


def test_expired_revoked_and_unknown_tokens_fail_without_exposing_data(world):
    seed_records(world)
    summary = make(world.client, world.patient).json()
    expiring, revoked = (share(world.client, world.patient, summary).json() for _ in range(2))
    with Session(world.engine) as db, db.begin():
        db.get(ShareLink, expiring['id']).expires_at = utcnow() - timedelta(seconds=1)
    gone = public(expiring['token'])
    assert gone.status_code == 410 and b'%PDF' not in gone.content and 'Demo Alpha' not in gone.text
    assert public(revoked['token']).status_code == 200
    r = world.client.post(f'{path(world.patient)}/summaries/{summary["id"]}/shares/{revoked["id"]}/revoke')
    assert r.status_code == 200 and r.json()['status'] == 'revoked'
    assert world.client.post(f'{path(world.patient)}/summaries/{summary["id"]}/shares/{revoked["id"]}/revoke').json()['revoked_at'] == r.json()['revoked_at']
    again = public(revoked['token'])
    assert again.status_code == 410 and b'%PDF' not in again.content and 'Dizziness' not in again.text
    assert public('x' * 43).status_code == 404 and public('short').status_code == 404
    with Session(world.engine) as db:
        outcomes = sorted(r.outcome for r in db.scalars(select(ShareAccessLog)))
        assert outcomes == ['expired', 'revoked', 'served']
    states = {s['id']: s['status'] for s in world.client.get(f'{path(world.patient)}/summaries').json()['items'][0]['shares']}
    assert states == {expiring['id']: 'expired', revoked['id']: 'revoked'}


def test_removing_the_link_makers_access_cuts_the_link_off_at_once(world, accounts):
    seed_records(world)
    doctor_helper, helper_user = join(world, accounts, 'Maker', ['adherence:read', 'summary:read', 'summary:create'])
    summary = make(doctor_helper, world.patient).json()
    token = share(doctor_helper, world.patient, summary).json()['token']
    assert public(token).status_code == 200
    with Session(world.engine) as db:
        member = db.scalar(select(Membership).where(Membership.user_id == helper_user['id']))
        member_id = member.id
    assert world.client.delete(f'{path(world.patient)}/circle/members/{member_id}').status_code == 204
    cut = public(token)
    assert cut.status_code == 410 and b'%PDF' not in cut.content
    with Session(world.engine) as db:
        assert [r.outcome for r in db.scalars(select(ShareAccessLog).order_by(ShareAccessLog.accessed_at))] == ['served', 'denied']


def test_narrowing_the_makers_scopes_also_cuts_the_link_off(world, accounts):
    helper, user = join(world, accounts, 'Maker', ['adherence:read', 'vitals:read', 'summary:read', 'summary:create'])
    summary = make(helper, world.patient).json()
    assert summary['sections'] == ['adherence', 'vitals']
    token = share(helper, world.patient, summary).json()['token']
    with Session(world.engine) as db, db.begin():
        db.scalar(select(Membership).where(Membership.user_id == user['id'])).scopes = ['adherence:read', 'summary:read', 'summary:create']
    assert public(token).status_code == 410


def test_a_share_cannot_expand_access_beyond_what_its_maker_may_read(world, accounts):
    seed_records(world)
    full = make(world.client, world.patient).json()
    narrow, _ = join(world, accounts, 'Narrow', ['adherence:read', 'summary:read', 'summary:create'])
    assert share(narrow, world.patient, full).status_code == 403
    assert downloaded(narrow, world.patient, full).status_code == 403
    assert narrow.get(f'{path(world.patient)}/summaries').json()['items'][0]['downloadable'] is False
    other_patient = accounts('Other')[0]
    assert share(other_patient, world.patient, full).status_code == 404
    assert narrow.post(f'{path(world.patient)}/summaries/{full["id"]}/shares/{"0" * 8}-0000-0000-0000-{"0" * 12}/revoke').status_code in (403, 404)


def test_revoking_requires_summary_create_and_the_right_summary(world, accounts):
    a, b = make(world.client, world.patient).json(), make(world.client, world.patient).json()
    link = share(world.client, world.patient, a).json()
    reader, _ = join(world, accounts, 'Reader', ['adherence:read', 'summary:read'])
    assert reader.post(f'{path(world.patient)}/summaries/{a["id"]}/shares/{link["id"]}/revoke').status_code == 403
    assert world.client.post(f'{path(world.patient)}/summaries/{b["id"]}/shares/{link["id"]}/revoke').status_code == 404
    assert public(link['token']).status_code == 200



def test_erasure_removes_summaries_shares_logs_and_scores_and_export_hides_secrets(world):
    seed_records(world)
    now = utcnow()
    history(world, now)
    upcoming(world, now)
    dispatch_risk.run_once(world.engine, now)
    summary = make(world.client, world.patient).json()
    token = share(world.client, world.patient, summary).json()['token']
    assert public(token).status_code == 200
    export = world.client.post(f'{path(world.patient)}/privacy/exports', json=dict(expires_in_hours=1)).json()
    body = world.client.get(f'{path(world.patient)}/privacy/exports/{export["id"]}/download').text
    assert 'doctor_summaries' in body and 'adherence_risk_scores' in body and token not in body and '%PDF' not in body
    done = world.client.post(f'{path(world.patient)}/privacy/erasures', json=dict(confirm_name='Synthetic Patient', understood=True))
    assert done.status_code == 201, done.text
    removed = done.json()['removed_counts']
    for name in ('summary_snapshots', 'share_links', 'share_access_logs', 'risk_predictions'):
        assert removed.get(name, 0) >= 1, name
    assert public(token).status_code == 404
    with Session(world.engine) as db:
        assert db.scalar(select(func.count()).select_from(SummarySnapshot)) == 0 and db.scalar(select(func.count()).select_from(ShareLink)) == 0


def test_migration_downgrades_and_upgrades_again(db_engine):
    from alembic import command
    from alembic.config import Config
    from pathlib import Path
    config = Config(str(Path(__file__).resolve().parents[1] / 'alembic.ini'))
    command.downgrade(config, '0013_sandip')
    with db_engine.connect() as c:
        assert c.execute(text("SHOW TABLES LIKE 'share_links'")).first() is None
    command.upgrade(config, 'head')
    with db_engine.connect() as c:
        assert c.execute(text("SHOW TABLES LIKE 'risk_predictions'")).first() is not None


def test_a_removed_and_reinvited_maker_does_not_bring_old_links_back(world, accounts):
    helper, user = join(world, accounts, 'Maker', ['adherence:read', 'summary:read', 'summary:create'])
    summary = make(helper, world.patient).json()
    old = share(helper, world.patient, summary).json()['token']
    assert public(old).status_code == 200
    with Session(world.engine) as db:
        member_id = db.scalar(select(Membership.id).where(Membership.user_id == user['id']))
        address = db.get(User, user['id']).email_normalized
    assert world.client.delete(f'{path(world.patient)}/circle/members/{member_id}').status_code == 204
    assert public(old).status_code == 410
    token, _ = invite((world.client, world.user, world.patient), address, ['adherence:read', 'summary:read', 'summary:create'])
    assert accept(helper, token).status_code == 200  # same person, same access, same membership row
    assert public(old).status_code == 410            # the old link stays dead
    fresh = share(helper, world.patient, summary).json()['token']
    assert public(fresh).status_code == 200          # a link made after coming back works
    with Session(world.engine) as db:
        assert [r.outcome for r in db.scalars(select(ShareAccessLog).order_by(ShareAccessLog.accessed_at))] == ['served', 'denied', 'denied', 'served']


def test_summary_lists_only_medicines_that_are_current(world):
    today = utcnow().astimezone(DHAKA).date()
    with Session(world.engine) as db, db.begin():
        for row in db.scalars(select(PrescriptionItem)):
            row.end_date = today - timedelta(days=1) if row.id == world.alpha else today
    body = pdf_text(downloaded(world.client, world.patient, make(world.client, world.patient).json()).content)
    assert 'Demo Alpha' not in body and 'Demo Beta' in body  # Alpha ended yesterday, Beta ends today (still current)


def test_summary_keeps_the_newest_symptoms_when_there_are_more_than_sixty(world):
    now = utcnow()
    for n in range(1, 66):
        assert record(world.client, world.patient, description=f'Entry {n:02d} zz', occurred_at=iso(now - timedelta(hours=70 - n))).status_code == 201
    body = pdf_text(downloaded(world.client, world.patient, make(world.client, world.patient).json()).content)
    assert 'Entry 65 zz' in body and 'Entry 06 zz' in body and 'Entry 05 zz' not in body and 'Entry 01 zz' not in body
    assert 'Showing the latest 60 of 65 entries' in body
    assert body.index('Entry 06 zz') < body.index('Entry 65 zz')  # still printed oldest first
