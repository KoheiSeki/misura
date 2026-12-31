from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4, uuid7

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from misura.core.config import get_settings
from misura.db.engine import dispose_engine, get_engine
from misura.modules.usage.repository import UsageRepository

_SINCE = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)


@pytest.fixture
async def session() -> AsyncGenerator[AsyncSession]:
    if not get_settings().database_url:
        pytest.skip("MISURA_DATABASE_URL is not configured")
    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    try:
        async with factory() as session:
            try:
                yield session
            finally:
                await session.rollback()
    except OperationalError:
        pytest.skip("PostgreSQL is not reachable at MISURA_DATABASE_URL")
    finally:
        await dispose_engine()


async def _insert_user(session: AsyncSession) -> UUID:
    user_id = uuid4()
    await session.execute(text("INSERT INTO auth.users (id) VALUES (:id)"), {"id": user_id})
    return user_id


async def _insert_event(
    session: AsyncSession,
    user_id: UUID,
    operation: str,
    *,
    created_at: datetime,
    outcome: str = "succeeded",
) -> None:
    await session.execute(
        text(
            "INSERT INTO app.ai_usage_events "
            "(id, user_id, operation, model, outcome, trace_id, created_at) "
            "VALUES (:id, :user_id, :operation, 'test', :outcome, :trace_id, :created_at)"
        ),
        {
            "id": uuid7(),
            "user_id": user_id,
            "operation": operation,
            "outcome": outcome,
            "trace_id": "a" * 32,
            "created_at": created_at,
        },
    )


@pytest.mark.integration
async def test_the_calls_since_the_start_are_counted_by_operation(session: AsyncSession) -> None:
    user_id, other_id = await _insert_user(session), await _insert_user(session)
    later = _SINCE + timedelta(days=3)
    # 始まりちょうどの行は入り、その直前の行は入らない
    await _insert_event(session, user_id, "classify", created_at=_SINCE)
    await _insert_event(session, user_id, "classify", created_at=_SINCE - timedelta(microseconds=1))
    # 失敗した呼び出しも 1 回
    await _insert_event(session, user_id, "classify", created_at=later, outcome="failed")
    await _insert_event(session, user_id, "embed_query", created_at=later)
    await _insert_event(session, other_id, "classify", created_at=later)

    counts = await UsageRepository(session).count_by_operation(user_id, since=_SINCE)

    assert counts == {"classify": 2, "embed_query": 1}


@pytest.mark.integration
async def test_a_user_without_calls_has_no_counts(session: AsyncSession) -> None:
    user_id = await _insert_user(session)

    assert await UsageRepository(session).count_by_operation(user_id, since=_SINCE) == {}
