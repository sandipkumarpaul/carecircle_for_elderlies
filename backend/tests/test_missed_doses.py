from app.services.alerts import AlertService
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import Mock
from uuid import uuid4, UUID

from app.services import missed_doses, escalations


NOW = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)


def test_expired_dose_is_marked_missed_and_alert_created(monkeypatch):
    event = SimpleNamespace(
        id=str(uuid4()),
        patient_id=str(uuid4()),
        grace_until=NOW - timedelta(minutes=5),
    )

    session = Mock()
    session.scalars.return_value.all.return_value = [event]

    record = Mock()
    alert = Mock()

    monkeypatch.setattr(missed_doses.adherence_service, "record", record)
    monkeypatch.setattr(missed_doses.alert_service, "raise_alert", alert)

    result = missed_doses.process_missed_doses(session, NOW)

    assert result["processed"] == 1
    assert record.call_count == 1
    assert record.call_args.args[1].action == "missed"
    assert alert.call_count == 1
    assert alert.call_args.args[1].type == "missed_dose"


def test_no_expired_doses(monkeypatch):
    session = Mock()
    session.scalars.return_value.all.return_value = []

    record = Mock()
    alert = Mock()

    monkeypatch.setattr(missed_doses.adherence_service, "record", record)
    monkeypatch.setattr(missed_doses.alert_service, "raise_alert", alert)

    result = missed_doses.process_missed_doses(session, NOW)

    assert result["processed"] == 0
    record.assert_not_called()
    alert.assert_not_called()


def test_escalation_creates_repeat_delivery():
    alert = SimpleNamespace(
        id=str(uuid4()),
        patient_id=str(uuid4()),
        escalation_count=0,
        next_escalation_at=NOW - timedelta(minutes=5),
    )

    recipient = SimpleNamespace(
        id=str(uuid4()),
        user_id=str(uuid4()),
    )

    session = Mock()
    session.scalars.side_effect = [
        Mock(all=Mock(return_value=[alert])),
        Mock(all=Mock(return_value=[recipient])),
    ]

    result = escalations.process_missed_dose_escalations(session, NOW)

    assert result["processed"] == 1
    assert alert.escalation_count == 1
    assert alert.next_escalation_at == NOW + timedelta(hours=1)

    delivery = session.add.call_args.args[0]

    assert delivery.status == "pending"
    assert delivery.template_key == "missed_dose"
    assert delivery.recipient_user_id == recipient.user_id


def test_no_due_escalations():
    session = Mock()
    session.scalars.return_value.all.return_value = []

    result = escalations.process_missed_dose_escalations(session, NOW)

    assert result["processed"] == 0
    session.add.assert_not_called()

def test_acknowledgment_stops_escalation(monkeypatch):
    alert = SimpleNamespace(
        id=str(uuid4()),
        patient_id=str(uuid4()),
        type="missed_dose",
        status="open",
        acknowledged_at=None,
        acknowledged_by=None,
        next_escalation_at=NOW + timedelta(hours=1),
    )

    delivery = SimpleNamespace(status="pending")

    session = Mock()
    session.scalar.return_value = alert
    session.scalars.return_value.all.return_value = [delivery]

    service = AlertService()

    monkeypatch.setattr(
        "app.services.alerts.permissions.require",
        Mock(),
    )

    actor_id = uuid4()

    result = service.acknowledge(
        session,
        UUID(alert.patient_id),
        UUID(alert.id),
        actor_id,
        NOW,
    )

    assert result.status == "acknowledged"
    assert result.acknowledged_at == NOW
    assert result.acknowledged_by == str(actor_id)
    assert result.next_escalation_at is None
    assert delivery.status == "cancelled"


def test_already_acknowledged_alert_is_not_processed(monkeypatch):
    alert = SimpleNamespace(
        id=str(uuid4()),
        patient_id=str(uuid4()),
        type="missed_dose",
        status="acknowledged",
        acknowledged_at=NOW,
        acknowledged_by=str(uuid4()),
        next_escalation_at=None,
    )

    session = Mock()
    session.scalar.return_value = alert

    service = AlertService()

    monkeypatch.setattr(
        "app.services.alerts.permissions.require",
        Mock(),
    )

    result = service.acknowledge(
        session,
        UUID(alert.patient_id),
        UUID(alert.id),
        uuid4(),
        NOW,
    )

    assert result.status == "acknowledged"
    session.scalars.assert_not_called()
