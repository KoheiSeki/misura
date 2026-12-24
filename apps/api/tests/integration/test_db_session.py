from collections.abc import AsyncGenerator

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from misura.core.config import get_settings
from misura.db.engine import dispose_engine
from misura.db.session import session_scope


@pytest.fixture
async def session() -> AsyncGenerator[AsyncSession]:
    if not get_settings().database_url:
        pytest.skip("MISURA_DATABASE_URL is not configured")
    try:
        async with session_scope() as opened:
            yield opened
    finally:
        await dispose_engine()


@pytest.mark.integration
async def test_session_scope_selects_one(session: AsyncSession) -> None:
    try:
        assert await session.scalar(text("SELECT 1")) == 1
    except OperationalError:
        pytest.skip("PostgreSQL is not reachable at MISURA_DATABASE_URL")


@pytest.mark.integration
async def test_runtime_role_can_select_captures(session: AsyncSession) -> None:
    try:
        count = await session.scalar(text("SELECT count(*) FROM app.captures"))
    except OperationalError:
        pytest.skip("PostgreSQL is not reachable at MISURA_DATABASE_URL")
    assert count is not None
    assert count >= 0
