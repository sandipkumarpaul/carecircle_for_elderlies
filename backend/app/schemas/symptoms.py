"""Validated input for CC-13 symptom diary. Authorization lives in the controller."""
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, field_validator

from app.schemas.contracts import Contract

Severity = Literal['mild', 'moderate', 'severe']
MIN_WINDOW_DAYS = 1
MAX_WINDOW_DAYS = 90
DEFAULT_WINDOW_DAYS = 14


class SymptomCreate(Contract):
    occurred_at: AwareDatetime
    description: str = Field(min_length=1, max_length=500)
    severity: Severity
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator('description')
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError('Describe the symptom')
        return value

    @field_validator('notes')
    @classmethod
    def blank_notes_are_none(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class AssociationInput(Contract):
    """Flag one candidate prescription item as a possible association, or clear with null."""
    related_item_id: UUID | None


class SymptomSettingsInput(Contract):
    association_window_days: int = Field(ge=MIN_WINDOW_DAYS, le=MAX_WINDOW_DAYS)
