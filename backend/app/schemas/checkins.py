"""Request schemas for daily check-ins."""

from pydantic import Field

from app.schemas.contracts import Contract


class DailyCheckinInput(Contract):
    response: str = Field(min_length=1, max_length=500)