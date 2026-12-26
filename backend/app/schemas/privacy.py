"""Validated input for CC-20. Authorization lives in the controller and service."""
from typing import Literal

from pydantic import Field

from app.schemas.contracts import Contract


class ExportInput(Contract):
    expires_in_hours: int = Field(default=24, ge=1, le=72)


class ErasureInput(Contract):
    confirm_name: str = Field(min_length=1, max_length=100)  # must equal the patient's display name
    understood: Literal[True]
