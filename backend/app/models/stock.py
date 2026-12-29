"""Stores medicine stock balances and stock movement history."""
from decimal import Decimal
from datetime import datetime

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.identity import Base, Entity, UTCDateTime


class MedicineStock(Entity, Base):
    __tablename__ = "medicine_stocks"

    __table_args__ = (
        UniqueConstraint(
            "prescription_item_id",
            name="uq_stock_prescription_item",
        ),
    )

    patient_id: Mapped[str] = mapped_column(
        ForeignKey("patients.id"),
        index=True,
    )

    prescription_item_id: Mapped[str] = mapped_column(
        ForeignKey("prescription_items.id"),
        nullable=False,
    )

    # The quantity below which the stock is considered low.
    low_stock_threshold: Mapped[Decimal] = mapped_column(
        Numeric(10, 3),
        default=0,
        server_default="0",
    )


class StockTransaction(Entity, Base):
    __tablename__ = "stock_transactions"

    __table_args__ = (
        UniqueConstraint(
            "dose_event_id",
            name="uq_stock_transaction_dose",
        ),
        UniqueConstraint(
            "idempotency_key",
            name="uq_stock_transaction_idempotency",
        ),
        CheckConstraint(
            "transaction_type IN ('refill', 'consumption')",
            name="ck_stock_transaction_type",
        ),
        CheckConstraint(
            "quantity > 0",
            name="ck_stock_transaction_quantity",
        ),
    )

    patient_id: Mapped[str] = mapped_column(
        ForeignKey("patients.id"),
        index=True,
    )

    stock_id: Mapped[str] = mapped_column(
        ForeignKey("medicine_stocks.id"),
        index=True,
    )

    transaction_type: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )

    quantity: Mapped[Decimal] = mapped_column(
        Numeric(10, 3),
        nullable=False,
    )

    # Only automatic consumption transactions have a dose event.
    dose_event_id: Mapped[str | None] = mapped_column(
        ForeignKey("dose_events.id"),
        nullable=True,
    )

    actor_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"),
        nullable=True,
    )

    idempotency_key: Mapped[str | None] = mapped_column(
        CHAR(36),
        nullable=True,
    )

    recorded_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
    )

    note: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )