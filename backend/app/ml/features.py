"""Past-only features for one upcoming dose"""
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

FEATURES = ('adherence_7d', 'adherence_same_hour_14d', 'miss_streak', 'late_share_7d', 'evening_dose')
WINDOW_DAYS = 14
EVENING_HOUR = 18
MIN_HISTORY = 5


@dataclass(frozen=True)
class PastDose:
    scheduled_at: datetime
    grace_until: datetime
    answered_at: datetime | None


def smoothed(part: float, whole: float) -> float:
    """(part+1)/(whole+2): a patient with no history starts at 0.5 instead of dividing by zero"""
    return (part + 1) / (whole + 2)


def compute(past: list[PastDose], scheduled_at: datetime, zone: ZoneInfo, cutoff: datetime) -> dict[str, float] | None:
    """The feature values, or None when there is too little past to say anything (fewer than MIN_HISTORY doses)"""
    known = sorted((d for d in past if d.grace_until <= cutoff and cutoff - timedelta(days=WINDOW_DAYS) <= d.scheduled_at),
                   key=lambda d: (d.scheduled_at, d.grace_until))
    if len(known) < MIN_HISTORY:
        return None
    taken = lambda d: d.answered_at is not None and d.answered_at <= cutoff  # noqa: E731  (known at the cutoff)
    week = [d for d in known if d.scheduled_at >= cutoff - timedelta(days=7)]
    hour = scheduled_at.astimezone(zone).hour
    same_hour = [d for d in known if d.scheduled_at.astimezone(zone).hour == hour]
    streak = 0
    for d in reversed(known):
        if taken(d):
            break
        streak += 1
        if streak == 5:
            break
    week_taken = [d for d in week if taken(d)]
    late = sum(1 for d in week_taken if d.answered_at > d.grace_until)
    return {
        'adherence_7d': smoothed(len(week_taken), len(week)),
        'adherence_same_hour_14d': smoothed(sum(1 for d in same_hour if taken(d)), len(same_hour)),
        'miss_streak': float(streak),
        'late_share_7d': (late + 0.5) / (len(week_taken) + 1),
        'evening_dose': 1.0 if hour >= EVENING_HOUR else 0.0,
    }


def vector(values: dict[str, float]) -> list[float]:
    return [values[name] for name in FEATURES]


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z)) if z >= 0 else math.exp(z) / (1 + math.exp(z))
