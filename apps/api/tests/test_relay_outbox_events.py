from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from importlib import import_module
from typing import Any
from uuid import UUID, uuid7

import pytest

from misura.jobs.names import PROCESS_CAPTURE_JOB_NAME
from misura.modules.outbox.types import (
    OutboxEvent,
)

relay_module = import_module("misura.jobs.relay_outbox_events")


@asynccontextmanager
async def _session_scope() -> AsyncGenerator[object]:
    yield object()


class FakeOutboxRepository:
    def __init__(self, events: list[OutboxEvent]) -> None:
        self.events = events
        self.requested_limit: int | None = None
        self.published_ids: list[UUID] = []

    async def list_pending_outbox_events(self, *, limit: int) -> list[OutboxEvent]:
        self.requested_limit = limit
        return self.events

    async def update_outbox_published(self, *, outbox_id: UUID) -> bool:
        self.published_ids.append(outbox_id)
        return True


class FakeRedis:
    def __init__(self, outcomes: dict[UUID, object | Exception | None]) -> None:
        self.outcomes = outcomes
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    async def enqueue_job(self, function: str, *args: Any, **kwargs: Any) -> object | None:
        self.calls.append((function, args, kwargs))
        aggregate_id = args[0]
        outcome = self.outcomes[aggregate_id]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


_REQUEST_ID = "request-1"
_TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"


def _event(
    *,
    generation: int = 1,
    aggregate_type: str = "capture",
    request_id: str | None = _REQUEST_ID,
    trace_id: str = _TRACE_ID,
) -> OutboxEvent:
    return OutboxEvent(
        id=uuid7(),
        aggregate_id=uuid7(),
        processing_generation=generation,
        aggregate_type=aggregate_type,
        request_id=request_id,
        trace_id=trace_id,
    )


def _job_kwargs(event: OutboxEvent) -> dict[str, Any]:
    """job に渡す kwargs。行に保存された、元の ID と、重複を防ぐ job の id。"""
    return {
        "request_id": event.request_id,
        "trace_id": event.trace_id,
        "_job_id": f"outbox:{event.id}",
    }


def _patch_repository(monkeypatch: pytest.MonkeyPatch, repository: FakeOutboxRepository) -> None:
    monkeypatch.setattr(relay_module, "session_scope", _session_scope)
    monkeypatch.setattr(relay_module, "OutboxRepository", lambda _session: repository)


@pytest.mark.asyncio
async def test_relay_publishes_new_and_already_enqueued_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    new_event = _event()
    existing_event = _event(generation=2)
    repository = FakeOutboxRepository([new_event, existing_event])
    redis = FakeRedis(
        {
            new_event.aggregate_id: object(),
            existing_event.aggregate_id: None,
        }
    )
    _patch_repository(monkeypatch, repository)

    await relay_module.relay_outbox_events({"redis": redis})

    assert repository.requested_limit == 20
    assert repository.published_ids == [new_event.id, existing_event.id]
    assert redis.calls == [
        (
            PROCESS_CAPTURE_JOB_NAME,
            (new_event.aggregate_id, new_event.processing_generation),
            _job_kwargs(new_event),
        ),
        (
            PROCESS_CAPTURE_JOB_NAME,
            (existing_event.aggregate_id, existing_event.processing_generation),
            _job_kwargs(existing_event),
        ),
    ]


@pytest.mark.asyncio
async def test_relay_keeps_failed_event_pending_and_continues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failed_event = _event()
    successful_event = _event()
    repository = FakeOutboxRepository([failed_event, successful_event])
    redis = FakeRedis(
        {
            failed_event.aggregate_id: ConnectionError("redis unavailable"),
            successful_event.aggregate_id: object(),
        }
    )
    logged: list[dict[str, Any]] = []
    _patch_repository(monkeypatch, repository)
    monkeypatch.setattr(
        relay_module,
        "log_outbox_enqueue_failure",
        lambda **kwargs: logged.append(kwargs),
    )

    await relay_module.relay_outbox_events({"redis": redis})

    assert repository.published_ids == [successful_event.id]
    assert logged[0]["outbox_id"] == failed_event.id
    assert logged[0]["aggregate_id"] == failed_event.aggregate_id
    assert logged[0]["processing_generation"] == failed_event.processing_generation
    # 失敗のログは、元の操作から辿れるように、行に保存された ID を持つ
    assert logged[0]["request_id"] == failed_event.request_id
    assert logged[0]["trace_id"] == failed_event.trace_id


@pytest.mark.asyncio
async def test_relay_enqueues_a_digest_event_with_only_the_report_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture_event = _event()
    digest_event = _event(aggregate_type="digest_report")
    repository = FakeOutboxRepository([capture_event, digest_event])
    redis = FakeRedis({capture_event.aggregate_id: object(), digest_event.aggregate_id: object()})
    _patch_repository(monkeypatch, repository)

    await relay_module.relay_outbox_events({"redis": redis})

    assert repository.published_ids == [capture_event.id, digest_event.id]
    assert redis.calls == [
        (
            PROCESS_CAPTURE_JOB_NAME,
            (capture_event.aggregate_id, capture_event.processing_generation),
            _job_kwargs(capture_event),
        ),
        (
            "generate_digest_report_job",
            (digest_event.aggregate_id,),
            _job_kwargs(digest_event),
        ),
    ]


@pytest.mark.asyncio
async def test_relay_logs_the_target_job_of_a_failed_digest_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    digest_event = _event(aggregate_type="digest_report")
    repository = FakeOutboxRepository([digest_event])
    redis = FakeRedis({digest_event.aggregate_id: ConnectionError("redis unavailable")})
    logged: list[dict[str, Any]] = []
    _patch_repository(monkeypatch, repository)
    monkeypatch.setattr(
        relay_module,
        "log_outbox_enqueue_failure",
        lambda **kwargs: logged.append(kwargs),
    )

    await relay_module.relay_outbox_events({"redis": redis})

    assert repository.published_ids == []
    assert logged[0]["target_job"] == "generate_digest_report_job"
    assert logged[0]["outbox_id"] == digest_event.id


@pytest.mark.asyncio
async def test_relay_passes_no_request_id_for_a_scheduled_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # request id を持たない、定期バッチ起因の行。trace id は、必ずある
    scheduled_capture = _event(request_id=None)
    scheduled_event = _event(aggregate_type="digest_report", request_id=None)
    repository = FakeOutboxRepository([scheduled_capture, scheduled_event])
    redis = FakeRedis(
        {scheduled_capture.aggregate_id: object(), scheduled_event.aggregate_id: object()}
    )
    _patch_repository(monkeypatch, repository)

    await relay_module.relay_outbox_events({"redis": redis})

    assert redis.calls[0][2] == {
        "request_id": None,
        "trace_id": _TRACE_ID,
        "_job_id": f"outbox:{scheduled_capture.id}",
    }
    assert redis.calls[1][2] == {
        "request_id": None,
        "trace_id": _TRACE_ID,
        "_job_id": f"outbox:{scheduled_event.id}",
    }


@pytest.mark.asyncio
async def test_relay_logs_the_ids_of_the_event_that_failed_to_enqueue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    digest_event = _event(aggregate_type="digest_report")
    repository = FakeOutboxRepository([digest_event])
    redis = FakeRedis({digest_event.aggregate_id: ConnectionError("redis unavailable")})
    logged: list[dict[str, Any]] = []
    _patch_repository(monkeypatch, repository)
    monkeypatch.setattr(
        relay_module,
        "log_outbox_enqueue_failure",
        lambda **kwargs: logged.append(kwargs),
    )

    await relay_module.relay_outbox_events({"redis": redis})

    assert logged[0]["request_id"] == _REQUEST_ID
    assert logged[0]["trace_id"] == _TRACE_ID
