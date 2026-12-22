from typing import Any
from uuid import UUID

import structlog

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
        recovered_by="recover_stalled_work",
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
) -> None:
    logger.error(
        "outbox_enqueue_failed",
        relay_job="relay_outbox_events",
        target_job=target_job,
        outbox_id=str(outbox_id),
        aggregate_id=str(aggregate_id),
        processing_generation=processing_generation,
        retry_on_next_relay=True,
        error_type=type(error).__name__,
        exc_info=(type(error), error, error.__traceback__),
    )


def _is_final_attempt(*, attempt: int, max_attempts: int) -> bool:
    return attempt >= max_attempts
