
"""CC-11 refill and stock tracking tests against MySQL."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, func
from sqlalchemy.orm import Session

from app.models.doses import DoseEvent
from app.models.stock import StockTransaction
from app.models.identity import utcnow
from tests.test_tanjila_mysql import catalogue, item, check, confirm


pytestmark = pytest.mark.mysql


@pytest.fixture
def stock_dose(catalogue, db_engine):
    """Create a prescription and prepare one dose for testing."""

    client, user, patient, medicines = catalogue

    review = check(
        client,
        patient,
        [item(medicines["Demo Alpha"])],
    )

    response = confirm(client, patient, review)
    assert response.status_code == 200, response.text

    now = utcnow()

    with Session(db_engine) as db, db.begin():
        event = db.scalars(
            select(DoseEvent).order_by(DoseEvent.scheduled_at)
        ).first()

        assert event is not None

        event.scheduled_at = now - timedelta(minutes=5)
        event.grace_until = now + timedelta(minutes=25)

        dose_id = event.id
        prescription_item_id = event.prescription_item_id

        db.execute(
            delete(DoseEvent).where(DoseEvent.id != dose_id)
        )

    return client, user, patient, dose_id, prescription_item_id


def refill(
    client,
    patient,
    prescription_item_id,
    quantity="10",
    key=None,
    threshold="0",
):
    """Send a refill request through the stock API."""

    return client.post(
        f'/api/v1/patients/{patient["id"]}/stock/'
        f'{prescription_item_id}/refills',
        json={
            "quantity": quantity,
            "low_stock_threshold": threshold,
            "idempotency_key": str(key or uuid4()),
            "note": "Test refill",
        },
    )


def act(client, patient, dose_id, action):
    """Confirm a dose action through the adherence API."""

    return client.post(
        f'/api/v1/patients/{patient["id"]}/doses/'
        f'{dose_id}/adherence',
        json={
            "action": action,
            "idempotency_key": str(uuid4()),
        },
    )


def get_stock(client, patient):
    """Get the patient's current stock list."""

    return client.get(
        f'/api/v1/patients/{patient["id"]}/stock'
    )


def test_refill_creates_stock_and_updates_balance(stock_dose):
    client, _, patient, _, prescription_item_id = stock_dose

    response = refill(
        client,
        patient,
        prescription_item_id,
        quantity="20",
    )

    assert response.status_code == 200, response.text

    result = get_stock(client, patient)

    assert result.status_code == 200
    assert len(result.json()["items"]) == 1

    stock = result.json()["items"][0]

    assert stock["available_quantity"] == "20.000"
    assert stock["is_low_stock"] is False


def test_duplicate_refill_does_not_add_stock_twice(
    stock_dose,
    db_engine,
):
    client, _, patient, _, prescription_item_id = stock_dose

    key = uuid4()

    first = refill(
        client,
        patient,
        prescription_item_id,
        quantity="15",
        key=key,
    )

    second = refill(
        client,
        patient,
        prescription_item_id,
        quantity="15",
        key=key,
    )

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text

    assert (
        first.json()["transaction_id"]
        == second.json()["transaction_id"]
    )

    result = get_stock(client, patient)

    assert result.json()["items"][0]["available_quantity"] == "15.000"

    with Session(db_engine) as db:
        count = db.scalar(
            select(func.count()).select_from(StockTransaction)
        )

    assert count == 1


def test_reusing_refill_key_with_different_quantity_is_rejected(
    stock_dose,
):
    client, _, patient, _, prescription_item_id = stock_dose

    key = uuid4()

    first = refill(
        client,
        patient,
        prescription_item_id,
        quantity="10",
        key=key,
    )

    second = refill(
        client,
        patient,
        prescription_item_id,
        quantity="20",
        key=key,
    )

    assert first.status_code == 200, first.text
    assert second.status_code == 409

    result = get_stock(client, patient)

    assert result.json()["items"][0]["available_quantity"] == "10.000"


def test_taken_dose_deducts_stock(stock_dose, db_engine):
    client, _, patient, dose_id, prescription_item_id = stock_dose

    added = refill(
        client,
        patient,
        prescription_item_id,
        quantity="10",
    )

    assert added.status_code == 200, added.text

    response = act(client, patient, dose_id, "taken")

    assert response.status_code == 200, response.text

    result = get_stock(client, patient)

    assert result.status_code == 200
    assert result.json()["items"][0]["available_quantity"] == "9.000"

    with Session(db_engine) as db:
        transactions = db.scalars(
            select(StockTransaction)
        ).all()

        assert len(transactions) == 2

        refill_transaction = next(
            t for t in transactions
            if t.transaction_type == "refill"
        )

        consumption = next(
            t for t in transactions
            if t.transaction_type == "consumption"
        )

        assert refill_transaction.quantity == 10
        assert consumption.quantity == 1
        assert consumption.dose_event_id == dose_id


def test_skipped_dose_does_not_deduct_stock(stock_dose):
    client, _, patient, dose_id, prescription_item_id = stock_dose

    added = refill(
        client,
        patient,
        prescription_item_id,
        quantity="10",
    )

    assert added.status_code == 200

    response = act(client, patient, dose_id, "skipped")

    assert response.status_code == 200, response.text

    result = get_stock(client, patient)

    assert result.json()["items"][0]["available_quantity"] == "10.000"


def test_snoozed_dose_does_not_deduct_stock(stock_dose):
    client, _, patient, dose_id, prescription_item_id = stock_dose

    added = refill(
        client,
        patient,
        prescription_item_id,
        quantity="10",
    )

    assert added.status_code == 200

    response = act(client, patient, dose_id, "snoozed")

    assert response.status_code == 200, response.text

    result = get_stock(client, patient)

    assert result.json()["items"][0]["available_quantity"] == "10.000"


def test_stock_history_contains_refill(stock_dose):
    client, _, patient, _, prescription_item_id = stock_dose

    added = refill(
        client,
        patient,
        prescription_item_id,
        quantity="25",
    )

    assert added.status_code == 200

    response = client.get(
        f'/api/v1/patients/{patient["id"]}/stock/'
        f'{prescription_item_id}/transactions'
    )

    assert response.status_code == 200

    transactions = response.json()["items"]

    assert len(transactions) == 1
    assert transactions[0]["transaction_type"] == "refill"
    assert transactions[0]["quantity"] == "25.000"
