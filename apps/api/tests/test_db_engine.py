import pytest
from sqlalchemy.pool import NullPool

from misura.core.config import get_settings
from misura.db import engine as engine_module
from misura.db.engine import engine_options

# 1 プロセスが持つ接続の上限。api と worker の 2 プロセスで、プーラーの接続の数(既定 15)に収める
_MAX_CONNECTIONS_PER_PROCESS = 5


def test_engine_options_keep_a_small_app_side_pool() -> None:
    options = engine_options()

    # session モードのプーラーは、クライアントの接続 1 本につき、サーバーの接続を 1 本専有する。
    # アプリ側のプールの大きさが、そのまま、DB の接続の数になる
    assert options.get("poolclass") is not NullPool
    assert options["pool_size"] >= 1
    assert options["pool_size"] + options["max_overflow"] <= _MAX_CONNECTIONS_PER_PROCESS


def test_engine_options_check_a_pooled_connection_before_using_it() -> None:
    # プーラーや DB の再起動、idle の切断で、プールの接続が死んでいても、次の問い合わせが失敗しない
    assert engine_options()["pool_pre_ping"] is True


def test_engine_options_keep_the_values_out_of_the_errors() -> None:
    # 付けないと、DB のエラーの文に、記録の本文が入り、ログに残る
    assert engine_options()["hide_parameters"] is True


def test_engine_options_keep_the_prepared_statement_caches_enabled() -> None:
    connect_args = engine_options().get("connect_args", {})

    # session モードは prepared statement を使える。キャッシュを切ると、問い合わせごとに
    # 往復が 2 回増える(docs/architecture/41 の 8 節)
    assert connect_args.get("statement_cache_size", 100) != 0
    assert connect_args.get("prepared_statement_cache_size", 100) != 0
    assert "prepared_statement_name_func" not in connect_args


def test_get_engine_passes_the_options_to_create_async_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = "postgresql+asyncpg://user:secret@127.0.0.1:5432/postgres"
    calls: list[tuple[str, dict[str, object]]] = []

    def fake_create_async_engine(url: str, **kwargs: object) -> object:
        calls.append((url, kwargs))
        return object()

    monkeypatch.setattr(engine_module, "create_async_engine", fake_create_async_engine)
    monkeypatch.setattr(engine_module, "_engine", None)
    monkeypatch.setenv("MISURA_DATABASE_URL", database_url)
    get_settings.cache_clear()
    try:
        engine_module.get_engine()
    finally:
        get_settings.cache_clear()

    assert calls == [(database_url, engine_options())]


def test_get_engine_requires_a_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_module, "_engine", None)
    monkeypatch.setenv("MISURA_DATABASE_URL", "")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="MISURA_DATABASE_URL"):
            engine_module.get_engine()
    finally:
        get_settings.cache_clear()
