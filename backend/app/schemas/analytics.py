"""CC-10 request schemas."""
from datetime import date

from pydantic import Field

from app.schemas.contracts import Contract


class DigestRequest(Contract):
    # Monday (patient local date) of the completed week; omitted means the most recent completed week.
    week_start: date | None = None


class SummaryRequest(Contract):
    # Patient-local days [period_start, period_end). Both omitted: the last 30 days including today.
    period_start: date | None = None
    period_end: date | None = None


class ShareRequest(Contract):
    expires_in_hours: int = Field(default=24, ge=1, le=168)
