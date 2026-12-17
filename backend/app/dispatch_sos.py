"""Send due CC-16 SOS emails: python -m app.dispatch_sos [--watch].

One pass sends every due SOS email (care-circle members immediately, emergency contacts after
the escalation delay if the SOS is still unacknowledged). --watch repeats every 30 seconds until
stopped with Ctrl+C. This is an operator command for SOS only, not the shared notification worker.
Each patient is handled in its own transaction under the patient lock, so acknowledgement and
dispatch cannot interleave.
"""
import sys
import time

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import engine
from app.models.identity import utcnow
from app.services.circle import locked_patient
from app.services.email import configured_sender
from app.services.emergency import dispatch_patient, patients_with_due_work


def run_once(bind=None, sender=None, now=None):
    bind, sender = bind or engine(), sender or configured_sender()
    now = now or utcnow()
    with Session(bind) as db:
        patient_ids = patients_with_due_work(db, now)
    sent = 0
    for patient_id in patient_ids:
        with Session(bind) as db, db.begin():
            locked_patient(db, patient_id)
            sent += dispatch_patient(db, patient_id, now, sender)
    return sent


def main(argv):
    settings()  # loads backend/.env (database and EMAIL_/SMTP_ settings) and validates it
    while True:
        print(f'{utcnow():%Y-%m-%d %H:%M:%S} UTC: sent {run_once()} SOS email(s).', flush=True)
        if '--watch' not in argv:
            return
        time.sleep(30)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        pass
