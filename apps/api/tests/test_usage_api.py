from datetime import UTC, date, datetime
from uuid import UUID

from fastapi.testclient import TestClient

from misura.api.dependencies import get_principal
from misura.api.main import create_app
from misura.auth.principal import Principal
from misura.modules.usage.router import _get_usage_service
from misura.modules.usage.types import MonthlyUsage

OWNER_ID = UUID("11111111-1111-4111-8111-111111111111")


class FakeUsageService:
    def __init__(self) -> None:
        self.user_ids: list[UUID] = []

    async def get_monthly_usage(self, user_id: UUID) -> MonthlyUsage:
        self.user_ids.append(user_id)
        return MonthlyUsage(
            period_start=date(2026, 12, 1),
            resets_at=datetime(2026, 12, 31, 15, 0, tzinfo=UTC),
            limit=3000,
            capture_count=3,
            digest_count=0,
            search_count=1,
        )


def _client(fake: FakeUsageService, *, authenticated: bool = True) -> TestClient:
    app = create_app()
    app.dependency_overrides[_get_usage_service] = lambda: fake
    if authenticated:
        app.dependency_overrides[get_principal] = lambda: Principal(
            user_id=OWNER_ID, permissions=frozenset()
        )
    return TestClient(app)


def test_the_usage_requires_a_token() -> None:
    response = _client(FakeUsageService(), authenticated=False).get("/api/v1/usage")

    assert response.status_code == 401
    assert response.json()["type"].endswith("/unauthorized")


def test_the_usage_of_the_user_is_returned() -> None:
    fake = FakeUsageService()

    response = _client(fake).get("/api/v1/usage")

    assert response.status_code == 200
    assert response.json()["data"] == {
        "periodStart": "2026-12-01",
        "limit": 3000,
        "totalCount": 4,
        "captureCount": 3,
        "digestCount": 0,
        "searchCount": 1,
    }
    assert fake.user_ids == [OWNER_ID]
