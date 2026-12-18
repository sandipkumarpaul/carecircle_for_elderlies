
from app.schemas.adherence import AdherenceActionInput
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.contracts import RecordAdherenceCommand


def test_taken_action_requires_actor():
    command = RecordAdherenceCommand(
        patient_id=uuid4(),
        dose_event_id=uuid4(),
        actor_user_id=uuid4(),
        action="taken",
        occurred_at=datetime.now(timezone.utc),
        idempotency_key=uuid4(),
    )

    assert command.action == "taken"


def test_missed_action_rejects_actor():
    with pytest.raises(ValidationError):
        RecordAdherenceCommand(
            patient_id=uuid4(),
            dose_event_id=uuid4(),
            actor_user_id=uuid4(),
            action="missed",
            occurred_at=datetime.now(timezone.utc),
            idempotency_key=uuid4(),
        )


def test_missed_action_allows_system_without_actor():
    command = RecordAdherenceCommand(
        patient_id=uuid4(),
        dose_event_id=uuid4(),
        actor_user_id=None,
        action="missed",
        occurred_at=datetime.now(timezone.utc),
        idempotency_key=uuid4(),
    )

    assert command.actor_user_id is None


def test_taken_action_rejects_missing_actor():
    with pytest.raises(ValidationError):
        RecordAdherenceCommand(
            patient_id=uuid4(),
            dose_event_id=uuid4(),
            actor_user_id=None,
            action="taken",
            occurred_at=datetime.now(timezone.utc),
            idempotency_key=uuid4(),
        )
@pytest.mark.parametrize(
    "action",
    ["taken", "skipped", "snoozed"],
)
def test_api_accepts_valid_actions(action):
    data = AdherenceActionInput(
        action=action,
        idempotency_key=uuid4(),
    )

    assert data.action == action


def test_api_rejects_missed_action():
    with pytest.raises(ValidationError):
        AdherenceActionInput(
            action="missed",
            idempotency_key=uuid4(),
        )


def test_api_rejects_client_supplied_actor():
    with pytest.raises(ValidationError):
        AdherenceActionInput(
            action="taken",
            idempotency_key=uuid4(),
            actor_user_id=str(uuid4()),
        )