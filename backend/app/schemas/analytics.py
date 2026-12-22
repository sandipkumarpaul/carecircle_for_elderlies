"""CC-10 request schemas."""
from datetime import date

from app.schemas.contracts import Contract


class DigestRequest(Contract):
    # Monday (patient local date) of the completed week; omitted means the most recent completed week.
    week_start: date | None = None
