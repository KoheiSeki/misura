from typing import Any

import pytest

from misura.jobs import main as jobs_main


async def test_worker_startup_configures_logging_for_the_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # worker は、api と別のプロセス。api の import で設定されたログは、worker には届かない
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(jobs_main, "configure_logging", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr(jobs_main, "get_engine", lambda: None)

    await jobs_main.startup({})

    assert [call["service"] for call in calls] == ["worker"]
