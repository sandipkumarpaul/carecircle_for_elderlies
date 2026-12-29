"""Daily patient check-in service."""

from uuid import UUID, uuid5
from app.models import Alert, Patient
from app.schemas.contracts import RaiseAlertCommand
from app.services.alerts import AlertService
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.checkins import DailyCheckin
from app.models.identity import utcnow


def list_checkins(db: Session, patient_id: str):
    statement = (
        select(DailyCheckin)
        .where(DailyCheckin.patient_id == patient_id)
        .order_by(DailyCheckin.local_date.desc())
        .limit(30)
    )
    return list(db.scalars(statement).all())


def submit_checkin(
    db: Session,
    patient,
    actor_user_id: str,
    response: str,
    now: datetime | None = None,
):
    current_time = now or utcnow()

    try:
        patient_timezone = ZoneInfo(patient.timezone)
    except (ZoneInfoNotFoundError, TypeError):
        raise HTTPException(
            status_code=400,
            detail="Patient timezone is invalid.",
        )

    local_date = current_time.astimezone(patient_timezone).date()

    existing = db.scalar(
        select(DailyCheckin).where(
            DailyCheckin.patient_id == patient.id,
            DailyCheckin.local_date == local_date,
        )
    )

    if existing:
        raise HTTPException(
            status_code=409,
            detail="Today's check-in has already been submitted.",
        )

    checkin = DailyCheckin(
        patient_id=patient.id,
        submitted_by=actor_user_id,
        local_date=local_date,
        timezone=patient.timezone,
        response=response.strip(),
        submitted_at=current_time,
    )

    db.add(checkin)
    db.flush()

    return checkin

def raise_missed_checkin_alert(db, patient, now):
    """Raise one alert when a patient misses the daily check-in deadline."""

    try:
        patient_timezone = ZoneInfo(patient.timezone)
    except (ZoneInfoNotFoundError, TypeError):
        return 0

    local_now = now.astimezone(patient_timezone)

    # Deadline: 8 PM, with a one-hour grace period.
    if (local_now.hour, local_now.minute) < (21, 0):
        return 0

    local_date = local_now.date()

    existing_checkin = db.scalar(
        select(DailyCheckin.id).where(
            DailyCheckin.patient_id == patient.id,
            DailyCheckin.local_date == local_date,
        )
    )

    if existing_checkin:
        return 0

    dedupe_key = f"checkin_missed:{local_date.isoformat()}"

    existing_alert = db.scalar(
        select(Alert.id).where(
            Alert.patient_id == patient.id,
            Alert.dedupe_key == dedupe_key,
        )
    )

    if existing_alert:
        return 0

    # Stable ID because a missed check-in has no database record.
    source_id = uuid5(
        UUID("12345678-1234-5678-1234-567812345678"),
        f"{patient.id}:{local_date.isoformat()}",
    )

    AlertService().raise_alert(
        db,
        RaiseAlertCommand(
            patient_id=UUID(patient.id),
            type="checkin_missed",
            severity="warning",
            source_type="checkin",
            source_id=source_id,
            dedupe_key=dedupe_key,
        ),
        now,
    )

    return 1