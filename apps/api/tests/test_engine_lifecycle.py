import pytest
from fastapi import FastAPI

from misura.api import main as main_module
from misura.core.config import get_settings
from misura.db import engine as engine_module
from misura.jobs import main as jobs_main
from misura.jobs.main import WorkerSettings


@pytest.fixture
def fresh_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """engine と設定のキャッシュを空にして、テストの前後で、他のテストに影響を残さない。"""

    monkeypatch.setattr(engine_module, "_engine", None)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _skip_dictionary(monkeypatch: pytest.MonkeyPatch) -> None:
    """起動時の辞書の読み込み(別のテストが見る)を、何もしないものに替える。"""

    monkeypatch.setattr(main_module, "tokenize_sudachi", lambda text: [])


@pytest.mark.asyncio
async def test_api_startup_creates_the_engine_and_shutdown_disposes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def fake_dispose() -> None:
        calls.append("dispose_engine")

    _skip_dictionary(monkeypatch)
    monkeypatch.setattr(main_module, "get_engine", lambda: calls.append("get_engine"))
    monkeypatch.setattr(main_module, "dispose_engine", fake_dispose)

    async with main_module.lifespan(FastAPI()):
        # 起動の時点で作っている(最初のリクエストまで、遅らせない)
        assert calls == ["get_engine"]

    assert calls == ["get_engine", "dispose_engine"]


@pytest.mark.asyncio
async def test_api_startup_fails_when_the_database_url_is_not_configured(
    monkeypatch: pytest.MonkeyPatch, fresh_engine: None
) -> None:
    _skip_dictionary(monkeypatch)
    monkeypatch.setenv("MISURA_DATABASE_URL", "")

    with pytest.raises(RuntimeError, match="MISURA_DATABASE_URL"):
        async with main_module.lifespan(FastAPI()):
            pass


@pytest.mark.asyncio
async def test_api_startup_does_not_connect_to_the_database(
    monkeypatch: pytest.MonkeyPatch, fresh_engine: None
) -> None:
    # 起動で確かめるのは、設定だけ。DB に届かなくても、起動できる(一時的な障害で、再起動を
    # 繰り返さない。生死は、pool_pre_ping と health check が見る)
    _skip_dictionary(monkeypatch)
    monkeypatch.setenv("MISURA_DATABASE_URL", "postgresql+asyncpg://user:secret@127.0.0.1:1/db")

    async with main_module.lifespan(FastAPI()):
        assert engine_module._engine is not None

    assert engine_module._engine is None


def test_worker_registers_the_startup_and_shutdown_hooks() -> None:
    assert callable(WorkerSettings.on_startup)
    assert callable(WorkerSettings.on_shutdown)


@pytest.mark.asyncio
async def test_worker_startup_creates_the_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(jobs_main, "get_engine", lambda: calls.append("get_engine"))

    await WorkerSettings.on_startup({})

    assert calls == ["get_engine"]


@pytest.mark.asyncio
async def test_worker_startup_fails_when_the_database_url_is_not_configured(
    monkeypatch: pytest.MonkeyPatch, fresh_engine: None
) -> None:
    monkeypatch.setenv("MISURA_DATABASE_URL", "")

    with pytest.raises(RuntimeError, match="MISURA_DATABASE_URL"):
        await WorkerSettings.on_startup({})


@pytest.mark.asyncio
async def test_worker_shutdown_disposes_the_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_dispose() -> None:
        calls.append("dispose_engine")

    monkeypatch.setattr(jobs_main, "dispose_engine", fake_dispose)

    await WorkerSettings.on_shutdown({})

    assert calls == ["dispose_engine"]
