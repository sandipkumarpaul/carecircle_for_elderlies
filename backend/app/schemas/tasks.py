"""Validated input for CC-19. Authorization lives in the controller and service."""
from datetime import datetime

from pydantic import Field, field_validator, model_validator

from app.schemas.contracts import Contract


class TaskFields(Contract):
    @field_validator('title', 'notes', check_fields=False)
    @classmethod
    def trimmed(cls, value):
        return value.strip() if value is not None else None

    @field_validator('due_local', check_fields=False)
    @classmethod
    def local_minutes(cls, value):
        # The due time is a wall-clock time in the patient's timezone, which the server applies.
        if value is not None and value.tzinfo is not None:
            raise ValueError('Send the local time without an offset, e.g. 2026-12-28T17:00')
        return value.replace(second=0, microsecond=0) if value else None


class TaskCreate(TaskFields):
    title: str = Field(min_length=1, max_length=200, pattern=r'\S')
    notes: str | None = Field(default=None, max_length=1000)
    due_local: datetime | None = None


class TaskUpdate(TaskFields):
    """Only the fields that are sent change; notes and due_local may be sent as null to clear them."""
    title: str = Field(default='', min_length=1, max_length=200, pattern=r'\S')
    notes: str | None = Field(default=None, max_length=1000)
    due_local: datetime | None = None

    @model_validator(mode='after')
    def something_to_change(self):
        if not self.model_fields_set:
            raise ValueError('Provide at least one field to update')
        return self
