"""Test-only step for the Sprint 4 browser test, guarded to the dedicated *_test database.

miss <email>   make the patient's next dose one hour old, then run the real missed-dose job once
"""
import sys
from datetime import timedelta

from tests import run_browser_server  # validates the test URL and isolates DATABASE_URL
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import engine
from app.models import DoseEvent, Patient, User
from app.models.identity import utcnow
from scripts.run_missed_dose_jobs import run_once

if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] != 'miss':
        raise SystemExit('Usage: python -m tests.browser_integration miss <email>')
    with Session(engine()) as db, db.begin():
        event = db.scalar(select(DoseEvent).join(Patient, Patient.id == DoseEvent.patient_id).join(User, User.id == Patient.user_id)
                          .where(User.email_normalized == sys.argv[2]).order_by(DoseEvent.scheduled_at).limit(1))
        event.scheduled_at = utcnow() - timedelta(hours=1)
        event.grace_until = event.scheduled_at + timedelta(minutes=30)
        dose_id = event.id
    run_once()  # handles every patient, so report only this patient's dose
    with Session(engine()) as db:
        print('dose=' + db.get(DoseEvent, dose_id).status)
