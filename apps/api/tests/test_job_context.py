import re
from collections.abc import Iterator

import pytest
import structlog
from log_helpers import LogReader
from structlog.contextvars import bind_contextvars, clear_contextvars, get_contextvars

from misura.core.correlation import Correlation, current_correlation
from misura.jobs.job_logging import job_context

_TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"


@pytest.fixture(autouse=True)
def _clean_context() -> Iterator[None]:
    clear_contextvars()
    yield
    clear_contextvars()


def test_lines_written_in_a_job_carry_the_job_name_and_the_ids(log_lines: LogReader) -> None:
    with job_context("process_capture_job", request_id="request-1", trace_id=_TRACE_ID):
        structlog.get_logger().info("inside_job")

    (line,) = log_lines()
    assert line["jobName"] == "process_capture_job"
    assert line["requestId"] == "request-1"
    assert line["traceId"] == _TRACE_ID


def test_a_trace_id_is_created_when_the_job_has_none(log_lines: LogReader) -> None:
    # 古い job(この変更の前に積まれたもの)も、定期バッチ(cron)も、trace id を持たない
    with job_context("run_daily_digest", request_id=None, trace_id=None):
        structlog.get_logger().info("inside_job")

    (line,) = log_lines()
    assert re.fullmatch(r"[0-9a-f]{32}", line["traceId"])


def test_each_run_without_a_trace_id_gets_a_new_one() -> None:
    seen: list[str | None] = []
    for _ in range(2):
        with job_context("run_daily_digest", request_id=None, trace_id=None):
            seen.append(current_correlation().trace_id)

    assert seen[0] is not None
    assert seen[1] is not None
    assert seen[0] != seen[1]


def test_the_request_id_is_not_written_when_the_job_has_none(log_lines: LogReader) -> None:
    with job_context("recover_stalled_work", request_id=None, trace_id=None):
        structlog.get_logger().info("inside_job")

    (line,) = log_lines()
    assert "requestId" not in line


def test_the_ids_are_readable_inside_the_job() -> None:
    with job_context("process_capture_job", request_id="request-1", trace_id=_TRACE_ID):
        assert current_correlation() == Correlation(request_id="request-1", trace_id=_TRACE_ID)


def test_nothing_is_left_after_the_job() -> None:
    with job_context("process_capture_job", request_id="request-1", trace_id=_TRACE_ID):
        pass

    assert get_contextvars() == {}


def test_nothing_is_left_after_a_failed_job() -> None:
    with (
        pytest.raises(RuntimeError),
        job_context("process_capture_job", request_id="request-1", trace_id=_TRACE_ID),
    ):
        raise RuntimeError("boom")

    assert get_contextvars() == {}


def test_a_value_left_by_an_earlier_job_does_not_leak_in(log_lines: LogReader) -> None:
    bind_contextvars(request_id="stale", job_name="stale_job")

    with job_context("recover_stalled_work", request_id=None, trace_id=None):
        structlog.get_logger().info("inside_job")

    (line,) = log_lines()
    assert "requestId" not in line
    assert line["jobName"] == "recover_stalled_work"


def test_a_job_name_given_to_a_log_call_wins(log_lines: LogReader) -> None:
    # 既存のログの呼び出しは、`job_name=` を明示して渡している。それを消さなくても、壊れない
    with job_context("process_capture_job", request_id=None, trace_id=_TRACE_ID):
        structlog.get_logger().info("inside_job", job_name="explicit_name")

    (line,) = log_lines()
    assert line["jobName"] == "explicit_name"
