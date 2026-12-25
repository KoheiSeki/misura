"""定期バッチの実行ごとに、新しい trace id が作られ、実行の間だけ、使われることの確認。"""

from collections.abc import AsyncGenerator, Callable, Iterator
from contextlib import asynccontextmanager
from datetime import datetime
from importlib import import_module
from typing import Any
from uuid import UUID, uuid7

import pytest
from misura.core.correlation import Correlation, current_correlation
from structlog.contextvars import clear_contextvars, get_contextvars

from misura.modules.outbox.types import OutboxEvent

recover_job = import_module("misura.jobs.recover_stalled_work")
digest_job = import_module("misura.jobs.run_daily_digest")
relay_job = import_module("misura.jobs.relay_outbox_events")


@pytest.fixture(autouse=True)
def _clean_context() -> Iterator[None]:
    clear_contextvars()
    yield
    clear_contextvars()


@asynccontextmanager
async def _session_scope() -> AsyncGenerator[object]:
    yield object()


def _is_a_new_run(seen: Correlation) -> bool:
    return seen.request_id is None and seen.trace_id is not None and len(seen.trace_id) == 32


@pytest.mark.asyncio
async def test_recover_stalled_work_uses_one_new_trace_id_for_both_recoveries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[Correlation] = []

    class FakeCaptures:
        async def recover_stalled_captures(
            self, *, stalled_before: datetime, outbox_id_factory: Callable[[], UUID]
        ) -> int:
            seen.append(current_correlation())
            return 0

    class FakeDigests:
        async def requeue_stalled_reports(
            self, *, stalled_before: datetime, outbox_id_factory: Callable[[], UUID]
        ) -> int:
            seen.append(current_correlation())
            return 0

    monkeypatch.setattr(recover_job, "session_scope", _session_scope)
    monkeypatch.setattr(recover_job, "CaptureRepository", lambda session: FakeCaptures())
    monkeypatch.setattr(recover_job, "DigestRepository", lambda session: FakeDigests())

    await recover_job.recover_stalled_work({})
    await recover_job.recover_stalled_work({})

    first_run = seen[0:2]
    second_run = seen[2:4]
    assert all(_is_a_new_run(correlation) for correlation in seen)
    # 1 回の実行の中では、同じ値。実行ごとに、別の値
    assert first_run[0] == first_run[1]
    assert second_run[0] == second_run[1]
    assert first_run[0] != second_run[0]
    assert get_contextvars() == {}


@pytest.mark.asyncio
async def test_run_daily_digest_uses_a_new_trace_id_for_each_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[Correlation] = []

    class FakeService:
        def __init__(self, *, digests: object, captures: object) -> None:
            pass

        async def schedule_due_reports(self) -> int:
            seen.append(current_correlation())
            return 0

    monkeypatch.setattr(digest_job, "session_scope", _session_scope)
    monkeypatch.setattr(digest_job, "DigestRepository", lambda session: object())
    monkeypatch.setattr(digest_job, "CaptureRepository", lambda session: object())
    monkeypatch.setattr(digest_job, "DigestService", FakeService)

    await digest_job.run_daily_digest({})
    await digest_job.run_daily_digest({})

    assert all(_is_a_new_run(correlation) for correlation in seen)
    assert seen[0] != seen[1]
    assert get_contextvars() == {}


@pytest.mark.asyncio
async def test_a_failed_scheduled_run_leaves_no_ids_behind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingService:
        def __init__(self, *, digests: object, captures: object) -> None:
            pass

        async def schedule_due_reports(self) -> int:
            raise RuntimeError("database unavailable")

    monkeypatch.setattr(digest_job, "session_scope", _session_scope)
    monkeypatch.setattr(digest_job, "DigestRepository", lambda session: object())
    monkeypatch.setattr(digest_job, "CaptureRepository", lambda session: object())
    monkeypatch.setattr(digest_job, "DigestService", FailingService)

    with pytest.raises(RuntimeError):
        await digest_job.run_daily_digest({})

    assert get_contextvars() == {}


@pytest.mark.asyncio
async def test_relay_runs_with_its_own_trace_id_and_keeps_the_ids_of_each_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_seen: list[Correlation] = []
    enqueued: list[dict[str, Any]] = []
    event = OutboxEvent(
        id=uuid7(),
        aggregate_id=uuid7(),
        aggregate_type="capture",
        processing_generation=1,
        request_id="request-1",
        trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
    )

    class FakeRepository:
        async def list_pending_outbox_events(self, *, limit: int) -> list[OutboxEvent]:
            run_seen.append(current_correlation())
            return [event]

        async def update_outbox_published(self, *, outbox_id: UUID) -> bool:
            return True

    class FakeRedis:
        async def enqueue_job(self, function: str, *args: Any, **kwargs: Any) -> object:
            enqueued.append(kwargs)
            return object()

    monkeypatch.setattr(relay_job, "session_scope", _session_scope)
    monkeypatch.setattr(relay_job, "OutboxRepository", lambda _session: FakeRepository())

    await relay_job.relay_outbox_events({"redis": FakeRedis()})

    # relay 自身の実行には、新しい trace id。job には、行に保存された、元の ID を渡す
    assert _is_a_new_run(run_seen[0])
    assert run_seen[0].trace_id != event.trace_id
    assert enqueued[0]["request_id"] == "request-1"
    assert enqueued[0]["trace_id"] == event.trace_id
    assert get_contextvars() == {}
