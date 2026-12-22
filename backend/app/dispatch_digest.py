"""Create and send the CC-10 weekly adherence digests: python -m app.dispatch_digest [--watch].

One pass (1) creates the digest for every patient whose latest completed week has none yet (due after Monday 09:00
patient-local time) and (2) emails every due digest delivery once. A failed send is retried after 1, 5 and 15
minutes and then shown as failed. --watch repeats every 30 seconds until stopped with Ctrl+C.
Each patient is handled in its own transaction under the patient lock. This is the digest operator command, not the
shared notification worker.
"""
import sys
import time
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import engine
from app.models.identity import utcnow
from app.services import digests
from app.services.circle import locked_patient
from app.services.email import configured_sender


def run_once(bind=None, sender=None, now=None):
    """Returns (digests created, emails sent)."""
    bind, sender = bind or engine(), sender or configured_sender()
    now = now or utcnow()
    with Session(bind) as db:
        to_generate = digests.patients_due_for_generation(db, now)
    created = 0
    for patient_id in to_generate:
        with Session(bind) as db, db.begin():
            patient = locked_patient(db, patient_id)
            week = digests.latest_due_week(now, ZoneInfo(patient.timezone))
            created += int(digests.generate(db, patient, week, now)[1])
    with Session(bind) as db:
        to_send = digests.patients_with_due_deliveries(db, now)
    sent = 0
    for patient_id in to_send:
        with Session(bind) as db, db.begin():
            locked_patient(db, patient_id)
            sent += digests.dispatch_patient(db, patient_id, now, sender)
    return created, sent


def main(argv):
    settings()  # loads backend/.env (database and EMAIL_/SMTP_ settings) and validates it
    while True:
        created, sent = run_once()
        print(f'{utcnow():%Y-%m-%d %H:%M:%S} UTC: created {created} digest(s), sent {sent} email(s).', flush=True)
        if '--watch' not in argv:
            return
        time.sleep(30)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        pass
