"""job の関数が、受け取った ID を、実行の間だけ、ログと contextvars に出すことの確認。"""

from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager
from importlib import import_module
from uuid import UUID, uuid7

import pytest
import structlog
from arq import Retry
from log_helpers import LogReader
from structlog.contextvars import clear_contextvars, get_contextvars

from misura.core.correlation import Correlation, current_correlation

capture_job = import_module("misura.jobs.process_capture_job")
digest_job = import_module("misura.jobs.generate_digest_report_job")

_TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
_OTHER_TRACE_ID = "0af7651916cd43dd8448eb211c80319c"
_FINAL_ATTEMPT = 3


@pytest.fixture(autouse=True)
def _clean_context() -> Iterator[None]:
    clear_contextvars()
    yield
    clear_contextvars()


@asynccontextmanager
async def _session_scope() -> AsyncGenerator[object]:
    yield object()


class _CaptureHarness:
    """claim で、そのときの ID を残し、ログを 1 行出す。claim は、戻る(None)か、失敗する。"""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, error: Exception | None = None) -> None:
        self.seen: dict[str, Correlation] = {}
        harness = self

        class FakeService:
            def __init__(self, **kwargs: object) -> None:
                del kwargs

            async def claim_capture(self, capture_id: UUID, generation: int) -> None:
                harness.seen["claim"] = current_correlation()
                structlog.get_logger().info("inside_job")
                if error is not None:
                    raise error

            async def release_for_retry(self, capture_id: UUID, generation: int) -> None:
                harness.seen["release"] = current_correlation()

            async def mark_processing_failed(self, capture_id: UUID, generation: int) -> None:
                harness.seen["fail"] = current_correlation()

        monkeypatch.setattr(capture_job, "session_scope", _session_scope)
        monkeypatch.setattr(capture_job, "CaptureRepository", lambda *, session: object())
        monkeypatch.setattr(capture_job, "ProfileRepository", lambda *, session: object())
        monkeypatch.setattr(capture_job, "CaptureService", FakeService)
        monkeypatch.setattr(capture_job, "build_text_embedder", lambda: object())
        monkeypatch.setattr(capture_job, "retry_delay", lambda attempt: 1.0)


class _DigestHarness:
    """prepare で、そのときの ID を残し、ログを 1 行出す。prepare は、戻る(None)か、失敗する。"""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, error: Exception | None = None) -> None:
        self.seen: dict[str, Correlation] = {}
        harness = self

        class FakeService:
            def __init__(self, **kwargs: object) -> None:
                del kwargs

            async def prepare_report(self, report_id: UUID) -> None:
                harness.seen["prepare"] = current_correlation()
                structlog.get_logger().info("inside_job")
                if error is not None:
                    raise error

        class FakeDigestRepository:
            def __init__(self, *, session: object) -> None:
                del session

            async def fail_report(self, report_id: UUID, *, error_code: str) -> bool:
                harness.seen["fail"] = current_correlation()
                return True

        monkeypatch.setattr(digest_job, "session_scope", _session_scope)
        monkeypatch.setattr(digest_job, "DigestRepository", FakeDigestRepository)
        monkeypatch.setattr(digest_job, "CaptureRepository", lambda *, session: object())
        monkeypatch.setattr(digest_job, "DigestService", FakeService)
        monkeypatch.setattr(digest_job, "retry_delay", lambda attempt: 1.0)


@pytest.mark.asyncio
async def test_a_capture_job_runs_with_the_ids_it_was_given(
    monkeypatch: pytest.MonkeyPatch, log_lines: LogReader
) -> None:
    harness = _CaptureHarness(monkeypatch)

    await capture_job.process_capture_job(
        {"job_try": 1}, uuid7(), 1, request_id="request-1", trace_id=_TRACE_ID
    )

    assert harness.seen["claim"] == Correlation(request_id="request-1", trace_id=_TRACE_ID)
    (line,) = log_lines()
    assert line["jobName"] == "process_capture_job"
    assert line["requestId"] == "request-1"
    assert line["traceId"] == _TRACE_ID


@pytest.mark.asyncio
async def test_a_capture_job_without_ids_still_runs_and_gets_a_trace_id(
    monkeypatch: pytest.MonkeyPatch, log_lines: LogReader
) -> None:
    # この変更の前に、Redis に積まれた job は、ID の引数を持たない
    harness = _CaptureHarness(monkeypatch)

    await capture_job.process_capture_job({"job_try": 1}, uuid7(), 1)

    seen = harness.seen["claim"]
    assert seen.request_id is None
    assert seen.trace_id is not None
    (line,) = log_lines()
    assert line["traceId"] == seen.trace_id
    assert "requestId" not in line


@pytest.mark.asyncio
async def test_a_failure_before_the_last_attempt_is_logged_and_retried_with_the_ids(
    monkeypatch: pytest.MonkeyPatch, log_lines: LogReader
) -> None:
    harness = _CaptureHarness(monkeypatch, error=RuntimeError("boom"))

    with pytest.raises(Retry):
        await capture_job.process_capture_job(
            {"job_try": 1}, uuid7(), 1, request_id="request-1", trace_id=_TRACE_ID
        )

    expected = Correlation(request_id="request-1", trace_id=_TRACE_ID)
    assert harness.seen["release"] == expected
    (failure,) = [line for line in log_lines() if line["event"] == "job_attempt_failed"]
    assert failure["requestId"] == "request-1"
    assert failure["traceId"] == _TRACE_ID
    assert failure["jobName"] == "process_capture_job"


@pytest.mark.asyncio
async def test_a_failure_on_the_last_attempt_is_recorded_with_the_ids(
    monkeypatch: pytest.MonkeyPatch, log_lines: LogReader
) -> None:
    harness = _CaptureHarness(monkeypatch, error=RuntimeError("boom"))

    with pytest.raises(RuntimeError):
        await capture_job.process_capture_job(
            {"job_try": _FINAL_ATTEMPT}, uuid7(), 1, request_id="request-1", trace_id=_TRACE_ID
        )

    assert harness.seen["fail"] == Correlation(request_id="request-1", trace_id=_TRACE_ID)
    (failure,) = [line for line in log_lines() if line["event"] == "job_attempt_failed"]
    assert failure["level"] == "error"
    assert failure["requestId"] == "request-1"
    assert failure["traceId"] == _TRACE_ID


@pytest.mark.asyncio
async def test_nothing_is_left_after_a_capture_job_succeeds_or_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _CaptureHarness(monkeypatch)
    await capture_job.process_capture_job(
        {"job_try": 1}, uuid7(), 1, request_id="request-1", trace_id=_TRACE_ID
    )
    assert get_contextvars() == {}

    _CaptureHarness(monkeypatch, error=RuntimeError("boom"))
    with pytest.raises(Retry):
        await capture_job.process_capture_job(
            {"job_try": 1}, uuid7(), 1, request_id="request-1", trace_id=_TRACE_ID
        )
    assert get_contextvars() == {}


@pytest.mark.asyncio
async def test_the_ids_of_one_job_do_not_leak_into_the_next(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _CaptureHarness(monkeypatch)

    await capture_job.process_capture_job(
        {"job_try": 1}, uuid7(), 1, request_id="request-1", trace_id=_TRACE_ID
    )
    await capture_job.process_capture_job({"job_try": 1}, uuid7(), 1)

    seen = harness.seen["claim"]
    assert seen.request_id is None
    assert seen.trace_id is not None
    assert seen.trace_id != _TRACE_ID


@pytest.mark.asyncio
async def test_a_digest_job_runs_with_the_ids_it_was_given(
    monkeypatch: pytest.MonkeyPatch, log_lines: LogReader
) -> None:
    harness = _DigestHarness(monkeypatch)

    await digest_job.generate_digest_report_job(
        {"job_try": 1}, uuid7(), request_id="request-2", trace_id=_OTHER_TRACE_ID
    )

    assert harness.seen["prepare"] == Correlation(request_id="request-2", trace_id=_OTHER_TRACE_ID)
    (line,) = log_lines()
    assert line["jobName"] == "generate_digest_report_job"
    assert line["requestId"] == "request-2"
    assert line["traceId"] == _OTHER_TRACE_ID


@pytest.mark.asyncio
async def test_a_digest_job_from_the_scheduler_has_a_trace_id_and_no_request_id(
    monkeypatch: pytest.MonkeyPatch, log_lines: LogReader
) -> None:
    # 定期バッチ起因の job は、request id を持たず、実行の trace id だけを持つ
    harness = _DigestHarness(monkeypatch)

    await digest_job.generate_digest_report_job(
        {"job_try": 1}, uuid7(), request_id=None, trace_id=_OTHER_TRACE_ID
    )

    assert harness.seen["prepare"] == Correlation(request_id=None, trace_id=_OTHER_TRACE_ID)
    (line,) = log_lines()
    assert line["traceId"] == _OTHER_TRACE_ID
    assert "requestId" not in line


@pytest.mark.asyncio
async def test_a_digest_job_without_ids_still_runs_and_gets_a_trace_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _DigestHarness(monkeypatch)

    await digest_job.generate_digest_report_job({"job_try": 1}, uuid7())

    seen = harness.seen["prepare"]
    assert seen.request_id is None
    assert seen.trace_id is not None


@pytest.mark.asyncio
async def test_a_digest_failure_is_logged_with_the_ids_and_clears_them(
    monkeypatch: pytest.MonkeyPatch, log_lines: LogReader
) -> None:
    _DigestHarness(monkeypatch, error=RuntimeError("boom"))

    with pytest.raises(Retry):
        await digest_job.generate_digest_report_job(
            {"job_try": 1}, uuid7(), request_id="request-2", trace_id=_OTHER_TRACE_ID
        )

    (failure,) = [line for line in log_lines() if line["event"] == "job_attempt_failed"]
    assert failure["requestId"] == "request-2"
    assert failure["traceId"] == _OTHER_TRACE_ID
    assert failure["jobName"] == "generate_digest_report_job"
    assert get_contextvars() == {}
