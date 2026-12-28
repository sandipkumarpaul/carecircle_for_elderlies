"""Explicitly SYNTHETIC training data"""
import random
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.ml import features

ZONE = ZoneInfo('Asia/Dhaka')
GRACE = timedelta(minutes=30)
LEAD = timedelta(minutes=60)
HOURS = (8, 13, 20)
START = datetime(2026, 1, 5, tzinfo=timezone.utc)
WARM_UP_DAYS = features.WINDOW_DAYS


def simulate(seed: int, patients: int, days: int):
    """Yield one example per dose after the warm-up: (scheduled_at, feature dict, at_risk label 0/1)"""
    rng = random.Random(seed)
    for _ in range(patients):
        habit = rng.betavariate(6, 2)
        evening_penalty = rng.uniform(0.0, 0.2)
        after_miss_penalty = rng.uniform(0.05, 0.25)
        late_chance = rng.uniform(0.05, 0.35)
        history, previous_taken = [], True
        doses_per_day = rng.choice((2, 3))
        for day in range(days):
            for hour in HOURS[:doses_per_day] if doses_per_day == 3 else (HOURS[0], HOURS[2]):
                scheduled = (START + timedelta(days=day)).astimezone(ZONE).replace(hour=hour, minute=0, second=0, microsecond=0)
                scheduled = scheduled.astimezone(timezone.utc)
                cutoff = scheduled - LEAD
                chance = habit - (evening_penalty if hour >= features.EVENING_HOUR else 0) - (0 if previous_taken else after_miss_penalty)
                taken = rng.random() < min(0.98, max(0.02, chance))
                answered = None
                if taken:
                    late = rng.random() < late_chance
                    answered = scheduled + (GRACE + timedelta(minutes=rng.randint(5, 90)) if late else timedelta(minutes=rng.randint(0, 25)))
                dose = features.PastDose(scheduled, scheduled + GRACE, answered)
                if day >= WARM_UP_DAYS:
                    values = features.compute(history, scheduled, ZONE, cutoff)
                    if values is not None:
                        yield scheduled, values, int(not (answered is not None and answered <= dose.grace_until))
                history.append(dose)
                previous_taken = taken
