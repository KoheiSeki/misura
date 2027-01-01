import io
import json
import os
from collections.abc import Iterator
from typing import Any

import pytest
import structlog
from limits.aio.storage import MemoryStorage
from log_helpers import LogReader

# 開発者の .env.local に DSN があっても、テストのエラーを本物の Sentry に送らない。
# api と worker の main は import のときに Sentry を初期化するので、misura より先に空にする
os.environ["MISURA_SENTRY_DSN"] = ""
# 同じ理由で、LangSmith にも送らない
os.environ["MISURA_LANGSMITH_API_KEY"] = ""

from misura.api.dependencies import get_rate_limiter
from misura.core.config import get_settings
from misura.core.logging import configure_logging
from misura.core.rate_limit import RateLimiter


@pytest.fixture
def log_lines(monkeypatch: pytest.MonkeyPatch) -> Iterator[LogReader]:
    """ログの出力を、メモリに取って、1 行ずつ JSON として読めるようにする。

    pytest は、root logger に自分の handler を付ける。`basicConfig` は、handler がある間は
    何もしないので、`configure_logging` は `force=True` で付け替える(ガイド 45 の 2-3)。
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


@pytest.fixture(autouse=True)
def _in_memory_rate_limiter(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """RateLimiter の保存先を、テストごとに空のメモリにする。

    差し替えないと、API を呼ぶ既存のテストが、本物の Redis にカウンターを書き、
    テストの間と、実行の間で、回数が積み上がって 429 になる。実 Redis を使う統合テストは、
    自分で保存先を作るので、差し替えない。
    """
    if request.node.get_closest_marker("integration") is not None:
        yield
        return
    monkeypatch.setattr(
        RateLimiter, "from_redis_url", classmethod(lambda cls, url: cls(MemoryStorage()))
    )
    get_rate_limiter.cache_clear()
    yield
    get_rate_limiter.cache_clear()
