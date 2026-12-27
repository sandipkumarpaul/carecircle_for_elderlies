"""Run the missed-dose and escalation jobs once.

From backend: python -m scripts.run_missed_dose_jobs
Running it again is harmless: each dose is marked missed and alerted once.
"""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import engine
from app.models import Patient
from app.services.escalations import (
    patients_with_due_escalations,
    process_missed_dose_escalations,
)
from app.services.missed_doses import (
    patients_with_missed_doses,
    process_missed_doses,
)


def run_once(bind=None, now=None):
    """Returns (doses marked missed, alerts escalated)."""

    bind = bind or engine()
    now = now or datetime.now(timezone.utc)

    with Session(bind) as session:
        patient_ids = sorted(
            set(patients_with_missed_doses(session, now))
            | set(patients_with_due_escalations(session, now))
        )

    missed = escalated = 0

    for patient_id in patient_ids:
        # One transaction per patient. Requests lock the patient first too,
        # so an answer and this job wait for each other instead of deadlocking.
        with Session(bind) as session, session.begin():
            patient = session.scalar(
                select(Patient)
                .where(Patient.id == patient_id)
                .with_for_update()
            )

            if patient is None:  # erased since the first query
                continue

            missed += process_missed_doses(
                session, now, patient_id
            )["processed"]
            escalated += process_missed_dose_escalations(
                session, now, patient_id
            )["processed"]

    return missed, escalated


def main():
    missed, escalated = run_once()

    print("Missed doses processed:", missed)
    print("Escalations processed:", escalated)


if __name__ == "__main__":
    main()
