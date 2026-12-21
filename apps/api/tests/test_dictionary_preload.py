import pytest
from fastapi import FastAPI

from misura.api import main as main_module
from misura.core.config import Settings
from misura.modules.captures.constants import (
    CAPTURE_KEYWORD_BACKEND_SCAN,
    CAPTURE_KEYWORD_BACKEND_STORED_TERMS,
)


async def _run_startup(monkeypatch: pytest.MonkeyPatch, backend: str) -> list[str]:
    """指定した keyword 検索の実装で起動し、起動中に sudachi が呼ばれた語を返す。"""

    monkeypatch.setenv("MISURA_KEYWORD_SEARCH_BACKEND", backend)
    settings = Settings(_env_file=None)
    calls: list[str] = []

    async def no_dispose() -> None:
        return None

    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(main_module, "tokenize_sudachi", lambda text: calls.append(text) or [])
    monkeypatch.setattr(main_module, "dispose_engine", no_dispose)
    # 起動で engine を作るようになっても、この試験は、DB の設定を要らないようにする
    monkeypatch.setattr(main_module, "get_engine", lambda: None, raising=False)

    async with main_module.lifespan(FastAPI()):
        return list(calls)


@pytest.mark.asyncio
async def test_the_dictionary_is_loaded_at_startup_for_the_stored_terms_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = await _run_startup(monkeypatch, CAPTURE_KEYWORD_BACKEND_STORED_TERMS)

    assert len(calls) == 1


@pytest.mark.asyncio
async def test_the_dictionary_is_not_loaded_at_startup_for_the_scan_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = await _run_startup(monkeypatch, CAPTURE_KEYWORD_BACKEND_SCAN)

    assert calls == []
