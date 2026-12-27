import asyncio
import time
from collections.abc import Callable
from uuid import UUID

import pytest
from limits.aio.storage import MemoryStorage
from log_helpers import LogReader

from misura.core import rate_limit as rate_limit_module
from misura.core.errors import RateLimitExceededError
from misura.core.rate_limit import RateLimit, RateLimiter

USER_A = UUID("11111111-1111-4111-8111-111111111111")
USER_B = UUID("22222222-2222-4222-8222-222222222222")
_PER_MINUTE = RateLimit(name="per-minute", windows=("3/minute",))
_TWO_WINDOWS = RateLimit(name="two-windows", windows=("2/minute", "3/hour"))
_START = 1_800_000_000.0


class _Clock:
    """`limits` の MemoryStorage が読む `time.time` を、止めた時計に替える。"""

    def __init__(self) -> None:
        self.now = _START

    def advance(self, seconds: float) -> None:
        self.now += seconds

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    fake = _Clock()
    monkeypatch.setattr(time, "time", fake)
    return fake


class _FailingStorage(MemoryStorage):
    """Redis に繋がらないときのように、数える操作がすべて失敗する保存先。"""

    async def acquire_entry(self, *args: object, **kwargs: object) -> bool:
        raise ConnectionError("redis is down")

    async def get_moving_window(self, *args: object, **kwargs: object) -> tuple[float, int]:
        raise ConnectionError("redis is down")


class _HangingStorage(MemoryStorage):
    """Redis が応答しないときのように、数える操作が終わらない保存先。"""

    async def acquire_entry(self, *args: object, **kwargs: object) -> bool:
        await asyncio.sleep(30)
        return True

    async def get_moving_window(self, *args: object, **kwargs: object) -> tuple[float, int]:
        await asyncio.sleep(30)
        return (0.0, 0)


async def _exhaust(limiter: RateLimiter, rule: RateLimit, user_id: UUID, times: int) -> None:
    for _ in range(times):
        await limiter.check(rule, user_id)


async def _retry_after(limiter: RateLimiter, rule: RateLimit, user_id: UUID = USER_A) -> int:
    with pytest.raises(RateLimitExceededError) as raised:
        await limiter.check(rule, user_id)
    return raised.value.retry_after_seconds


@pytest.mark.parametrize(
    "window",
    [
        "10/minut",  # 単位の綴りの誤り
        "abc",
        "",
        "0/minute",  # 1 回も通さない上限は、設定の誤り
        "10/minute;5/hour",  # 2 つ目の上限は、黙って無視される
    ],
)
def test_a_rate_limit_rejects_an_invalid_window_when_it_is_created(window: str) -> None:
    with pytest.raises(ValueError):
        RateLimit(name="invalid", windows=(window,))


def test_a_rate_limit_needs_at_least_one_window() -> None:
    with pytest.raises(ValueError):
        RateLimit(name="empty", windows=())


def test_a_rate_limit_needs_a_name() -> None:
    with pytest.raises(ValueError):
        RateLimit(name="", windows=("3/minute",))


def test_a_rate_limit_with_valid_windows_is_created() -> None:
    rule = RateLimit(name="valid", windows=("10/minute", "200/hour"))

    assert rule.name == "valid"
    assert rule.windows == ("10/minute", "200/hour")


async def test_requests_within_the_limit_are_allowed() -> None:
    limiter = RateLimiter(MemoryStorage())

    await _exhaust(limiter, _PER_MINUTE, USER_A, 3)


async def test_the_request_over_the_limit_is_rejected() -> None:
    limiter = RateLimiter(MemoryStorage())
    await _exhaust(limiter, _PER_MINUTE, USER_A, 3)

    with pytest.raises(RateLimitExceededError):
        await limiter.check(_PER_MINUTE, USER_A)


async def test_retry_after_is_the_seconds_until_the_oldest_request_leaves_the_window(
    clock: _Clock,
) -> None:
    limiter = RateLimiter(MemoryStorage())
    await _exhaust(limiter, _PER_MINUTE, USER_A, 3)
    clock.advance(20)

    assert await _retry_after(limiter, _PER_MINUTE) == 40


async def test_retry_after_is_rounded_up_to_whole_seconds(clock: _Clock) -> None:
    limiter = RateLimiter(MemoryStorage())
    await _exhaust(limiter, _PER_MINUTE, USER_A, 3)
    clock.advance(20.4)

    assert await _retry_after(limiter, _PER_MINUTE) == 40


async def test_requests_are_allowed_again_when_the_window_has_passed(clock: _Clock) -> None:
    limiter = RateLimiter(MemoryStorage())
    await _exhaust(limiter, _PER_MINUTE, USER_A, 3)
    clock.advance(61)

    await limiter.check(_PER_MINUTE, USER_A)


async def test_the_hour_window_can_be_the_one_that_rejects(clock: _Clock) -> None:
    limiter = RateLimiter(MemoryStorage())
    await limiter.check(_TWO_WINDOWS, USER_A)
    await limiter.check(_TWO_WINDOWS, USER_A)
    clock.advance(61)
    await limiter.check(_TWO_WINDOWS, USER_A)
    clock.advance(61)

    # 直近の 1 分には 0 件。1 時間には 3 件で、上限に達している
    retry_after = await _retry_after(limiter, _TWO_WINDOWS)

    assert 60 < retry_after <= 3600


@pytest.mark.parametrize("windows", [("2/minute", "2/hour"), ("2/hour", "2/minute")])
async def test_retry_after_is_the_longest_when_several_windows_reject(
    clock: _Clock, windows: tuple[str, ...]
) -> None:
    # 分の窓は 40 秒後に空くが、そのとき、時間の窓は、まだ満杯。
    # 短いほうを返すと、再送が、また 429 になる。順序にも、よらない
    rule = RateLimit(name="both-full", windows=windows)
    limiter = RateLimiter(MemoryStorage())
    await _exhaust(limiter, rule, USER_A, 2)
    clock.advance(20)

    assert await _retry_after(limiter, rule) == 3580


async def test_rejected_requests_do_not_count_against_the_other_window(clock: _Clock) -> None:
    # 分の窓が拒否した要求は、時間の窓の回数に入らない
    # (入るなら、3 回目が、時間の窓の上限で、拒否される)
    limiter = RateLimiter(MemoryStorage())
    await limiter.check(_TWO_WINDOWS, USER_A)
    await limiter.check(_TWO_WINDOWS, USER_A)
    for _ in range(5):
        await _retry_after(limiter, _TWO_WINDOWS)
    clock.advance(61)

    await limiter.check(_TWO_WINDOWS, USER_A)


async def test_each_user_is_counted_separately() -> None:
    limiter = RateLimiter(MemoryStorage())
    await _exhaust(limiter, _PER_MINUTE, USER_A, 3)

    await limiter.check(_PER_MINUTE, USER_B)


async def test_each_rule_is_counted_separately() -> None:
    limiter = RateLimiter(MemoryStorage())
    other = RateLimit(name="other", windows=("3/minute",))
    await _exhaust(limiter, _PER_MINUTE, USER_A, 3)

    await limiter.check(other, USER_A)


async def test_a_rejection_is_logged_as_a_warning(log_lines: LogReader) -> None:
    limiter = RateLimiter(MemoryStorage())
    await _exhaust(limiter, _PER_MINUTE, USER_A, 3)

    await _retry_after(limiter, _PER_MINUTE)

    (line,) = [entry for entry in log_lines() if entry["event"] == "rate_limit_exceeded"]
    assert line["level"] == "warning"
    assert line["rule"] == "per-minute"
    assert line["userId"] == str(USER_A)
    assert 1 <= line["retryAfterSeconds"] <= 60


async def test_allowed_requests_are_not_logged(log_lines: LogReader) -> None:
    limiter = RateLimiter(MemoryStorage())

    await _exhaust(limiter, _PER_MINUTE, USER_A, 3)

    assert log_lines() == []


async def test_requests_pass_when_the_storage_fails(log_lines: LogReader) -> None:
    limiter = RateLimiter(_FailingStorage())

    await _exhaust(limiter, _PER_MINUTE, USER_A, 10)

    lines = [entry for entry in log_lines() if entry["event"] == "rate_limit_unavailable"]
    assert len(lines) == 10
    assert lines[0]["level"] == "error"
    assert lines[0]["rule"] == "per-minute"
    assert lines[0]["errorType"] == "ConnectionError"


async def test_requests_pass_when_the_storage_does_not_respond(
    monkeypatch: pytest.MonkeyPatch, log_lines: LogReader
) -> None:
    monkeypatch.setattr(rate_limit_module, "_RATE_LIMIT_TIMEOUT_SECONDS", 0.05)
    limiter = RateLimiter(_HangingStorage())

    started = time.monotonic()
    await limiter.check(_PER_MINUTE, USER_A)

    assert time.monotonic() - started < 1
    (line,) = [entry for entry in log_lines() if entry["event"] == "rate_limit_unavailable"]
    assert line["errorType"] == "TimeoutError"


async def test_the_failure_log_does_not_contain_the_connection_url(
    log_lines: LogReader,
) -> None:
    class _LeakyStorage(_FailingStorage):
        async def acquire_entry(self, *args: object, **kwargs: object) -> bool:
            raise ConnectionError("cannot connect to redis://user:secret-password@host:6379/0")

        async def get_moving_window(self, *args: object, **kwargs: object) -> tuple[float, int]:
            raise ConnectionError("cannot connect to redis://user:secret-password@host:6379/0")

    await RateLimiter(_LeakyStorage()).check(_PER_MINUTE, USER_A)

    assert "secret-password" not in str(log_lines())


def test_from_redis_url_does_not_connect() -> None:
    # 作るだけでは、Redis に接続しない(起動を、Redis の状態に依存させない)
    factory: Callable[[str], RateLimiter] = RateLimiter.from_redis_url

    assert isinstance(factory("redis://10.255.255.1:6379/0"), RateLimiter)
