"""
Daily usage limits for the actions that spend model credit, so a deployment with open sign-up
has a bounded cost: questions (each calls the LLM), and uploads, retries and source syncs (each
embeds text). Every action has a limit per account per UTC day and a total for all accounts per
day, so opening many accounts doesn't raise the ceiling. 0 means no limit.

Counters live in Redis under keys that contain the date, so they reset at midnight UTC and
expire on their own. Like the login rate limiter this fails OPEN: if Redis is unreachable the
action is allowed (and logged), since ingestion and syncs are already down without Redis.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from enum import StrEnum
from functools import lru_cache
from typing import Any

logger = logging.getLogger(__name__)

KEY_TTL_SECONDS = 2 * 24 * 3600  # a day's counters outlive the day, then disappear


class Action(StrEnum):
    QUESTION = "questions"
    UPLOAD = "uploads"
    SOURCE_SYNC = "source_syncs"


NOUNS = {Action.QUESTION: "question", Action.UPLOAD: "upload", Action.SOURCE_SYNC: "source sync"}


def _count(n: int, action: Action) -> str:
    return f"{n} {NOUNS[action]}{'' if n == 1 else 's'}"


@dataclass(frozen=True)
class Limit:
    per_user: int = 0
    total: int = 0


@dataclass(frozen=True)
class ActionUsage:
    used: int
    limit: int | None  # None: no per-account limit for this user


class QuotaExceeded(Exception):
    def __init__(self, message: str, retry_after: int):
        super().__init__(message)
        self.retry_after = retry_after


class Quotas:
    def __init__(
        self,
        client: Any,
        limits: dict[Action, Limit],
        exempt_emails: set[str] = frozenset(),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.client = client
        self.limits = limits
        self.exempt = {e.strip().lower() for e in exempt_emails if e.strip()}
        self.clock = clock

    # ------------------------------------------------------------------ helpers
    def _day(self) -> tuple[str, int, datetime]:
        """Today's date (UTC), seconds until midnight UTC, and that midnight."""
        now = self.clock()
        midnight = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=UTC)
        return now.date().isoformat(), max(int((midnight - now).total_seconds()), 1), midnight

    @staticmethod
    def _user_key(action: Action, user_id: uuid.UUID, day: str) -> str:
        return f"quota:{action}:user:{user_id}:{day}"

    @staticmethod
    def _total_key(action: Action, day: str) -> str:
        return f"quota:{action}:total:{day}"

    def _incr(self, key: str) -> int:
        pipe = self.client.pipeline()
        pipe.incr(key)
        pipe.expire(key, KEY_TTL_SECONDS)
        count, _ = pipe.execute()
        return int(count)

    def _applies(self, email: str, action: Action) -> Limit | None:
        limit = self.limits.get(action)
        if limit is None or (not limit.per_user and not limit.total) or email.lower() in self.exempt:
            return None
        return limit

    # ------------------------------------------------------------------ API
    def consume(self, user_id: uuid.UUID, email: str, action: Action) -> None:
        """Count one `action` for this user, or raise QuotaExceeded if a daily limit is reached."""
        limit = self._applies(email, action)
        if limit is None:
            return
        day, retry_after, _ = self._day()
        user_key, total_key = self._user_key(action, user_id, day), self._total_key(action, day)
        try:
            if limit.per_user and self._incr(user_key) > limit.per_user:
                raise QuotaExceeded(
                    f"You've reached today's limit of {_count(limit.per_user, action)}. It resets at midnight UTC.",
                    retry_after,
                )
            if limit.total and self._incr(total_key) > limit.total:
                if limit.per_user:
                    self.client.decr(user_key)  # the shared limit was hit, so don't charge this user
                raise QuotaExceeded(
                    f"This demo has reached its daily limit of {NOUNS[action]}s for all accounts. "
                    "Please try again after midnight UTC.",
                    retry_after,
                )
        except QuotaExceeded:
            raise
        except Exception:  # noqa: BLE001
            logger.warning("Usage limits unavailable; allowing the %s", action, exc_info=True)

    def refund(self, user_id: uuid.UUID, email: str, action: Action) -> None:
        """Undo one consume() whose action was rejected or did nothing (e.g. a duplicate upload)."""
        limit = self._applies(email, action)
        if limit is None:
            return
        day, _, _ = self._day()
        try:
            if limit.per_user:
                self.client.decr(self._user_key(action, user_id, day))
            if limit.total:
                self.client.decr(self._total_key(action, day))
        except Exception:  # noqa: BLE001
            logger.warning("Usage limits unavailable; could not refund the %s", action, exc_info=True)

    def usage(self, user_id: uuid.UUID, email: str) -> tuple[dict[Action, ActionUsage], datetime]:
        """What this user has used today per action, and when the counters reset."""
        day, _, midnight = self._day()
        actions = list(Action)
        try:
            raw = self.client.mget([self._user_key(a, user_id, day) for a in actions])
        except Exception:  # noqa: BLE001
            logger.warning("Usage limits unavailable; reporting no usage", exc_info=True)
            raw = [None] * len(actions)
        out = {}
        for action, value in zip(actions, raw):
            limit = self._applies(email, action)
            per_user = limit.per_user if limit and limit.per_user else None
            used = int(value or 0)
            out[action] = ActionUsage(used=min(used, per_user) if per_user else used, limit=per_user)
        return out, midnight


@lru_cache(maxsize=1)
def get_quotas() -> Quotas:
    import redis

    from api.core.config import app_config as c

    return Quotas(
        redis.Redis.from_url(c.REDIS_URL, socket_timeout=1, socket_connect_timeout=1),
        limits={
            Action.QUESTION: Limit(c.QUOTA_QUESTIONS_PER_USER, c.QUOTA_QUESTIONS_TOTAL),
            Action.UPLOAD: Limit(c.QUOTA_UPLOADS_PER_USER, c.QUOTA_UPLOADS_TOTAL),
            Action.SOURCE_SYNC: Limit(c.QUOTA_SOURCE_SYNCS_PER_USER, c.QUOTA_SOURCE_SYNCS_TOTAL),
        },
        exempt_emails=set(c.QUOTA_EXEMPT_EMAILS.split(",")),
    )
