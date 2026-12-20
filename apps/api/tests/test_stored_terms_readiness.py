from datetime import UTC, datetime, timedelta

import pytest

from misura.modules.captures.search_readiness import StoredTermsReadiness

_START = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)


class _Clock:
    def __init__(self) -> None:
        self.now = _START

    def __call__(self) -> datetime:
        return self.now


class _Counter:
    def __init__(self, *results: int) -> None:
        self._results = list(results)
        self.calls = 0

    async def __call__(self) -> int:
        self.calls += 1
        return self._results[min(self.calls, len(self._results)) - 1]


@pytest.mark.asyncio
@pytest.mark.parametrize(("stale", "ready"), [(0, True), (1, False), (5, False)])
async def test_it_is_ready_only_when_no_capture_is_stale(stale: int, ready: bool) -> None:
    readiness = StoredTermsReadiness(ttl=timedelta(seconds=60), clock=_Clock())

    assert await readiness.is_ready(_Counter(stale)) is ready


@pytest.mark.asyncio
async def test_the_result_is_reused_within_the_ttl_and_checked_again_after_it() -> None:
    clock = _Clock()
    count = _Counter(1, 0)
    readiness = StoredTermsReadiness(ttl=timedelta(seconds=60), clock=clock)

    assert await readiness.is_ready(count) is False
    clock.now = _START + timedelta(seconds=59)
    assert await readiness.is_ready(count) is False
    assert count.calls == 1

    # ttl を過ぎたら、数え直す。作り直しが済んだら、起動し直さなくても切り替わる
    clock.now = _START + timedelta(seconds=60)
    assert await readiness.is_ready(count) is True
    assert count.calls == 2


@pytest.mark.asyncio
async def test_a_failed_check_is_not_cached() -> None:
    # 数えるのに失敗した(DB の一時的な障害など)結果を、ttl の間、使い回さない
    clock = _Clock()
    readiness = StoredTermsReadiness(ttl=timedelta(seconds=60), clock=clock)

    async def failing() -> int:
        raise RuntimeError("database is down")

    with pytest.raises(RuntimeError, match="database is down"):
        await readiness.is_ready(failing)

    assert await readiness.is_ready(_Counter(0)) is True
