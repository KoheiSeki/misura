import io
import json
from collections.abc import Iterator
from typing import Any

import pytest
import structlog
from log_helpers import LogReader

from misura.core.config import get_settings
from misura.core.logging import configure_logging


@pytest.fixture
def log_lines(monkeypatch: pytest.MonkeyPatch) -> Iterator[LogReader]:
    """ログの出力を、メモリに取って、1 行ずつ JSON として読めるようにする。

    pytest は、root logger に自分の handler を付ける。標準の設定の呼び出し(`basicConfig`)は、
    handler がある間は何もしないので、ログの設定は、出力先を受け取って、自分の handler を
    付け替える形でなければならない(ガイド 45 の 2-3)。
    """
    monkeypatch.setenv("MISURA_ENVIRONMENT", "test")
    monkeypatch.setenv("MISURA_RELEASE", "abc1234")
    get_settings.cache_clear()
    stream = io.StringIO()
    structlog.contextvars.clear_contextvars()
    configure_logging(service="api", stream=stream)

    def read() -> list[dict[str, Any]]:
        return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]

    yield read

    structlog.contextvars.clear_contextvars()
    configure_logging(service="api")
    get_settings.cache_clear()
