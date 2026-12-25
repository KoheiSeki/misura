import re
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from log_helpers import LogReader

from misura.api import health as health_module
from misura.api.dependencies import get_principal
from misura.api.main import create_app
from misura.auth.principal import Principal

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
TRACEPARENT = f"00-{TRACE_ID}-00f067aa0ba902b7-01"
UUID_PATTERN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _completed(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [line for line in lines if line["event"] == "request_completed"]


def test_one_line_is_written_for_each_request(log_lines: LogReader, client: TestClient) -> None:
    response = client.get("/api/v1/health")

    (line,) = _completed(log_lines())
    assert line["method"] == "GET"
    assert line["route"] == "/api/v1/health"
    assert line["statusCode"] == 200
    assert line["durationMs"] >= 0
    assert line["level"] == "info"
    assert line["requestId"] == response.headers["x-request-id"]
    assert re.fullmatch(r"[0-9a-f]{32}", line["traceId"])


def test_route_is_the_template_and_not_the_path(log_lines: LogReader, client: TestClient) -> None:
    # 値の違う path ごとに、別の route になると、集計できない。user の値も、ログに残る
    client.post("/api/v1/captures/not-a-uuid/retry")

    (line,) = _completed(log_lines())
    assert line["route"] == "/api/v1/captures/{capture_id}/retry"
    assert "not-a-uuid" not in str(line)


def test_unmatched_path_has_no_route(log_lines: LogReader, client: TestClient) -> None:
    client.get("/no/such/path/12345")

    (line,) = _completed(log_lines())
    assert line["statusCode"] == 404
    assert line.get("route") is None
    assert "12345" not in str(line)


def test_a_valid_request_id_from_the_client_is_kept(
    log_lines: LogReader, client: TestClient
) -> None:
    response = client.get("/api/v1/health", headers={"X-Request-ID": "req-abc.123_X"})

    assert response.headers["x-request-id"] == "req-abc.123_X"
    assert _completed(log_lines())[0]["requestId"] == "req-abc.123_X"


@pytest.mark.parametrize(
    "supplied",
    ["x" * 65, "has space", "<script>alert(1)</script>", "a/b", "a;b", "back\\slash"],
)
def test_an_unsafe_request_id_is_replaced(
    log_lines: LogReader, client: TestClient, supplied: str
) -> None:
    # ログに入る値なので、長さと文字種を制限する。偽の行や、巨大な値を、入れさせない
    response = client.get("/api/v1/health", headers={"X-Request-ID": supplied})

    issued = response.headers["x-request-id"]
    assert UUID_PATTERN.fullmatch(issued)
    assert _completed(log_lines())[0]["requestId"] == issued


def test_trace_id_is_taken_from_a_valid_traceparent(
    log_lines: LogReader, client: TestClient
) -> None:
    client.get("/api/v1/health", headers={"traceparent": TRACEPARENT})

    assert _completed(log_lines())[0]["traceId"] == TRACE_ID


@pytest.mark.parametrize(
    "traceparent",
    [
        "garbage",
        f"00-{'0' * 32}-00f067aa0ba902b7-01",
        f"00-{TRACE_ID[:-1]}-00f067aa0ba902b7-01",
        f"00-{TRACE_ID.upper()}-00f067aa0ba902b7-01",
    ],
)
def test_an_invalid_traceparent_is_replaced_with_a_new_trace_id(
    log_lines: LogReader, client: TestClient, traceparent: str
) -> None:
    client.get("/api/v1/health", headers={"traceparent": traceparent})

    trace_id = _completed(log_lines())[0]["traceId"]
    assert re.fullmatch(r"[0-9a-f]{32}", trace_id)
    assert trace_id not in traceparent
    assert trace_id != "0" * 32


def test_the_context_does_not_leak_into_the_next_request(
    log_lines: LogReader, client: TestClient
) -> None:
    client.get("/api/v1/health", headers={"X-Request-ID": "first", "traceparent": TRACEPARENT})
    client.get("/api/v1/health")

    first, second = _completed(log_lines())
    assert first["requestId"] == "first"
    assert second["requestId"] != "first"
    assert second["traceId"] != TRACE_ID


def test_lines_written_while_handling_carry_the_request_id(
    log_lines: LogReader, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def failing_check() -> None:
        raise OSError("connection refused")

    monkeypatch.setattr(health_module, "check_database", failing_check)

    response = client.get("/health/ready", headers={"X-Request-ID": "ready-1"})

    assert response.status_code == 503
    (warning,) = [line for line in log_lines() if line["event"] == "database_check_failed"]
    assert warning["requestId"] == "ready-1"


def test_health_checks_are_not_logged_as_requests(log_lines: LogReader, client: TestClient) -> None:
    # 監視の道具が、数秒おきに呼ぶ。毎回 1 行出すと、本物のリクエストが埋もれる
    client.get("/health/live")

    assert _completed(log_lines()) == []


def test_a_server_error_is_logged_with_the_request_id(log_lines: LogReader) -> None:
    def failing_lookup(_owner_id: UUID) -> str:
        raise RuntimeError("database unavailable")

    app = create_app(resource_lookup=failing_lookup)
    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id=UUID("11111111-1111-4111-8111-111111111111"), permissions=frozenset()
    )

    response = TestClient(app, raise_server_exceptions=False).get(
        "/api/v1/protected-resource", headers={"X-Request-ID": "request-500"}
    )

    assert response.status_code == 500
    lines = log_lines()
    (completed,) = _completed(lines)
    assert completed["statusCode"] == 500
    assert completed["level"] == "error"
    assert completed["requestId"] == "request-500"
    # 例外の詳細(スタックトレース)は、ログにだけある。応答には出ない
    (failure,) = [line for line in lines if "exception" in line]
    assert failure["requestId"] == "request-500"
    assert "database unavailable" not in response.text


def test_the_authorization_header_never_reaches_the_log(
    log_lines: LogReader, client: TestClient
) -> None:
    client.get("/api/v1/me", headers={"Authorization": "Bearer secret-token-123"})

    assert "secret-token-123" not in str(log_lines())
