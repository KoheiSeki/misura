import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from misura.db.engine import get_engine


def _session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


@asynccontextmanager
async def session_scope(*, user_id: UUID | None = None) -> AsyncGenerator[AsyncSession]:
    """transaction を 1 つ開き、正常に終われば commit、例外なら rollback して再送出する。

    `user_id` を渡すと、最初の文で `request.jwt.claims` に `{"sub": <user_id>}` を設定する。
    policy の `auth.uid()` がこの値を読むので、RLS が効くロール(api)では、この利用者の行だけが
    見え、書ける。設定は `set_config` の第 3 引数が `true` なので、この transaction の間だけ有効で、
    プールの接続に残らない。そのため、scope の途中で `session.commit()` を呼んではいけない。
    commit すると設定が消えて、以降のクエリは 0 行になる(エラーにはならない)。

    `set_config` が失敗したときも rollback を通すため、`try` の中で実行する。

    Args:
        user_id: RLS の対象にする利用者の id。None なら何も設定しない。RLS を迂回するロールで
            接続する worker は、None で呼ぶ。

    Yields:
        開いた session。
    """
    factory = _session_factory()

    async with factory() as session:
        try:
            if user_id is not None:
                await session.execute(
                    text("select set_config('request.jwt.claims', :claims, true)"),
                    {"claims": json.dumps({"sub": str(user_id)})},
                )
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
