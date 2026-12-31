from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from misura.core.config import get_settings

_engine: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    """プロセスで共有する、非同期の DB engine を返す。

    初回の呼び出しで作り、以後は同じものを使い回す。接続の設定は `engine_options` に集めてある。

    Returns:
        プロセスで 1 つの `AsyncEngine`。

    Raises:
        RuntimeError: `MISURA_DATABASE_URL` が空のとき。
    """
    global _engine
    if _engine is None:
        database_url = get_settings().database_url
        if not database_url:
            raise RuntimeError("MISURA_DATABASE_URL is not configured.")
        _engine = create_async_engine(database_url, **engine_options())
    return _engine


def engine_options() -> dict[str, Any]:
    """`create_async_engine` に渡す、接続の設定を返す。

    Supabase のプーラーは、session モードで使う。session モードは、クライアントの接続 1 本に、
    サーバー側の接続を 1 本専有させる。そのため、DB への接続数は、アプリ側のプールの大きさで決まる。
    1 プロセスは最大 5 本(`pool_size` と `max_overflow` の合計)で、api と worker の 2 プロセスで
    最大 10 本になる。プロセスを増やすときは、プーラーの接続数に収まるかを確かめる。

    `pool_pre_ping` は、プールから接続を出すときに、生きていることを確かめる。プーラーや DB の
    再起動、idle の切断で、プールの接続が死んでいても、次の問い合わせが失敗しない。

    `hide_parameters` は、DB のエラーの文から、SQL に渡した値を除く。付けないと、記録の本文が、
    エラーのログに残る。

    prepared statement のキャッシュは、切らない。session モードでは使える。transaction モードに
    切り替える場合は、キャッシュの無効化と `NullPool` が要る
    (docs/architecture/41-guide-db-connection-for-pooler.md の 2-5)。

    Returns:
        `create_async_engine(url, **options)` に、そのまま渡せる辞書。
        呼び出しのたびに、新しい辞書を返す。
    """
    return {
        "echo": False,
        "hide_parameters": True,
        "pool_size": 2,
        "max_overflow": 3,
        "pool_pre_ping": True,
    }


async def dispose_engine() -> None:
    """共有の engine を閉じ、プールの接続をすべて解放する。

    まだ作っていなければ、何もしない。閉じたあとの `get_engine` は、新しい engine を作る。
    """
    global _engine
    if _engine is None:
        return
    await _engine.dispose()
    _engine = None
