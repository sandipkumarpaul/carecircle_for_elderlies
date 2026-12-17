"""Validated input for CC-16 SOS and health card. Authorization lives in the controller."""
from typing import Literal
from uuid import UUID

from pydantic import EmailStr, Field, field_validator, model_validator

from app.schemas.contracts import Contract

BloodGroup = Literal['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-']
MAX_CONTACTS = 3
DEFAULT_ESCALATION_MINUTES = 5


class EmergencyProfileInput(Contract):
    blood_group: BloodGroup | None = None
    conditions: str | None = Field(default=None, max_length=500)
    share_card_with_contacts: bool = False
    escalation_minutes: int = Field(default=DEFAULT_ESCALATION_MINUTES, ge=1, le=60)

    @field_validator('conditions')
    @classmethod
    def blank_is_none(cls, value):
        return (value.strip() or None) if value is not None else None


class EmergencyContactInput(Contract):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr = Field(max_length=254)
    relationship: str = Field(min_length=1, max_length=60)
    consent: Literal[True]  # the contact agreed to receive SOS emails

    @field_validator('name', 'relationship')
    @classmethod
    def not_blank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('This field is required')
        return value


class SosInput(Contract):
    """One SOS press. client_key makes a retried press idempotent."""
    client_key: UUID
    share_location: bool = False
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    accuracy_m: int | None = Field(default=None, ge=0, le=100000)

    @model_validator(mode='after')
    def location_needs_consent(self):
        given = [self.latitude is not None, self.longitude is not None]
        if self.share_location and not all(given):
            raise ValueError('Sharing location needs both latitude and longitude')
        if not self.share_location and (any(given) or self.accuracy_m is not None):
            raise ValueError('Location is only accepted with explicit consent to share it')
        return self
