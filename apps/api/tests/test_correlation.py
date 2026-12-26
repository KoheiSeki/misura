import dataclasses
import re
from collections.abc import Iterator
from uuid import UUID

import pytest
import structlog
from fastapi.testclient import TestClient
from log_helpers import LogReader
from structlog.contextvars import clear_contextvars, get_contextvars

from misura.api.dependencies import get_principal
from misura.api.main import create_app
from misura.auth.principal import Principal
from misura.core.correlation import (
    Correlation,
    bind_correlation,
    current_correlation,
    new_trace_id,
)

_TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"


@pytest.fixture(autouse=True)
def _clean_context() -> Iterator[None]:
    clear_contextvars()
    yield
    clear_contextvars()


def test_nothing_is_bound_by_default() -> None:
    assert current_correlation() == Correlation(request_id=None, trace_id=None)


def test_bound_ids_are_readable() -> None:
    bind_correlation(request_id="request-1", trace_id=_TRACE_ID)

    assert current_correlation() == Correlation(request_id="request-1", trace_id=_TRACE_ID)


def test_none_is_not_bound() -> None:
    # 定期バッチ起因の job には、request id が無い。null を出さず、項目ごと出さない
    bind_correlation(request_id=None, trace_id=_TRACE_ID)

    assert current_correlation() == Correlation(request_id=None, trace_id=_TRACE_ID)
    assert "request_id" not in get_contextvars()


def test_bound_ids_are_added_to_every_log_line(log_lines: LogReader) -> None:
    bind_correlation(request_id="request-1", trace_id=_TRACE_ID)

    structlog.get_logger().info("something_happened")

    (line,) = log_lines()
    assert line["requestId"] == "request-1"
    assert line["traceId"] == _TRACE_ID


def test_a_correlation_cannot_be_changed() -> None:
    correlation = Correlation(request_id="request-1", trace_id=_TRACE_ID)

    with pytest.raises(dataclasses.FrozenInstanceError):
        correlation.request_id = "other"  # type: ignore[misc]


def test_a_new_trace_id_is_32_lowercase_hex_digits() -> None:
    assert re.fullmatch(r"[0-9a-f]{32}", new_trace_id())


def test_new_trace_ids_differ() -> None:
    assert len({new_trace_id() for _ in range(100)}) == 100


def test_the_ids_of_a_request_are_what_current_correlation_reads() -> None:
    # request_context が bind した値を、ハンドラの中で、同じ名前で読めること。
    # (DB の列の既定値は、ここで読んだ値を、INSERT のときに使う)
    seen: list[Correlation] = []

    def lookup(_owner_id: UUID) -> str:
        seen.append(current_correlation())
        return "resource"

    app = create_app(resource_lookup=lookup)
    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id=UUID("11111111-1111-4111-8111-111111111111"), permissions=frozenset()
    )

    response = TestClient(app).get(
        "/api/v1/protected-resource",
        headers={
            "X-Request-ID": "request-abc",
            "traceparent": f"00-{_TRACE_ID}-00f067aa0ba902b7-01",
        },
    )

    assert response.status_code == 200
    assert seen == [Correlation(request_id="request-abc", trace_id=_TRACE_ID)]
