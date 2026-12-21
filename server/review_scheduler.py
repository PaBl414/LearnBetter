"""Pinned FSRS-6 adapter and civil-day boundaries."""

from functools import lru_cache
import json
from datetime import datetime, time, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from fsrs import Card, Rating, Scheduler


VERSION = "fsrs-6/py-fsrs-6.0.0/default-21/v1"
PARAMETERS = (
    0.2172, 1.1771, 3.2602, 16.1507, 7.0114, 0.57, 2.0966, 0.0069, 1.5261,
    0.112, 1.0178, 1.849, 0.1133, 0.3127, 2.2934, 0.2191, 3.0004,
    0.7536, 0.3332, 0.1437, 0.2,
)
@lru_cache(maxsize=3)
def scheduler(retention=90):
    return Scheduler(parameters=PARAMETERS, desired_retention=retention / 100,
                     learning_steps=(timedelta(minutes=1), timedelta(minutes=10)),
                     relearning_steps=(timedelta(minutes=10),), enable_fuzzing=False)


SCHEDULER = scheduler()


def retention_setting(db):
    row = db.execute("SELECT value FROM study_setting WHERE key='retention'").fetchone()
    return json.loads(row[0]) if row else {"retention": 90, "retention_version": 0}


def algorithm(config):
    version = config.get("retention_version", 0)
    return VERSION if not version else f"{VERSION}/retention-{config['retention']}-{version}"


class ReviewCard(Card):
    def get_retrievability(self, *, scheduler_parameters, current_datetime):
        # FSRS 6.0.0 calls this older Card API for late relearning reviews.
        return SCHEDULER.get_card_retrievability(self, current_datetime=current_datetime)


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def day_bounds(instant, zone):
    local = ZoneInfo(zone)
    today = instant.astimezone(local).date()
    return tuple(datetime.combine(today + timedelta(days=offset), time.min, tzinfo=local).astimezone(timezone.utc)
                 for offset in (0, 1))


def schedule(card_id, previous, rating, instant, retention=90):
    card = ReviewCard(**vars(Card.from_dict(previous))) if previous is not None else ReviewCard(
        card_id=int(UUID(card_id).hex[:15], 16), due=instant
    )
    updated, _ = scheduler(retention).review_card(card, Rating(rating), review_datetime=instant)
    return updated.to_dict()
