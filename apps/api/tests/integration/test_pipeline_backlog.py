"""`app.pipeline_backlog` の数え方と、api のロールから呼べることを、本物の DB で確かめる。"""

import os
from collections.abc import AsyncGenerator
from datetime import timedelta
from uuid import UUID, uuid4, uuid7

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from misura.core.config import get_settings
from misura.db.engine import dispose_engine, get_engine

pytestmark = pytest.mark.integration

_RUNTIME_URL = "MISURA_API_DATABASE_URL"
_STALLED_AFTER = timedelta(minutes=20)
_LONG_AGO = timedelta(days=3650)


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


async def _insert_capture(
    session: AsyncSession, user_id: UUID, status: str, *, age: timedelta
) -> None:
    await session.execute(
        text(
            "INSERT INTO app.captures "
            "(id, user_id, raw_text, status, idempotency_key, request_hash, updated_at) "
            "VALUES (:id, :user_id, '本文', :status, :key, :hash, now() - CAST(:age AS interval))"
        ),
        {
            "id": uuid7(),
            "user_id": user_id,
            "status": status,
            "key": str(uuid4()),
            "hash": "a" * 64,
            "age": age,
        },
    )


async def _insert_outbox(
    session: AsyncSession, user_id: UUID, status: str, *, age: timedelta
) -> None:
    await session.execute(
        text(
            "INSERT INTO app.outbox_events "
            "(id, user_id, aggregate_type, aggregate_id, event_type, processing_generation, "
            "status, available_at) "
            "VALUES (:id, :user_id, 'capture', :capture_id, 'capture.processing_requested', 1, "
            ":status, now() - CAST(:age AS interval))"
        ),
        {
            "id": uuid7(),
            "user_id": user_id,
            "capture_id": uuid7(),
            "status": status,
            "age": age,
        },
    )


async def _backlog(session: AsyncSession) -> tuple[float, int]:
    result = await session.execute(
        text("SELECT * FROM app.pipeline_backlog(:stalled_after)"),
        {"stalled_after": _STALLED_AFTER},
    )
    row = result.one()
    return row.oldest_pending_seconds, row.stalled_captures


async def test_the_delay_is_counted_from_the_time_the_event_should_have_been_sent(
    session: AsyncSession,
) -> None:
    await _insert_outbox(session, await _insert_user(session), "pending", age=_LONG_AGO)

    oldest_pending_seconds, _ = await _backlog(session)

    assert oldest_pending_seconds == pytest.approx(_LONG_AGO.total_seconds())


async def test_events_that_are_sent_or_wait_for_next_month_are_not_a_delay(
    session: AsyncSession,
) -> None:
    before, _ = await _backlog(session)
    user_id = await _insert_user(session)
    await _insert_outbox(session, user_id, "published", age=_LONG_AGO)
    # 月の上限で止めた Capture の再開の予約。来月 1 日まで、pending のまま待つのが正しい
    await _insert_outbox(session, user_id, "pending", age=-timedelta(days=20))

    assert (await _backlog(session))[0] == before


async def test_unfinished_captures_of_every_user_are_counted(session: AsyncSession) -> None:
    _, before = await _backlog(session)
    # processing は、job の途中で止まったもの。pending は、配送した後で job が失われたもの
    await _insert_capture(
        session, await _insert_user(session), "processing", age=timedelta(minutes=21)
    )
    await _insert_capture(
        session, await _insert_user(session), "pending", age=timedelta(minutes=21)
    )

    assert (await _backlog(session))[1] == before + 2


async def test_captures_that_are_recent_or_not_waiting_are_not_counted(
    session: AsyncSession,
) -> None:
    _, before = await _backlog(session)
    user_id = await _insert_user(session)
    await _insert_capture(session, user_id, "processing", age=timedelta(minutes=19))
    for status in ("on_hold", "failed", "completed"):
        await _insert_capture(session, user_id, status, age=_LONG_AGO)

    assert (await _backlog(session))[1] == before


async def test_the_role_of_the_api_sees_the_total_without_a_user(session: AsyncSession) -> None:
    url = os.environ.get(_RUNTIME_URL)
    if not url:
        pytest.skip(f"{_RUNTIME_URL} is not configured")
    user_id = await _insert_user(session)
    # 別の接続から見えるように commit する。outbox の無い pending の行は、worker が動いていても
    # 処理されない
    await _insert_capture(session, user_id, "pending", age=_LONG_AGO)
    await session.commit()
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with async_sessionmaker(engine)() as runtime:
            visible = await runtime.scalar(text("SELECT count(*) FROM app.captures"))
            _, stalled_captures = await _backlog(runtime)
    finally:
        await engine.dispose()
        await session.execute(text("DELETE FROM auth.users WHERE id = :id"), {"id": user_id})
        await session.commit()

    assert visible == 0
    assert stalled_captures >= 1


@pytest.mark.parametrize("role", ["anon", "authenticated"])
async def test_the_roles_of_the_browser_cannot_call_it(session: AsyncSession, role: str) -> None:
    allowed = await session.scalar(
        text("SELECT has_function_privilege(:role, 'app.pipeline_backlog(interval)', 'EXECUTE')"),
        {"role": role},
    )

    assert allowed is False
