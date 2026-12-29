
"""Validation schemas for medicine stock and refills."""

from decimal import Decimal
from uuid import UUID

from pydantic import Field

from app.schemas.contracts import Contract


class RefillInput(Contract):
    quantity: Decimal = Field(gt=0)
    low_stock_threshold: Decimal | None = Field(
        default=None,
        ge=0,
    )
    idempotency_key: UUID
    note: str | None = Field(
        default=None,
        max_length=500,
    )
