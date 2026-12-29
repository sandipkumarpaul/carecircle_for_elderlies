
"""CC-11 medicine stock and refill validation tests."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.stock import RefillInput


def test_valid_refill_input():
    data = RefillInput(
        quantity="30",
        low_stock_threshold="5",
        idempotency_key=uuid4(),
        note="Monthly medicine refill",
    )

    assert data.quantity == 30
    assert data.low_stock_threshold == 5


def test_refill_requires_positive_quantity():
    with pytest.raises(ValidationError):
        RefillInput(
            quantity="0",
            idempotency_key=uuid4(),
        )


def test_refill_rejects_negative_quantity():
    with pytest.raises(ValidationError):
        RefillInput(
            quantity="-5",
            idempotency_key=uuid4(),
        )


def test_refill_rejects_negative_low_stock_threshold():
    with pytest.raises(ValidationError):
        RefillInput(
            quantity="20",
            low_stock_threshold="-1",
            idempotency_key=uuid4(),
        )


def test_refill_requires_idempotency_key():
    with pytest.raises(ValidationError):
        RefillInput(quantity="20")


def test_refill_note_has_maximum_length():
    with pytest.raises(ValidationError):
        RefillInput(
            quantity="20",
            idempotency_key=uuid4(),
            note="A" * 501,
        )
