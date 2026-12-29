"""CC-17 worker for detecting missed daily patient check-ins."""

import sys
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import engine
from app.models import Patient
from app.models.identity import utcnow
from app.services.checkins import raise_missed_checkin_alert


def run_once(bind=None, now=None):
    bind = bind or engine()
    now = now or utcnow()

    with Session(bind) as db:
        patient_ids = list(
            db.scalars(
                select(Patient.id).order_by(Patient.id)
            )
        )

    raised = 0

    for patient_id in patient_ids:
        with Session(bind) as db, db.begin():
            patient = db.scalar(
                select(Patient)
                .where(Patient.id == patient_id)
                .with_for_update()
            )

            if patient:
                raised += raise_missed_checkin_alert(
                    db,
                    patient,
                    now,
                )

    return raised


def main(argv):
    settings()

    while True:
        raised = run_once()

        print(
            f"{utcnow():%Y-%m-%d %H:%M:%S} UTC: "
            f"{raised} missed check-in alert(s) raised.",
            flush=True,
        )

        if "--watch" not in argv:
            return

        time.sleep(30)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        pass