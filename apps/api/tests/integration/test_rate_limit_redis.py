import socket
import time
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from log_helpers import LogReader
from redis.asyncio import Redis

from misura.core.errors import RateLimitExceededError
from misura.core.rate_limit import RateLimit, RateLimiter

# arq が使う DB 0 とは別の番号。終わったら、この番号の rate limit のキーだけを消す
_REDIS_URL = "redis://localhost:6379/15"
_USER_ID = UUID("11111111-1111-4111-8111-111111111111")
_KEY_PREFIX = "misura:ratelimit"

pytestmark = pytest.mark.integration


def _redis_is_reachable() -> bool:
    try:
        with socket.create_connection(("localhost", 6379), timeout=1):
            return True
    except OSError:
        return False


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    if not _redis_is_reachable():
        pytest.skip("Redis is not reachable at localhost:6379")
    client = Redis.from_url(_REDIS_URL)
    await _delete_rate_limit_keys(client)
    yield client
    await _delete_rate_limit_keys(client)
    await client.aclose()


async def _delete_rate_limit_keys(client: Redis) -> None:
    async for key in client.scan_iter(match=f"{_KEY_PREFIX}*"):
        await client.delete(key)


def _unavailable_events(log_lines: LogReader) -> list[str]:
    # coredis も、再接続の試行を、同じ handler に出す。その行は、数えない
    return [entry["event"] for entry in log_lines() if entry["event"] == "rate_limit_unavailable"]


def _rule() -> RateLimit:
    return RateLimit(name=f"it-{uuid4().hex[:8]}", windows=("3/minute", "10/hour"))


async def test_the_limit_is_counted_in_redis(redis: Redis) -> None:
    limiter = RateLimiter.from_redis_url(_REDIS_URL)
    rule = _rule()

    for _ in range(3):
        await limiter.check(rule, _USER_ID)
    with pytest.raises(RateLimitExceededError) as raised:
        await limiter.check(rule, _USER_ID)

    assert 1 <= raised.value.retry_after_seconds <= 60


async def test_the_keys_are_under_the_misura_prefix_and_name_the_rule_and_the_user(
    redis: Redis,
) -> None:
    limiter = RateLimiter.from_redis_url(_REDIS_URL)
    rule = _rule()

    await limiter.check(rule, _USER_ID)

    keys = [key.decode() async for key in redis.scan_iter(match=f"{_KEY_PREFIX}*")]
    assert keys
    assert all(rule.name in key and str(_USER_ID) in key for key in keys)
    assert [key async for key in redis.scan_iter(match="LIMITS*")] == []


async def test_requests_pass_when_nothing_listens_on_the_port(log_lines: LogReader) -> None:
    limiter = RateLimiter.from_redis_url("redis://127.0.0.1:6390/15")

    await limiter.check(_rule(), _USER_ID)

    assert _unavailable_events(log_lines) == ["rate_limit_unavailable"]


async def test_requests_pass_quickly_when_redis_does_not_respond(log_lines: LogReader) -> None:
    # 10.255.255.1 は、応答が返らないアドレス(試作で、待ち続けることを確かめた)
    limiter = RateLimiter.from_redis_url("redis://10.255.255.1:6379/15")

    started = time.monotonic()
    await limiter.check(_rule(), _USER_ID)

    assert time.monotonic() - started < 2
    assert _unavailable_events(log_lines) == ["rate_limit_unavailable"]
