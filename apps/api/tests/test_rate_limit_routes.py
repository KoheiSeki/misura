from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from misura.api.dependencies import get_principal, get_rate_limiter
from misura.api.main import create_app
from misura.api.rate_limits import AI_RETRY, CAPTURE_CREATE, DEFAULT, SEARCH
from misura.auth.principal import Principal
from misura.core.errors import RateLimitExceededError
from misura.core.rate_limit import RateLimit

_OWNER_ID = UUID("11111111-1111-4111-8111-111111111111")
_ID = "0198f0c2-7c1a-7000-8000-000000000001"


class _RejectingLimiter:
    """すべての要求を、上限の超過にして、数えた規則を覚える。

    経路の dependency が、service(DB の session)より先に動くことも、これで確かめる。
    DB が無い環境で、429 が返れば、service は作られていない。
    """

    def __init__(self) -> None:
        self.rules: list[RateLimit] = []

    async def check(self, rule: RateLimit, _user_id: UUID) -> None:
        self.rules.append(rule)
        raise RateLimitExceededError(retry_after_seconds=30)


def _client(limiter: _RejectingLimiter) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id=_OWNER_ID, permissions=frozenset()
    )
    return TestClient(app)


_ROUTES = [
    ("POST", "/api/v1/captures", CAPTURE_CREATE),
    ("POST", f"/api/v1/captures/{_ID}/retry", AI_RETRY),
    ("POST", f"/api/v1/captures/{_ID}/replies", AI_RETRY),
    ("GET", f"/api/v1/captures/{_ID}/messages", DEFAULT),
    ("POST", f"/api/v1/digest-reports/{_ID}/retry", AI_RETRY),
    ("GET", "/api/v1/captures/search?q=milk", SEARCH),
    ("POST", f"/api/v1/captures/{_ID}/scenario/accept", DEFAULT),
    ("POST", f"/api/v1/captures/{_ID}/scenario/done", DEFAULT),
    ("DELETE", f"/api/v1/captures/{_ID}/scenario/done", DEFAULT),
    ("GET", "/api/v1/captures/today", DEFAULT),
    ("GET", f"/api/v1/captures/{_ID}", DEFAULT),
    ("GET", "/api/v1/captures", DEFAULT),
    ("PATCH", f"/api/v1/captures/{_ID}", DEFAULT),
    ("DELETE", f"/api/v1/captures/{_ID}", DEFAULT),
    ("GET", "/api/v1/digest-reports", DEFAULT),
    ("GET", "/api/v1/usage", DEFAULT),
]


@pytest.mark.parametrize(
    ("method", "path", "rule"), _ROUTES, ids=[f"{m} {p.split('?')[0]}" for m, p, _ in _ROUTES]
)
def test_each_route_is_counted_with_its_rule(method: str, path: str, rule: RateLimit) -> None:
    limiter = _RejectingLimiter()

    response = _client(limiter).request(method, path)

    assert response.status_code == 429
    assert response.headers["retry-after"] == "30"
    assert limiter.rules == [rule]


def test_every_route_of_the_api_has_a_rule() -> None:
    schema = create_app().openapi()
    documented = {
        (method.upper(), path)
        for path, item in schema["paths"].items()
        if path.startswith(("/api/v1/captures", "/api/v1/digest-reports", "/api/v1/usage"))
        for method in item
    }

    assert len(_ROUTES) == len(documented)


def test_health_endpoints_are_not_limited() -> None:
    limiter = _RejectingLimiter()

    response = _client(limiter).get("/health/live")

    assert response.status_code == 200
    assert limiter.rules == []


def test_a_browser_can_read_the_retry_after_header_of_a_429() -> None:
    response = _client(_RejectingLimiter()).get(
        "/api/v1/captures/today", headers={"Origin": "http://localhost:3000"}
    )

    assert response.status_code == 429
    exposed = response.headers["access-control-expose-headers"]
    assert "retry-after" in exposed.lower()
