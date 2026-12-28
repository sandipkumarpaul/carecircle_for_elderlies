"""Score upcoming doses and raise the earlier risk flag: python -m app.dispatch_risk [--watch]"""
import sys
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import engine
from app.ml import model as ml
from app.models import Patient
from app.models.identity import utcnow
from app.services import risk


def run_once(bind=None, now=None, artifact=None):
    bind, now = bind or engine(), now or utcnow()
    artifact = artifact if artifact is not None else ml.load()
    if not artifact:
        return 0, 0
    with Session(bind) as db:
        patient_ids = risk.patients_with_upcoming(db, now)
    predicted = flagged = 0
    for patient_id in patient_ids:
        with Session(bind) as db, db.begin():
            patient = db.scalar(select(Patient).where(Patient.id == patient_id).with_for_update())
            if patient:
                result = risk.run_for_patient(db, patient, now, artifact)
                predicted, flagged = predicted + result['predicted'], flagged + result['flagged']
    return predicted, flagged


def main(argv):
    settings()
    while True:
        predicted, flagged = run_once()
        print(f'{utcnow():%Y-%m-%d %H:%M:%S} UTC: {predicted} dose(s) scored, {flagged} earlier risk flag(s) raised.', flush=True)
        if '--watch' not in argv:
            return
        time.sleep(30)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        pass
