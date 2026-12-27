from uuid import UUID

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from limits.aio.storage import MemoryStorage
from pydantic import BaseModel

from misura.api.dependencies import RateLimited, get_principal, get_rate_limiter
from misura.api.main import create_app
from misura.auth.principal import Principal
from misura.core.config import get_settings
from misura.core.errors import RateLimitExceededError
from misura.core.rate_limit import RateLimit, RateLimiter

_OWNER_ID = UUID("11111111-1111-4111-8111-111111111111")
_RULE = RateLimit(name="probe", windows=("3/minute",))


class _Body(BaseModel):
    text: str


class _SpyLimiter:
    """呼ばれた `(rule, user_id)` を覚え、`reject` が真なら、上限の超過にする。"""

    def __init__(self, *, reject: bool = False) -> None:
        self.calls: list[tuple[RateLimit, UUID]] = []
        self.reject = reject

    async def check(self, rule: RateLimit, user_id: UUID) -> None:
        self.calls.append((rule, user_id))
        if self.reject:
            raise RateLimitExceededError(retry_after_seconds=7)


def _client(limiter: _SpyLimiter, *, authenticated: bool = True) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    if authenticated:
        app.dependency_overrides[get_principal] = lambda: Principal(
            user_id=_OWNER_ID, permissions=frozenset()
        )
    executed: list[str] = []

    @app.get("/probe", dependencies=[Depends(RateLimited(_RULE))])
    def probe() -> dict[str, list[str]]:
        executed.append("probe")
        return {"executed": executed}

    @app.post("/probe-body", dependencies=[Depends(RateLimited(_RULE))])
    def probe_body(body: _Body) -> dict[str, str]:
        return {"text": body.text}

    return TestClient(app)


def test_an_authenticated_request_is_counted_for_its_user_and_rule() -> None:
    limiter = _SpyLimiter()

    response = _client(limiter).get("/probe")

    assert response.status_code == 200
    assert limiter.calls == [(_RULE, _OWNER_ID)]


def test_a_request_without_authentication_is_not_counted() -> None:
    limiter = _SpyLimiter()

    response = _client(limiter, authenticated=False).get("/probe")

    assert response.status_code == 401
    assert limiter.calls == []


def test_a_request_over_the_limit_is_answered_with_429_and_the_handler_does_not_run() -> None:
    limiter = _SpyLimiter(reject=True)

    response = _client(limiter).get("/probe")

    assert response.status_code == 429
    assert response.headers["retry-after"] == "7"
    assert response.json()["type"].endswith("/problems/rate-limited")


def test_the_limit_is_checked_before_the_body_is_validated() -> None:
    limiter = _SpyLimiter(reject=True)

    response = _client(limiter).post("/probe-body", json={"wrong": 1})

    assert response.status_code == 429


def test_a_request_with_an_invalid_body_is_still_counted() -> None:
    limiter = _SpyLimiter()

    response = _client(limiter).post("/probe-body", json={"wrong": 1})

    assert response.status_code == 422
    assert limiter.calls == [(_RULE, _OWNER_ID)]


@pytest.fixture
def clean_limiter_cache():
    get_settings.cache_clear()
    get_rate_limiter.cache_clear()
    yield
    get_settings.cache_clear()
    get_rate_limiter.cache_clear()


def test_get_rate_limiter_builds_one_limiter_from_the_redis_url(
    monkeypatch: pytest.MonkeyPatch, clean_limiter_cache: None
) -> None:
    built: list[str] = []

    def from_redis_url(cls: type[RateLimiter], redis_url: str) -> RateLimiter:
        built.append(redis_url)
        return cls(MemoryStorage())

    monkeypatch.setenv("MISURA_REDIS_URL", "redis://example.invalid:6379/3")
    monkeypatch.setattr(RateLimiter, "from_redis_url", classmethod(from_redis_url))

    first = get_rate_limiter()
    second = get_rate_limiter()

    assert first is second
    assert built == ["redis://example.invalid:6379/3"]
