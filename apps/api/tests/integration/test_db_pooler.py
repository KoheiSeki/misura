import asyncio
import os

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from misura.db.engine import engine_options

# 同時に開くセッションの数と回数。既定の設定は、接続が再利用されたときに初めて失敗するので、
# 1 回きりの接続ではなく、同時に多数開いて、接続を使い回させる
_CONCURRENT_SESSIONS = 60
_ROUNDS = 3


def _pooler_url() -> str:
    url = os.environ.get("MISURA_TEST_POOLER_DATABASE_URL", "")
    if not url:
        pytest.skip("MISURA_TEST_POOLER_DATABASE_URL is not configured")
    return url


async def _require_reachable(engine: AsyncEngine) -> None:
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except OperationalError, OSError:
        await engine.dispose()
        pytest.skip("The pooler is not reachable at MISURA_TEST_POOLER_DATABASE_URL")


async def _run_short_sessions(engine: AsyncEngine) -> list[BaseException]:
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def one_session(number: int) -> None:
        async with factory() as session:
            # 文の種類を変え、同じ文も繰り返す
            await session.scalar(text("SELECT cast(:n AS int) + 1"), {"n": number})
            await session.scalar(text("SELECT count(*) FROM app.captures"))
            await session.scalar(text("SELECT cast(:s AS text) || 'a'"), {"s": str(number % 5)})
            await session.commit()

    failures: list[BaseException] = []
    for _ in range(_ROUNDS):
        results = await asyncio.gather(
            *(one_session(number) for number in range(_CONCURRENT_SESSIONS)),
            return_exceptions=True,
        )
        failures.extend(result for result in results if isinstance(result, BaseException))
    return failures


@pytest.mark.integration
async def test_short_sessions_run_concurrently_through_the_pooler() -> None:
    engine = create_async_engine(_pooler_url(), **engine_options())
    await _require_reachable(engine)
    try:
        failures = await _run_short_sessions(engine)
    finally:
        await engine.dispose()

    assert failures == []


@pytest.mark.integration
async def test_server_connections_stay_within_the_app_side_pool() -> None:
    # session モードは、クライアントの接続 1 本につき、サーバーの接続を 1 本専有する。
    # 同時に 60 個のセッションを開いても、DB の接続は、アプリ側のプールの上限を超えない
    options = engine_options()
    limit = options["pool_size"] + options["max_overflow"]
    engine = create_async_engine(_pooler_url(), **options)
    await _require_reachable(engine)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    backend_pids: set[int] = set()

    async def one_session() -> None:
        async with factory() as session:
            backend_pids.add(await session.scalar(text("SELECT pg_backend_pid()")))
            await session.commit()

    try:
        for _ in range(_ROUNDS):
            await asyncio.gather(*(one_session() for _ in range(_CONCURRENT_SESSIONS)))
    finally:
        await engine.dispose()

    assert 1 <= len(backend_pids) <= limit


async def _kill_pooled_connection_then_query(*, pre_ping: bool) -> None:
    url = _pooler_url()
    engine = create_async_engine(url, pool_size=1, max_overflow=0, pool_pre_ping=pre_ping)
    killer = create_async_engine(url, pool_size=1, max_overflow=0)
    await _require_reachable(engine)
    try:
        async with engine.connect() as connection:
            backend_pid = await connection.scalar(text("SELECT pg_backend_pid()"))
            await connection.rollback()
        async with killer.connect() as connection:
            await connection.execute(
                text("SELECT pg_terminate_backend(:pid)"), {"pid": backend_pid}
            )
            await connection.commit()
        await asyncio.sleep(0.5)
        async with engine.connect() as connection:
            await connection.scalar(text("SELECT 1"))
    finally:
        await engine.dispose()
        await killer.dispose()


@pytest.mark.integration
async def test_a_connection_killed_while_idle_in_the_pool_is_replaced() -> None:
    await _kill_pooled_connection_then_query(pre_ping=engine_options()["pool_pre_ping"])


@pytest.mark.integration
async def test_without_pre_ping_a_killed_pooled_connection_fails_the_next_query() -> None:
    # 対照の試験。pool_pre_ping が、上の試験の成否を分けていることを保証する
    with pytest.raises(DBAPIError):
        await _kill_pooled_connection_then_query(pre_ping=False)


@pytest.mark.integration
async def test_a_transaction_local_setting_does_not_leak_to_the_next_transaction() -> None:
    engine = create_async_engine(_pooler_url(), **engine_options())
    await _require_reachable(engine)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            await session.execute(text("SELECT set_config('app.user_id', 'user-a', true)"))
            inside = await session.scalar(text("SELECT current_setting('app.user_id', true)"))
            await session.commit()
        later: list[str | None] = []
        for _ in range(6):
            async with factory() as session:
                value = await session.scalar(text("SELECT current_setting('app.user_id', true)"))
                later.append(value)
                await session.commit()
    finally:
        await engine.dispose()

    assert inside == "user-a"
    # 設定の無い行は、空文字か null で返る。どちらでも、前の値は見えない
    assert all(value in ("", None) for value in later)
