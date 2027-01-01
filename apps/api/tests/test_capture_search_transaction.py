"""検索が、AI を待つ間と使用量を書く間、検索の session を開かないことを確かめる。"""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from importlib import import_module
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from misura.ai.embedding import Embedding, EmbeddingProviderError
from misura.ai.fake_embedder import FakeTextEmbedder
from misura.ai.usage import AiCall, AiCallRecorder, AiOperation, track_ai_call
from misura.api.dependencies import get_principal, get_user_session
from misura.api.main import create_app
from misura.auth.principal import Principal
from misura.modules.captures.types import Capture, SearchCapturesQuery

router_module = import_module("misura.modules.captures.router")
searcher_module = import_module("misura.modules.captures.searcher")

_USER_ID = uuid4()


class _Harness:
    """session の開閉、AI の呼び出し、検索を、起きた順に残す。"""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, error: Exception | None = None) -> None:
        self.events: list[str] = []
        self.calls: list[tuple[SearchCapturesQuery, Embedding | None]] = []
        harness = self

        @asynccontextmanager
        async def session_scope(*, user_id: UUID | None = None) -> AsyncGenerator[object]:
            # RLS が、この利用者の行だけを見せる
            assert user_id == _USER_ID
            harness.events.append("open")
            yield object()
            harness.events.append("close")

        class Recorder:
            def __init__(self, user_id: UUID) -> None:
                assert user_id == _USER_ID

            async def record(self, call: AiCall) -> None:
                harness.events.append(f"save {call.operation}")

        class Embedder:
            def __init__(self, recorder: AiCallRecorder, *, operation: AiOperation) -> None:
                self._recorder = recorder
                self._operation: AiOperation = operation

            async def embed_text(self, text: str) -> Embedding:
                async with track_ai_call(
                    self._recorder, operation=self._operation, model="test", input_text=text
                ):
                    harness.events.append("embed")
                    if error is not None:
                        raise error
                return await FakeTextEmbedder().embed_text(text)

        class Service:
            async def search_captures(
                self, query: SearchCapturesQuery, query_embedding: Embedding | None = None
            ) -> list[Capture]:
                harness.events.append("search")
                harness.calls.append((query, query_embedding))
                return []

        async def request_session() -> AsyncGenerator[object]:
            # リクエストの初めに開く session。検索が使うと、AI を待つ間も接続を持つ
            harness.events.append("open request session")
            yield object()

        monkeypatch.setattr(searcher_module, "session_scope", session_scope)
        monkeypatch.setattr(router_module, "DbAiCallRecorder", Recorder)
        monkeypatch.setattr(router_module, "build_text_embedder", Embedder)
        monkeypatch.setattr(router_module, "_build_capture_service", lambda _session: Service())
        app = create_app()
        app.dependency_overrides[get_user_session] = request_session
        app.dependency_overrides[get_principal] = lambda: Principal(
            user_id=_USER_ID, permissions=frozenset()
        )
        self.client = TestClient(app, raise_server_exceptions=False)

    def search(self, mode: str) -> int:
        response = self.client.get("/api/v1/captures/search", params={"q": "牛乳", "mode": mode})
        return response.status_code


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_the_ai_is_called_before_the_session_is_opened(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    harness = _Harness(monkeypatch)

    assert harness.search(mode) == 200

    assert harness.events == ["embed", "save embed_query", "open", "search", "close"]
    ((query, query_embedding),) = harness.calls
    assert (query.user_id, query.q, query.mode) == (_USER_ID, "牛乳", mode)
    assert query_embedding == asyncio.run(FakeTextEmbedder().embed_text("牛乳"))


def test_a_keyword_search_does_not_call_the_ai(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _Harness(monkeypatch)

    assert harness.search("keyword") == 200

    assert harness.events == ["open", "search", "close"]
    assert harness.calls[0][1] is None


def test_no_session_is_opened_when_the_ai_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _Harness(monkeypatch, error=EmbeddingProviderError())

    assert harness.search("hybrid") == 500

    # 失敗した呼び出しも、使用量に残す
    assert harness.events == ["embed", "save embed_query"]
