from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.schemas.checkins import DailyCheckinInput
from app.services import checkins


class FakeDB:
    def __init__(self, results=None):
        self.results = iter(results or [])
        self.added = None

    def scalar(self, statement):
        return next(self.results, None)

    def add(self, item):
        self.added = item

    def flush(self):
        pass


def test_checkin_input_accepts_valid_response():
    data = DailyCheckinInput(response="I am feeling good")
    assert data.response == "I am feeling good"


def test_checkin_input_rejects_empty_response():
    with pytest.raises(Exception):
        DailyCheckinInput(response="")


def test_submit_checkin_uses_patient_local_date():
    patient = SimpleNamespace(
        id=str(uuid4()),
        timezone="Asia/Dhaka",
    )
    db = FakeDB()

    now = datetime(2026, 12, 29, 14, 30, tzinfo=timezone.utc)

    result = checkins.submit_checkin(
        db,
        patient,
        str(uuid4()),
        "  I am feeling good  ",
        now,
    )

    assert result.local_date.isoformat() == "2026-12-29"
    assert result.response == "I am feeling good"
    assert result.timezone == "Asia/Dhaka"


def test_submit_checkin_rejects_duplicate():
    patient = SimpleNamespace(
        id=str(uuid4()),
        timezone="Asia/Dhaka",
    )
    db = FakeDB(results=[object()])

    now = datetime(2026, 12, 29, 14, 30, tzinfo=timezone.utc)

    with pytest.raises(HTTPException) as error:
        checkins.submit_checkin(
            db,
            patient,
            str(uuid4()),
            "I am feeling good",
            now,
        )

    assert error.value.status_code == 409


def test_no_missed_alert_before_9_pm():
    patient = SimpleNamespace(
        id=str(uuid4()),
        timezone="Asia/Dhaka",
    )
    db = FakeDB()

    now = datetime(2026, 12, 29, 14, 59, tzinfo=timezone.utc)

    result = checkins.raise_missed_checkin_alert(db, patient, now)

    assert result == 0


def test_missed_alert_after_9_pm(monkeypatch):
    patient = SimpleNamespace(
        id=str(uuid4()),
        timezone="Asia/Dhaka",
    )
    db = FakeDB(results=[None, None])
    captured = {}

    class FakeAlertService:
        def raise_alert(self, session, command, now):
            captured["command"] = command

    monkeypatch.setattr(
        checkins,
        "AlertService",
        FakeAlertService,
    )

    now = datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc)

    result = checkins.raise_missed_checkin_alert(db, patient, now)

    assert result == 1
    assert captured["command"].type == "checkin_missed"
    assert captured["command"].source_type == "checkin"


def test_no_missed_alert_if_checkin_exists():
    patient = SimpleNamespace(
        id=str(uuid4()),
        timezone="Asia/Dhaka",
    )
    db = FakeDB(results=[str(uuid4())])

    now = datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc)

    result = checkins.raise_missed_checkin_alert(db, patient, now)

    assert result == 0