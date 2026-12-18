"""Request schemas for dose confirmation."""

from typing import Literal
from uuid import UUID

from pydantic import Field

from app.schemas.contracts import Contract


class AdherenceActionInput(Contract):
    action: Literal["taken", "skipped", "snoozed"]
    idempotency_key: UUID