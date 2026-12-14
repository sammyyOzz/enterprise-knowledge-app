import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import api.auth.deps as deps
from api.services.quotas import KEY_TTL_SECONDS, Action, Limit, QuotaExceeded, Quotas

ALICE, BOB = uuid.uuid4(), uuid.uuid4()
NOON = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


class FakeRedis:
    def __init__(self):
        self.counts, self.ttls, self.calls = {}, {}, 0

    def pipeline(self):
        outer = self

        class Pipe:
            def __init__(self):
                self.ops = []

            def incr(self, key):
                self.ops.append(("incr", key))

            def expire(self, key, seconds):
                self.ops.append(("expire", key, seconds))

            def execute(self):
                out = []
                for op in self.ops:
                    if op[0] == "incr":
                        outer.counts[op[1]] = outer.counts.get(op[1], 0) + 1
                        out.append(outer.counts[op[1]])
                    else:
                        outer.ttls[op[1]] = op[2]
                        out.append(True)
                return out

        self.calls += 1
        return Pipe()

    def decr(self, key):
        self.calls += 1
        self.counts[key] = self.counts.get(key, 0) - 1

    def mget(self, keys):
        self.calls += 1
        return [str(self.counts[k]) if k in self.counts else None for k in keys]


class BrokenRedis:
    def pipeline(self):
        raise ConnectionError("redis down")

    def decr(self, key):
        raise ConnectionError("redis down")

    def mget(self, keys):
        raise ConnectionError("redis down")


def make(per_user=3, total=0, exempt=(), clock=lambda: NOON, redis=None):
    redis = redis if redis is not None else FakeRedis()
    limits = {action: Limit(per_user, total) for action in Action}
    return Quotas(redis, limits, set(exempt), clock=clock), redis


def attempts(quotas, user_id, n, action=Action.QUESTION, email="a@example.com"):
    results = []
    for _ in range(n):
        try:
            quotas.consume(user_id, email, action)
            results.append(True)
        except QuotaExceeded:
            results.append(False)
    return results


# ------------------------------------------------------------------ per-account limit
def test_blocks_after_the_daily_limit_and_says_when_it_resets():
    quotas, _ = make(per_user=3)
    assert attempts(quotas, ALICE, 5) == [True, True, True, False, False]
    with pytest.raises(QuotaExceeded) as exc:
        quotas.consume(ALICE, "a@example.com", Action.QUESTION)
    assert "3 questions" in str(exc.value) and "midnight UTC" in str(exc.value)
    assert exc.value.retry_after == 12 * 3600  # noon to midnight UTC


def test_message_uses_the_singular_for_a_limit_of_one():
    quotas, _ = make(per_user=1)
    quotas.consume(ALICE, "a@example.com", Action.SOURCE_SYNC)
    with pytest.raises(QuotaExceeded, match="limit of 1 source sync\\."):
        quotas.consume(ALICE, "a@example.com", Action.SOURCE_SYNC)


def test_limits_are_per_account_and_per_action():
    quotas, _ = make(per_user=1)
    assert attempts(quotas, ALICE, 2) == [True, False]
    assert attempts(quotas, BOB, 1) == [True]
    assert attempts(quotas, ALICE, 1, action=Action.UPLOAD) == [True]


def test_counters_start_again_the_next_utc_day_and_expire():
    now = {"t": NOON}
    quotas, redis = make(per_user=1, clock=lambda: now["t"])
    assert attempts(quotas, ALICE, 2) == [True, False]
    now["t"] = NOON + timedelta(days=1)
    assert attempts(quotas, ALICE, 1) == [True]
    assert redis.ttls and all(ttl == KEY_TTL_SECONDS for ttl in redis.ttls.values())


# ------------------------------------------------------------------ shared limit
def test_total_limit_caps_all_accounts_together():
    quotas, _ = make(per_user=5, total=3)
    assert attempts(quotas, ALICE, 2) == [True, True]
    assert attempts(quotas, BOB, 2) == [True, False]
    with pytest.raises(QuotaExceeded, match="all accounts"):
        quotas.consume(uuid.uuid4(), "c@example.com", Action.QUESTION)


def test_hitting_the_total_limit_does_not_use_up_the_accounts_own_allowance():
    quotas, _ = make(per_user=5, total=1)
    assert attempts(quotas, ALICE, 1) == [True]
    assert attempts(quotas, BOB, 3) == [False, False, False]
    usage, _ = quotas.usage(BOB, "b@example.com")
    assert usage[Action.QUESTION].used == 0


# ------------------------------------------------------------------ exemptions, no limits
def test_exempt_accounts_are_never_counted_or_blocked():
    quotas, redis = make(per_user=1, total=1, exempt={"Owner@Example.com "})
    assert attempts(quotas, ALICE, 5, email="owner@example.com") == [True] * 5
    assert redis.calls == 0
    usage, _ = quotas.usage(ALICE, "owner@example.com")
    assert usage[Action.QUESTION].limit is None


def test_zero_means_no_limit_and_no_redis_traffic():
    quotas, redis = make(per_user=0, total=0)
    assert attempts(quotas, ALICE, 10) == [True] * 10
    assert redis.calls == 0


# ------------------------------------------------------------------ refunds
def test_refund_gives_the_allowance_back_to_the_account_and_the_total():
    quotas, _ = make(per_user=1, total=1)
    quotas.consume(ALICE, "a@example.com", Action.UPLOAD)
    quotas.refund(ALICE, "a@example.com", Action.UPLOAD)
    assert attempts(quotas, BOB, 1, action=Action.UPLOAD) == [True]  # total freed
    quotas.refund(BOB, "b@example.com", Action.UPLOAD)
    assert attempts(quotas, ALICE, 1, action=Action.UPLOAD) == [True]  # Alice's own freed


# ------------------------------------------------------------------ Redis down
def test_fails_open_when_redis_is_down():
    quotas, _ = make(per_user=1, total=1, redis=BrokenRedis())
    assert attempts(quotas, ALICE, 3) == [True, True, True]
    quotas.refund(ALICE, "a@example.com", Action.QUESTION)  # must not raise
    usage, _ = quotas.usage(ALICE, "a@example.com")
    assert usage[Action.QUESTION].used == 0


# ------------------------------------------------------------------ usage report
def test_usage_reports_use_limits_and_reset_time():
    quotas, _ = make(per_user=2)
    attempts(quotas, ALICE, 5)  # 3 over the limit
    attempts(quotas, ALICE, 1, action=Action.UPLOAD)
    usage, resets_at = quotas.usage(ALICE, "a@example.com")
    assert (usage[Action.QUESTION].used, usage[Action.QUESTION].limit) == (2, 2)  # capped at the limit
    assert (usage[Action.UPLOAD].used, usage[Action.SOURCE_SYNC].used) == (1, 0)
    assert resets_at == datetime(2026, 12, 15, tzinfo=UTC)


# ------------------------------------------------------------------ HTTP layer
def test_charge_quota_answers_429_with_retry_after(monkeypatch):
    quotas, _ = make(per_user=1)
    monkeypatch.setattr(deps, "get_quotas", lambda: quotas)
    user = SimpleNamespace(id=ALICE, email="a@example.com")
    deps.charge_quota(user, Action.QUESTION)
    with pytest.raises(HTTPException) as exc:
        deps.charge_quota(user, Action.QUESTION)
    assert exc.value.status_code == 429
    assert exc.value.headers == {"Retry-After": str(12 * 3600)}
    assert "today's limit" in exc.value.detail


def test_usage_endpoint(monkeypatch):
    import api.routers.auth as auth_router
    from api.app import app

    quotas, _ = make(per_user=2)
    quotas.consume(ALICE, "a@example.com", Action.QUESTION)
    monkeypatch.setattr(auth_router, "get_quotas", lambda: quotas)
    app.dependency_overrides[deps.current_user] = lambda: SimpleNamespace(id=ALICE, email="a@example.com")
    try:
        body = TestClient(app).get("/auth/usage").json()
    finally:
        app.dependency_overrides.clear()
    assert body["questions"] == {"used": 1, "limit": 2}
    assert body["uploads"] == {"used": 0, "limit": 2}
    assert body["resets_at"].startswith("2026-12-15T00:00:00")
