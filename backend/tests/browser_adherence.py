"""Test-only data setup for the CC-10 browser test, guarded to the dedicated *_test database.

seed <email>        move some generated doses into the past with different outcomes, plus one in the last full week
send <email> <dir>  run the digest sender once, writing emails as .eml files into <dir>
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from tests import run_browser_server  # validates the test URL and isolates DATABASE_URL
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import dispatch_digest
from app.core.database import engine
from app.models import AdherenceRecord, DoseEvent, Patient, User
from app.models.identity import utcnow
from app.services.email import FileOutbox


def seed(email):
    with Session(engine()) as db, db.begin():
        user = db.scalar(select(User).where(User.email_normalized == email))
        patient = db.scalar(select(Patient).where(Patient.user_id == user.id))
        events = db.scalars(select(DoseEvent).where(DoseEvent.patient_id == patient.id).order_by(DoseEvent.scheduled_at)).all()
        now, zone = utcnow(), ZoneInfo(patient.timezone)
        # status, minutes after the scheduled time the action happened
        plan = [('taken', 10), ('taken', 90), ('skipped', 5), ('missed', 31), ('pending', None), ('cancelled', None)]
        for k, (status, after) in enumerate(plan):
            event, when = events[k], now - timedelta(hours=2 + 24 * k)
            event.scheduled_at, event.grace_until, event.status = when, when + timedelta(minutes=30), status
            if status in ('taken', 'skipped', 'missed'):
                db.add(AdherenceRecord(patient_id=patient.id, dose_event_id=event.id, action=status, occurred_at=when + timedelta(minutes=after),
                                       actor_user_id=None if status == 'missed' else user.id, idempotency_key=str(uuid4())))
        today = now.astimezone(zone).date()
        monday = today - timedelta(days=today.weekday() + 7)           # Monday of the last completed week
        last_week = datetime(monday.year, monday.month, monday.day, 8, tzinfo=zone).astimezone(timezone.utc)
        event = events[6]
        event.scheduled_at, event.grace_until, event.status = last_week, last_week + timedelta(minutes=30), 'taken'
        db.add(AdherenceRecord(patient_id=patient.id, dose_event_id=event.id, action='taken', occurred_at=last_week + timedelta(minutes=5),
                               actor_user_id=user.id, idempotency_key=str(uuid4())))


if __name__ == '__main__':
    if sys.argv[1] == 'seed':
        seed(sys.argv[2])
    elif sys.argv[1] == 'send':
        folder = Path(sys.argv[3])
        created, sent = dispatch_digest.run_once(engine(), FileOutbox(folder, 'carecircle@example.test'), utcnow())
        print(f'created={created} sent={sent}')
    else:
        raise SystemExit('Unknown mode')
