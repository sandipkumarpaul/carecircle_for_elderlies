"""Raise due-task alerts and delete expired export files: python -m app.run_care_jobs [--watch].

Operator command for CC-19 and CC-20 only, not the shared notification worker. One pass does both
jobs; --watch repeats every 30 seconds until stopped with Ctrl+C. Running it again is harmless:
each task raises one alert per due time.
"""
import sys
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import engine
from app.models import Patient
from app.models.identity import utcnow
from app.services.privacy import delete_expired_exports
from app.services.tasks import patients_with_due_tasks, raise_due_alerts


def run_once(bind=None, now=None):
    bind, now = bind or engine(), now or utcnow()
    with Session(bind) as db, db.begin():
        expired = delete_expired_exports(db, now)
    with Session(bind) as db:
        patient_ids = patients_with_due_tasks(db, now)
    raised = 0
    for patient_id in patient_ids:
        # One transaction per patient, under the lock that claiming and completing also take.
        with Session(bind) as db, db.begin():
            patient = db.scalar(select(Patient).where(Patient.id == patient_id).with_for_update())
            if patient:  # it may have been erased since the first query
                raised += raise_due_alerts(db, patient, now)
    return raised, expired


def main(argv):
    settings()  # loads backend/.env and validates it
    while True:
        raised, expired = run_once()
        print(f'{utcnow():%Y-%m-%d %H:%M:%S} UTC: {raised} due-task alert(s) raised, '
              f'{expired} expired export file(s) deleted.', flush=True)
        if '--watch' not in argv:
            return
        time.sleep(30)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        pass
