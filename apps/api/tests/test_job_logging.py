from importlib import import_module
from typing import Any
from uuid import uuid7

import pytest

logging_module = import_module("misura.jobs.job_logging")


class FakeLogger:
    def __init__(self) -> None:
        self.warning_calls: list[tuple[str, dict[str, Any]]] = []
        self.error_calls: list[tuple[str, dict[str, Any]]] = []

    def warning(self, event: str, **kwargs: Any) -> None:
        self.warning_calls.append((event, kwargs))

    def error(self, event: str, **kwargs: Any) -> None:
        self.error_calls.append((event, kwargs))


def test_log_job_failure_warns_when_retry_will_be_scheduled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logger = FakeLogger()
    monkeypatch.setattr(logging_module, "logger", logger)
    error = RuntimeError("temporary failure")

    logging_module.log_job_failure(
        job_name="process_capture_job",
        error=error,
        attempt=1,
        max_attempts=3,
        context={"capture_id": "capture-1", "retry_delay_seconds": 5.5},
    )

    assert logger.error_calls == []
    event, fields = logger.warning_calls[0]
    assert event == "job_attempt_failed"
    assert fields["final_attempt"] is False
    assert fields["retry_scheduled"] is True
    assert fields["attempt"] == 1
    assert fields["retry_delay_seconds"] == 5.5


def test_log_job_failure_errors_on_final_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logger = FakeLogger()
    monkeypatch.setattr(logging_module, "logger", logger)

    logging_module.log_job_failure(
        job_name="process_capture_job",
        error=RuntimeError("final failure"),
        attempt=3,
        max_attempts=3,
        context={"capture_id": "capture-1"},
    )

    assert logger.warning_calls == []
    event, fields = logger.error_calls[0]
    assert event == "job_attempt_failed"
    assert fields["final_attempt"] is True
    assert fields["retry_scheduled"] is False


def test_log_outbox_enqueue_failure_serializes_uuid_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logger = FakeLogger()
    monkeypatch.setattr(logging_module, "logger", logger)
    outbox_id = uuid7()
    aggregate_id = uuid7()

    logging_module.log_outbox_enqueue_failure(
        error=ConnectionError("redis unavailable"),
        target_job="process_capture_job",
        outbox_id=outbox_id,
        aggregate_id=aggregate_id,
        processing_generation=2,
        request_id="request-1",
        trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
    )

    event, fields = logger.error_calls[0]
    assert event == "outbox_enqueue_failed"
    assert fields["request_id"] == "request-1"
    assert fields["trace_id"] == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert fields["outbox_id"] == str(outbox_id)
    assert fields["aggregate_id"] == str(aggregate_id)
    assert fields["target_job"] == "process_capture_job"
    assert fields["retry_on_next_relay"] is True


def test_log_final_failure_not_recorded_errors_with_the_recovery_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logger = FakeLogger()
    monkeypatch.setattr(logging_module, "logger", logger)
    error = RuntimeError("database is down")

    logging_module.log_final_failure_not_recorded(
        job_name="process_capture_job",
        error=error,
        recovered_by="recover_stalled_work",
        context={"capture_id": "capture-1", "processing_generation": 2},
    )

    assert logger.warning_calls == []
    event, fields = logger.error_calls[0]
    assert event == "job_final_failure_not_recorded"
    assert fields["job_name"] == "process_capture_job"
    assert fields["recovered_by"] == "recover_stalled_work"
    assert fields["error_type"] == "RuntimeError"
    assert fields["capture_id"] == "capture-1"
    assert fields["processing_generation"] == 2
    # 書き込みの失敗の例外を、スタックトレースつきで残す
    assert fields["exc_info"][1] is error


def test_log_final_failure_not_recorded_keeps_the_exception_message_out_of_the_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 例外のメッセージは、本文の断片を含み得る。項目には入れず、exc_info にだけ残す
    logger = FakeLogger()
    monkeypatch.setattr(logging_module, "logger", logger)

    logging_module.log_final_failure_not_recorded(
        job_name="generate_digest_report_job",
        error=RuntimeError("raw title: 牛乳を買う"),
        recovered_by="requeue_stalled_reports",
        context={"report_id": "report-1"},
    )

    _, fields = logger.error_calls[0]
    assert "牛乳" not in str({k: v for k, v in fields.items() if k != "exc_info"})
