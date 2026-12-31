from datetime import UTC, date, datetime
from typing import cast, get_args
from uuid import UUID

import pytest
from profile_helpers import FakeProfileRepository, as_profile_repository

from misura.ai.usage import AiOperation
from misura.modules.usage.repository import UsageRepository
from misura.modules.usage.service import UsageService
from misura.modules.usage.types import MonthlyUsage

OWNER_ID = UUID("11111111-1111-4111-8111-111111111111")
_NOW = datetime(2026, 12, 20, 3, 0, tzinfo=UTC)


class FakeUsageRepository:
    def __init__(self, counts: dict[str, int] | None = None) -> None:
        self.counts = counts or {}
        self.queries: list[tuple[UUID, datetime]] = []

    async def count_by_operation(self, user_id: UUID, *, since: datetime) -> dict[str, int]:
        self.queries.append((user_id, since))
        return self.counts


def _service(
    usage: FakeUsageRepository, *, timezone: str = "Asia/Tokyo", now: datetime = _NOW
) -> UsageService:
    return UsageService(
        usage=cast(UsageRepository, usage),
        profiles=as_profile_repository(FakeProfileRepository(timezone)),
        monthly_limit=3000,
        clock=lambda: now,
    )


async def test_the_counts_are_grouped_for_the_screen() -> None:
    usage = FakeUsageRepository(
        {
            "classify": 100,
            "clarify": 20,
            "extract_details": 30,
            "embed_document": 90,
            "review_summary": 4,
            "embed_query": 50,
        }
    )

    result = await _service(usage).get_monthly_usage(OWNER_ID)

    assert result == MonthlyUsage(
        period_start=date(2026, 12, 1),
        resets_at=datetime(2026, 12, 31, 15, 0, tzinfo=UTC),
        limit=3000,
        capture_count=240,
        digest_count=4,
        search_count=50,
    )
    assert result.total_count == 294


async def test_a_month_without_calls_is_zero() -> None:
    result = await _service(FakeUsageRepository()).get_monthly_usage(OWNER_ID)

    assert (result.capture_count, result.digest_count, result.search_count) == (0, 0, 0)
    assert result.total_count == 0


@pytest.mark.parametrize("operation", get_args(AiOperation))
async def test_every_operation_is_counted_once(operation: str) -> None:
    # 処理の種類を足したときに、合計から漏れるのを防ぐ
    result = await _service(FakeUsageRepository({operation: 1})).get_monthly_usage(OWNER_ID)

    assert result.total_count == 1


@pytest.mark.parametrize(
    ("now", "timezone", "period_start", "since"),
    [
        # 日本では、もう 1 月 1 日の 0 時
        (
            datetime(2026, 12, 31, 15, 0, tzinfo=UTC),
            "Asia/Tokyo",
            date(2027, 1, 1),
            datetime(2026, 12, 31, 15, 0, tzinfo=UTC),
        ),
        # その 1 秒前は、まだ 12 月
        (
            datetime(2026, 12, 31, 14, 59, 59, tzinfo=UTC),
            "Asia/Tokyo",
            date(2026, 12, 1),
            datetime(2026, 11, 30, 15, 0, tzinfo=UTC),
        ),
        # 月の途中で夏時間が終わる。始まりは、夏時間の 0 時
        (
            datetime(2026, 11, 20, 12, 0, tzinfo=UTC),
            "America/New_York",
            date(2026, 11, 1),
            datetime(2026, 11, 1, 4, 0, tzinfo=UTC),
        ),
    ],
)
async def test_the_month_starts_at_midnight_in_the_timezone_of_the_user(
    now: datetime, timezone: str, period_start: date, since: datetime
) -> None:
    usage = FakeUsageRepository()

    result = await _service(usage, timezone=timezone, now=now).get_monthly_usage(OWNER_ID)

    assert result.period_start == period_start
    assert usage.queries == [(OWNER_ID, since)]


@pytest.mark.parametrize(
    ("now", "timezone", "resets_at"),
    [
        (_NOW, "Asia/Tokyo", datetime(2026, 12, 31, 15, 0, tzinfo=UTC)),
        # 夏時間が終わる月。始まりは UTC-4 で、次の月の始まりは UTC-5
        (
            datetime(2026, 11, 1, 5, 0, tzinfo=UTC),
            "America/New_York",
            datetime(2026, 12, 1, 5, 0, tzinfo=UTC),
        ),
    ],
)
async def test_the_usage_resets_at_midnight_of_the_next_month(
    now: datetime, timezone: str, resets_at: datetime
) -> None:
    service = _service(FakeUsageRepository(), timezone=timezone, now=now)

    assert (await service.get_monthly_usage(OWNER_ID)).resets_at == resets_at


@pytest.mark.parametrize(
    ("counts", "expected"),
    [
        ({}, False),
        ({"classify": 2999}, False),
        ({"classify": 3000}, True),
        # 1 件の処理の途中で超えることがある
        ({"classify": 3002}, True),
        # 内訳ではなく、検索と要約も足した合計で決める
        ({"classify": 2000, "embed_query": 999, "review_summary": 1}, True),
    ],
)
async def test_the_limit_is_reached_by_the_total(counts: dict[str, int], expected: bool) -> None:
    usage = await _service(FakeUsageRepository(counts)).get_monthly_usage(OWNER_ID)

    assert usage.is_limit_reached is expected
