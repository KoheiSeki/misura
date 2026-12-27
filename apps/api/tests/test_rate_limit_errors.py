from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from misura.api.dependencies import get_principal
from misura.api.main import create_app
from misura.auth.principal import Principal
from misura.core.errors import ApplicationError, AuthenticationError, RateLimitExceededError

_OWNER_ID = UUID("11111111-1111-4111-8111-111111111111")
_DETAIL = "Too many requests. Try again after the time given in the Retry-After header."


def _client(error: ApplicationError) -> TestClient:
    def lookup(_owner_id: UUID) -> str:
        raise error

    app = create_app(resource_lookup=lookup)
    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id=_OWNER_ID, permissions=frozenset()
    )
    return TestClient(app)


def test_the_error_describes_a_429_problem() -> None:
    error = RateLimitExceededError(retry_after_seconds=12)

    assert isinstance(error, ApplicationError)
    assert error.status == 429
    assert error.problem_type == "rate-limited"
    assert error.title == "Too many requests"
    assert error.detail == _DETAIL
    assert error.retry_after_seconds == 12


def test_the_response_is_a_problem_with_a_retry_after_header() -> None:
    response = _client(RateLimitExceededError(retry_after_seconds=12)).get(
        "/api/v1/protected-resource", headers={"X-Request-ID": "request-abc"}
    )

    assert response.status_code == 429
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["retry-after"] == "12"
    body = response.json()
    assert body["type"].endswith("/problems/rate-limited")
    assert body["status"] == 429
    assert body["requestId"] == "request-abc"
    assert body["detail"] == _DETAIL
    assert "retryAfter" not in body


def test_other_errors_do_not_get_a_retry_after_header() -> None:
    response = _client(AuthenticationError()).get("/api/v1/protected-resource")

    assert response.status_code == 401
    assert "retry-after" not in response.headers


@pytest.mark.parametrize("prefix", ["/api/v1/captures", "/api/v1/digest-reports"])
def test_every_operation_documents_the_429_problem(prefix: str) -> None:
    schema = create_app().openapi()

    operations = [
        (path, method, operation)
        for path, item in schema["paths"].items()
        if path.startswith(prefix)
        for method, operation in item.items()
    ]
    assert operations
    for path, method, operation in operations:
        assert "429" in operation["responses"], f"{method} {path} does not document 429"
