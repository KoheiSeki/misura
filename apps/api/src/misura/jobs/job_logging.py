from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

import structlog
from structlog.contextvars import bind_contextvars, clear_contextvars

from misura.core.correlation import bind_correlation, new_trace_id
from misura.jobs.names import RECOVER_STALLED_WORK_JOB_NAME, RELAY_OUTBOX_EVENTS_JOB_NAME

logger = structlog.get_logger(__name__)


def log_job_failure(
    *,
    job_name: str,
    error: Exception,
    attempt: int,
    max_attempts: int,
    context: dict[str, Any],
) -> None:
    is_final_attempt = _is_final_attempt(attempt=attempt, max_attempts=max_attempts)
    log = logger.error if is_final_attempt else logger.warning
    log(
        "job_attempt_failed",
        job_name=job_name,
        attempt=attempt,
        max_attempts=max_attempts,
        final_attempt=is_final_attempt,
        retry_scheduled=not is_final_attempt,
        error_type=type(error).__name__,
        **context,
        exc_info=(type(error), error, error.__traceback__),
    )


def log_final_failure_not_recorded(
    *, job_name: str, error: Exception, recovered_by: str, context: dict[str, Any]
) -> None:
    """最終試行で、行を failed にする書き込みが失敗したことを記録する。

    この失敗では、job は元の失敗を記録し、元の例外を送出する。行は failed にならず、
    capture なら processing のまま、digest なら pending のまま残る。書き込みの失敗の例外で、
    元の失敗の記録と送出を隠さないよう、別のログにする。すぐには直らない状態なので、
    error で記録する。

    `recovered_by` は、行を拾い直す仕組みを示す。ただし、capture で claim 自体も失敗していた
    ときは、行が pending のままで、`recover_stalled_work` は拾わない。この記録は、そのような
    行に気づく手がかりにもなる。

    例外のメッセージは、本文の断片を含み得るので、項目には入れず、`exc_info` にだけ残す。

    Args:
        job_name: job の名前。
        error: failed にする書き込みで起きた例外。元の処理の失敗ではない。
        recovered_by: 行を拾い直す仕組みの名前。`recover_stalled_work` など。
        context: 調べるための値。Capture の id と世代、digest の行の id など。
    """

    logger.error(
        "job_final_failure_not_recorded",
        job_name=job_name,
        recovered_by=recovered_by,
        error_type=type(error).__name__,
        **context,
        exc_info=(type(error), error, error.__traceback__),
    )


def log_release_failure(
    *,
    job_name: str,
    error: Exception,
    context: dict[str, Any],
) -> None:
    """再試行の前に、行を pending へ戻す書き込みが失敗したことを記録する。

    この失敗では、job は `Retry` を送出する。行は processing のまま残るので、再試行の
    claim は何もしない。`recover_stalled_work` が、`STALLED_AFTER` のあとに、世代を進めて
    予約し直す。そのため、すぐには直らない状態として、error で記録する。

    Args:
        job_name: job の名前。
        error: release の書き込みで起きた例外。元の処理の失敗ではない。
        context: 調べるための値。Capture の id と世代など。
    """

    logger.error(
        "job_release_failed",
        job_name=job_name,
        retry_scheduled=True,
        recovered_by=RECOVER_STALLED_WORK_JOB_NAME,
        error_type=type(error).__name__,
        **context,
        exc_info=(type(error), error, error.__traceback__),
    )


def log_outbox_enqueue_failure(
    *,
    error: Exception,
    target_job: str,
    outbox_id: UUID,
    aggregate_id: UUID,
    processing_generation: int,
    request_id: str | None,
    trace_id: str,
) -> None:
    logger.error(
        "outbox_enqueue_failed",
        relay_job=RELAY_OUTBOX_EVENTS_JOB_NAME,
        target_job=target_job,
        outbox_id=str(outbox_id),
        aggregate_id=str(aggregate_id),
        processing_generation=processing_generation,
        request_id=request_id,
        trace_id=trace_id,
        retry_on_next_relay=True,
        error_type=type(error).__name__,
        exc_info=(type(error), error, error.__traceback__),
    )


@contextmanager
def job_context(job_name: str, *, request_id: str | None, trace_id: str | None) -> Iterator[None]:
    clear_contextvars()

    try:
        bind_contextvars(job_name=job_name)
        bind_correlation(
            request_id=request_id, trace_id=trace_id if trace_id is not None else new_trace_id()
        )
        yield
    finally:
        clear_contextvars()


def _is_final_attempt(*, attempt: int, max_attempts: int) -> bool:
    return attempt >= max_attempts
