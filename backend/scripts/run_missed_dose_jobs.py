"""Run the missed-dose and escalation jobs."""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.database import engine
from app.services.missed_doses import process_missed_doses
from app.services.escalations import process_missed_dose_escalations


def main():
    now = datetime.now(timezone.utc)

    with Session(engine(), expire_on_commit=False) as session:
        try:
            missed_result = process_missed_doses(session, now)
            escalation_result = process_missed_dose_escalations(session, now)

            session.commit()

            print("Missed doses processed:", missed_result["processed"])
            print("Escalations processed:", escalation_result["processed"])

        except Exception:
            session.rollback()
            raise


if __name__ == "__main__":
    main()
