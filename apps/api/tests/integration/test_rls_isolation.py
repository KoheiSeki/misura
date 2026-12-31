"""行レベルセキュリティ(RLS)が、利用者を分けることを、本物の DB とロールで確かめる。

api のロール(`misura_runtime_user`)と worker のロール(`misura_worker_user`)で、別々に
接続する。接続先は、環境変数で渡す(ローカルは `apps/api/.env.local` に書く。本番では、api と
worker が、それぞれ `MISURA_DATABASE_URL` に、自分のロールの URL を持つ)。

- `MISURA_API_DATABASE_URL`: `misura_runtime_user` で接続する URL
- `MISURA_WORKER_DATABASE_URL`: `misura_worker_user` で接続する URL

データを作って消すのは、`MISURA_DATABASE_URL`(RLS を迂回する管理用のロール)で行う。
どれかが無いか、DB に届かなければ、試験は飛ばす。
"""

import json
import os
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import date
from importlib import import_module
from uuid import UUID, uuid4, uuid7

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from misura.core.config import get_settings
from misura.db.engine import dispose_engine, get_engine
from misura.modules.captures.repository import CaptureRepository
from misura.modules.digests.constants import DIGEST_KIND_DAILY
from misura.modules.digests.repository import DigestRepository

session_module = import_module("misura.db.session")

_RUNTIME_URL = "MISURA_API_DATABASE_URL"
_WORKER_URL = "MISURA_WORKER_DATABASE_URL"


@dataclass(frozen=True)
class Users:
    a: UUID
    b: UUID
    capture_a: UUID
    capture_b: UUID


@pytest.fixture
async def runtime_engine() -> AsyncGenerator[AsyncEngine]:
    url = os.environ.get(_RUNTIME_URL)
    if not url:
        pytest.skip(f"{_RUNTIME_URL} is not configured")
    engine = create_async_engine(url, poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture
async def worker_engine() -> AsyncGenerator[AsyncEngine]:
    url = os.environ.get(_WORKER_URL)
    if not url:
        pytest.skip(f"{_WORKER_URL} is not configured")
    engine = create_async_engine(url, poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture
async def users() -> AsyncGenerator[Users]:
    """利用者 A と B を、それぞれ capture、outbox、digest の行つきで作り、あとで消す。"""

    if not get_settings().database_url:
        pytest.skip("MISURA_DATABASE_URL is not configured")
    a, b = uuid4(), uuid4()
    capture_a, capture_b = uuid7(), uuid7()
    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    try:
        async with factory() as session:
            for user_id, capture_id in ((a, capture_a), (b, capture_b)):
                await session.execute(
                    text("INSERT INTO auth.users (id) VALUES (:id)"), {"id": user_id}
                )
                await CaptureRepository(session).create_capture(
                    user_id,
                    capture_id=capture_id,
                    raw_text="本文",
                    idempotency_key=str(uuid4()),
                    request_hash="a" * 64,
                    outbox_id=uuid7(),
                )
                await DigestRepository(session).claim_report(
                    report_id=uuid7(),
                    user_id=user_id,
                    kind=DIGEST_KIND_DAILY,
                    period_start=date(2026, 12, 24),
                    timezone="UTC",
                    content_version="daily-digest-v1",
                    outbox_id=uuid7(),
                )
            await session.commit()
    except OperationalError:
        await dispose_engine()
        pytest.skip("PostgreSQL is not reachable at MISURA_DATABASE_URL")
    try:
        yield Users(a, b, capture_a, capture_b)
    finally:
        async with factory() as session:
            for user_id in (a, b):
                await session.execute(
                    text("DELETE FROM app.outbox_events WHERE user_id = :id"), {"id": user_id}
                )
                await session.execute(
                    text("DELETE FROM app.digest_reports WHERE user_id = :id"), {"id": user_id}
                )
                await session.execute(
                    text("DELETE FROM app.captures WHERE user_id = :id"), {"id": user_id}
                )
                await session.execute(
                    text("DELETE FROM auth.users WHERE id = :id"), {"id": user_id}
                )
            await session.commit()
        await dispose_engine()


async def _count(connection, table: str, user_id: UUID) -> int:
    result = await connection.execute(
        text(f"SELECT count(*) FROM app.{table} WHERE user_id = :id"),
        {"id": user_id},
    )
    return result.scalar_one()


async def _as_user(connection, user_id: UUID) -> None:
    await connection.execute(
        text("SELECT set_config('request.jwt.claims', :claims, true)"),
        {"claims": json.dumps({"sub": str(user_id)})},
    )


@pytest.mark.integration
async def test_the_runtime_role_cannot_bypass_row_level_security(
    runtime_engine: AsyncEngine,
) -> None:
    async with runtime_engine.connect() as connection:
        result = await connection.execute(
            text(
                "SELECT rolname, rolbypassrls, rolsuper FROM pg_roles WHERE rolname = current_user"
            )
        )
        rolname, bypass, superuser = result.one()

    assert rolname == "misura_runtime_user"
    assert bypass is False
    assert superuser is False


@pytest.mark.integration
@pytest.mark.parametrize(
    ("table", "own_rows"),
    # outbox_events は、capture の処理の依頼と、digest の生成の依頼で、1 人あたり 2 件
    [("profiles", 1), ("captures", 1), ("outbox_events", 2), ("digest_reports", 1)],
)
async def test_a_user_sees_only_their_own_rows(
    runtime_engine: AsyncEngine, users: Users, table: str, own_rows: int
) -> None:
    async with runtime_engine.connect() as connection:
        await _as_user(connection, users.a)
        mine = await _count(connection, table, users.a)
        theirs = await _count(connection, table, users.b)
        await connection.rollback()

    assert mine == own_rows
    assert theirs == 0


@pytest.mark.integration
async def test_a_user_cannot_read_another_users_row_by_its_id(
    runtime_engine: AsyncEngine, users: Users
) -> None:
    async with runtime_engine.connect() as connection:
        await _as_user(connection, users.a)
        result = await connection.execute(
            text("SELECT count(*) FROM app.captures WHERE id = :id"), {"id": users.capture_b}
        )
        await connection.rollback()

    assert result.scalar_one() == 0


@pytest.mark.integration
async def test_a_user_cannot_update_or_delete_another_users_row(
    runtime_engine: AsyncEngine, users: Users
) -> None:
    async with runtime_engine.connect() as connection:
        await _as_user(connection, users.a)
        updated = await connection.execute(
            text("UPDATE app.captures SET status = 'failed' WHERE id = :id"),
            {"id": users.capture_b},
        )
        deleted = await connection.execute(
            text("DELETE FROM app.captures WHERE id = :id"), {"id": users.capture_b}
        )
        await connection.rollback()

    assert updated.rowcount == 0
    assert deleted.rowcount == 0


@pytest.mark.integration
async def test_a_user_cannot_insert_a_row_for_another_user(
    runtime_engine: AsyncEngine, users: Users
) -> None:
    async with runtime_engine.connect() as connection:
        await _as_user(connection, users.a)
        with pytest.raises(DBAPIError, match="row-level security"):
            await connection.execute(
                text(
                    "INSERT INTO app.captures "
                    "(id, user_id, raw_text, idempotency_key, request_hash) "
                    "VALUES (:id, :user_id, 'x', :key, :hash)"
                ),
                {"id": uuid7(), "user_id": users.b, "key": "key-" + uuid4().hex, "hash": "a" * 64},
            )
        await connection.rollback()


@pytest.mark.integration
async def test_no_user_setting_means_no_rows_and_no_error(
    runtime_engine: AsyncEngine, users: Users
) -> None:
    del users
    async with runtime_engine.connect() as connection:
        count = (await connection.execute(text("SELECT count(*) FROM app.captures"))).scalar_one()
        await connection.rollback()

    assert count == 0


@pytest.mark.integration
async def test_the_user_setting_does_not_leak_to_the_next_transaction(
    runtime_engine: AsyncEngine, users: Users
) -> None:
    # プールの接続は、transaction をまたいで使い回される。set_config の第 3 引数が true なら、
    # 次の transaction では、設定が空になる(未設定ではなく空文字)。空文字の uuid 変換で
    # エラーにならず、1 行も見えないことを確かめる
    async with runtime_engine.connect() as connection:
        await _as_user(connection, users.a)
        assert await _count(connection, "captures", users.a) == 1
        await connection.commit()

        # 同じ接続の、次の transaction
        count = (await connection.execute(text("SELECT count(*) FROM app.captures"))).scalar_one()
        await connection.rollback()

    assert count == 0


@pytest.mark.integration
async def test_session_scope_with_a_user_shows_only_that_users_rows(
    monkeypatch: pytest.MonkeyPatch, runtime_engine: AsyncEngine, users: Users
) -> None:
    # アプリの `session_scope(user_id=...)` を、本物のロールの接続で動かす
    factory = async_sessionmaker(runtime_engine, expire_on_commit=False)
    monkeypatch.setattr(session_module, "_session_factory", lambda: factory)

    async with session_module.session_scope(user_id=users.a) as session:
        ids = (await session.execute(text("SELECT id FROM app.captures"))).scalars().all()

    assert list(ids) == [users.capture_a]


@pytest.mark.integration
async def test_the_worker_role_sees_and_updates_every_users_rows(
    worker_engine: AsyncEngine, users: Users
) -> None:
    async with worker_engine.connect() as connection:
        both = (
            await connection.execute(
                text("SELECT count(*) FROM app.captures WHERE id = ANY(:ids)"),
                {"ids": [users.capture_a, users.capture_b]},
            )
        ).scalar_one()
        outbox = (
            await connection.execute(
                text("SELECT count(*) FROM app.outbox_events WHERE user_id = ANY(:ids)"),
                {"ids": [users.a, users.b]},
            )
        ).scalar_one()
        updated = await connection.execute(
            text("UPDATE app.captures SET status = 'processing' WHERE id = :id"),
            {"id": users.capture_b},
        )
        await connection.rollback()

    assert both == 2
    assert outbox == 4
    assert updated.rowcount == 1


async def _insert_usage(connection, user_id: UUID) -> None:
    await connection.execute(
        text(
            "INSERT INTO app.ai_usage_events (id, user_id, operation, model, outcome, trace_id) "
            "VALUES (:id, :user_id, 'embed_query', 'test', 'succeeded', repeat('a', 32))"
        ),
        {"id": uuid7(), "user_id": user_id},
    )


@pytest.mark.integration
async def test_a_user_reads_and_writes_only_their_own_ai_usage(
    runtime_engine: AsyncEngine, users: Users
) -> None:
    async with runtime_engine.connect() as connection:
        await _as_user(connection, users.b)
        await _insert_usage(connection, users.b)
        await _as_user(connection, users.a)
        await _insert_usage(connection, users.a)
        mine = await _count(connection, "ai_usage_events", users.a)
        theirs = await _count(connection, "ai_usage_events", users.b)
        with pytest.raises(DBAPIError, match="row-level security"):
            await _insert_usage(connection, users.b)
        await connection.rollback()

    assert (mine, theirs) == (1, 0)


@pytest.mark.integration
@pytest.mark.parametrize(
    "statement", ["UPDATE app.ai_usage_events SET model = 'x'", "DELETE FROM app.ai_usage_events"]
)
async def test_the_api_cannot_change_the_ai_usage(
    runtime_engine: AsyncEngine, users: Users, statement: str
) -> None:
    # 使った量の記録なので、足すことしかできない
    async with runtime_engine.connect() as connection:
        await _as_user(connection, users.a)
        with pytest.raises(DBAPIError, match="permission denied"):
            await connection.execute(text(statement))
        await connection.rollback()
