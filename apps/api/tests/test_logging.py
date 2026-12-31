import io
import json
import logging
import re

import pytest
import structlog
from log_helpers import LogReader

from misura.core.config import Settings, get_settings
from misura.core.logging import configure_logging


def test_every_line_is_one_json_object_with_the_common_fields(log_lines: LogReader) -> None:
    structlog.get_logger("test").info("something_happened")

    (line,) = log_lines()
    assert line["event"] == "something_happened"
    assert line["level"] == "info"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T[\d:.]+Z", line["timestamp"])
    assert line["service"] == "api"
    assert line["environment"] == "test"
    assert line["release"] == "abc1234"


def test_the_service_name_follows_the_argument() -> None:
    stream = io.StringIO()
    configure_logging(service="worker", stream=stream)

    structlog.get_logger("test").info("started")

    assert json.loads(stream.getvalue())["service"] == "worker"
    configure_logging(service="api")


def test_environment_and_release_have_defaults_for_local_runs() -> None:
    settings = Settings(_env_file=None)

    assert settings.environment == "local"
    assert settings.release == "unknown"


def test_field_names_are_camel_case(log_lines: LogReader) -> None:
    # 09 の名前(requestId、jobName、statusCode、durationMs)に揃える。
    # 今ある呼び出しは snake_case のまま、出力の段階で直す
    structlog.get_logger("test").info(
        "job_attempt_failed", job_name="process_capture_job", attempt=2
    )

    (line,) = log_lines()
    assert line["jobName"] == "process_capture_job"
    assert line["attempt"] == 2
    assert "job_name" not in line


def test_bound_context_is_added_to_every_line(log_lines: LogReader) -> None:
    structlog.contextvars.bind_contextvars(request_id="req-1", trace_id="a" * 32)

    structlog.get_logger("test").info("inside")

    (line,) = log_lines()
    assert line["requestId"] == "req-1"
    assert line["traceId"] == "a" * 32


def test_standard_library_logs_are_json_too(log_lines: LogReader) -> None:
    # uvicorn、SQLAlchemy、arq は、標準の logging に出す。ここも JSON でなければ、
    # 集めたログの中に、読めない行が混ざる
    logging.getLogger("uvicorn.error").warning("worker booted")

    (line,) = log_lines()
    assert line["event"] == "worker booted"
    assert line["level"] == "warning"
    assert line["service"] == "api"


def test_debug_lines_are_not_written_by_default(log_lines: LogReader) -> None:
    structlog.get_logger("test").debug("noisy")

    assert log_lines() == []


def test_exception_is_written_as_structured_data(log_lines: LogReader) -> None:
    try:
        raise ValueError("bad value")
    except ValueError:
        structlog.get_logger("test").exception("failed")

    (line,) = log_lines()
    assert line["level"] == "error"
    assert line["exception"][0]["exc_type"] == "ValueError"


def test_configuring_twice_does_not_duplicate_lines() -> None:
    # アプリの import と、テストや worker の起動が、どちらも設定を呼ぶ
    stream = io.StringIO()
    configure_logging(service="api", stream=io.StringIO())
    configure_logging(service="api", stream=stream)

    structlog.get_logger("test").info("once")
    logging.getLogger("other").warning("once too")

    assert len(stream.getvalue().splitlines()) == 2
    configure_logging(service="api")


@pytest.mark.parametrize(
    "key",
    ["authorization", "cookie", "access_token", "password", "api_key", "open_ai_api_key"],
)
def test_secret_values_are_redacted(log_lines: LogReader, key: str) -> None:
    structlog.get_logger("test").info("with_secret", **{key: "secret-value-123"})

    raw = json.dumps(log_lines())
    assert "secret-value-123" not in raw
    assert "[redacted]" in raw


def test_secret_values_in_a_nested_dict_are_redacted(log_lines: LogReader) -> None:
    structlog.get_logger("test").info(
        "with_headers",
        headers={"Authorization": "Bearer secret-value-123", "accept": "application/json"},
    )

    (line,) = log_lines()
    assert "secret-value-123" not in json.dumps(line)
    assert line["headers"]["accept"] == "application/json"


def test_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MISURA_ENVIRONMENT", "production")
    monkeypatch.setenv("MISURA_RELEASE", "deadbee")
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.environment == "production"
    assert settings.release == "deadbee"
    get_settings.cache_clear()


def test_a_traceback_does_not_carry_the_values_of_variables(log_lines: LogReader) -> None:
    # structlog の既定は、変数の値も出す。記録の本文や API キーが、ログに残る
    def fail() -> None:
        raw_text = "母の病院に電話する"
        raise ValueError(len(raw_text))

    try:
        fail()
    except ValueError:
        structlog.get_logger("test").exception("failed")

    (line,) = log_lines()
    frame = line["exception"][0]["frames"][-1]
    assert frame["name"] == "fail"
    assert "母の病院" not in json.dumps(line, ensure_ascii=False)
