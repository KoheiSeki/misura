import asyncio
import time
from datetime import timedelta
from importlib import import_module
from typing import Any

import pytest
from fastapi.testclient import TestClient

from misura.api.main import create_app
from misura.jobs.recover_stalled_work import STALLED_AFTER


class _FakeConnection:
    """`select 1` を受け取る偽の接続。流れた文を残す。"""

    def __init__(self, statements: list[str], error: Exception | None, hang: bool) -> None:
        self._statements = statements
        self._error = error
        self._hang = hang

    async def __aenter__(self) -> _FakeConnection:
        if self._hang:
            await asyncio.sleep(10)
        if self._error is not None:
            raise self._error
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def execute(self, statement: object) -> None:
        self._statements.append(str(statement))


class _FakeEngine:
    def __init__(self, *, error: Exception | None = None, hang: bool = False) -> None:
        self.statements: list[str] = []
        self._error = error
        self._hang = hang

    def connect(self) -> _FakeConnection:
        return _FakeConnection(self.statements, self._error, self._hang)


@pytest.fixture
def health_module() -> Any:
    """実装の置き場所と名前は、ガイド 44 で決めてある。実装が無いうちは、各テストが落ちる(RED)。

    module の先頭で import すると、収集の段階で、テスト全体が止まる。
    """
    return import_module("misura.api.health")


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _database_check_returns(
    health_module: Any, monkeypatch: pytest.MonkeyPatch, error: Exception | None
) -> None:
    async def fake_check() -> None:
        if error is not None:
            raise error

    monkeypatch.setattr(health_module, "check_database", fake_check)


def test_live_answers_without_looking_at_any_dependency(
    health_module: Any, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # live は、プロセスが応答できるかだけを見る。DB が落ちていても 200 でなければならない
    # (落ちると、DB の障害で、プロセスごと再起動されてしまう)
    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("live が、依存を確認した")

    monkeypatch.setattr(health_module, "check_database", forbidden)
    monkeypatch.setattr(health_module, "get_engine", forbidden)

    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["x-request-id"]


def test_ready_is_200_when_the_database_answers(
    health_module: Any, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _database_check_returns(health_module, monkeypatch, None)

    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok"}}
    assert response.headers["x-request-id"]


@pytest.mark.parametrize(
    "error",
    [RuntimeError("boom"), OSError("connection refused"), TimeoutError()],
)
def test_ready_is_503_when_the_database_does_not_answer(
    health_module: Any, client: TestClient, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    _database_check_returns(health_module, monkeypatch, error)

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "checks": {"database": "unavailable"}}
    # problem+json ではなく、監視の道具が読みやすい、普通の JSON
    assert response.headers["content-type"].startswith("application/json")


def test_ready_does_not_leak_the_reason_of_the_failure(
    health_module: Any, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 認証が無い経路なので、ホスト名やユーザー名を含む、例外の文面を返さない
    _database_check_returns(
        health_module,
        monkeypatch,
        OSError("could not connect to db.internal.example:5432 as misura_runtime_user"),
    )

    response = client.get("/health/ready")

    assert "internal.example" not in response.text
    assert "misura_runtime_user" not in response.text


@pytest.mark.parametrize("path", ["/health/live", "/health/ready"])
def test_health_checks_need_no_authentication(
    health_module: Any, client: TestClient, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    _database_check_returns(health_module, monkeypatch, None)

    assert client.get(path).status_code == 200


def test_health_checks_are_not_part_of_the_api_contract() -> None:
    # 監視の道具が呼ぶ経路で、画面の API ではない。OpenAPI に出すと、生成する client が変わる
    paths = create_app().openapi()["paths"]

    assert "/health/live" not in paths
    assert "/health/ready" not in paths
    assert "/health/pipeline" not in paths
    assert "/api/v1/health" in paths


async def test_check_database_runs_select_one(
    health_module: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _FakeEngine()
    monkeypatch.setattr(health_module, "get_engine", lambda: engine)

    await health_module.check_database()

    assert [statement.lower() for statement in engine.statements] == ["select 1"]


async def test_check_database_propagates_a_connection_failure(
    health_module: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        health_module, "get_engine", lambda: _FakeEngine(error=OSError("connection refused"))
    )

    with pytest.raises(OSError):
        await health_module.check_database()


async def test_check_database_gives_up_after_the_timeout(
    health_module: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 接続が返らないとき(プーラーや DB が固まったとき)に、health check が一緒に固まらない
    monkeypatch.setattr(health_module, "get_engine", lambda: _FakeEngine(hang=True))
    monkeypatch.setattr(health_module, "DATABASE_CHECK_TIMEOUT_SECONDS", 0.05)

    started = time.monotonic()
    with pytest.raises(TimeoutError):
        await health_module.check_database()

    assert time.monotonic() - started < 2


def test_the_database_check_timeout_is_short(health_module: Any) -> None:
    # 監視の道具の待ち時間より、短くなければならない(長いと、監視が先に諦める)
    assert 0 < health_module.DATABASE_CHECK_TIMEOUT_SECONDS <= 5


def _backlog_is(
    health_module: Any,
    monkeypatch: pytest.MonkeyPatch,
    *,
    oldest_pending_seconds: float = 0,
    stalled_captures: int = 0,
) -> None:
    async def fake_read() -> Any:
        return health_module.PipelineBacklog(
            oldest_pending_seconds=oldest_pending_seconds, stalled_captures=stalled_captures
        )

    monkeypatch.setattr(health_module, "read_pipeline_backlog", fake_read)


@pytest.mark.parametrize("oldest_pending_seconds", [0, 12.4, 300])
def test_pipeline_is_200_while_work_is_moving(
    health_module: Any,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    oldest_pending_seconds: float,
) -> None:
    _backlog_is(health_module, monkeypatch, oldest_pending_seconds=oldest_pending_seconds)

    response = client.get("/health/pipeline")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "oldestPendingSeconds": round(oldest_pending_seconds),
        "stalledCaptures": 0,
    }


@pytest.mark.parametrize(
    ("oldest_pending_seconds", "stalled_captures"),
    # 配送が 5 分を超えて遅れたか、整理が終わらない Capture が 1 件でもあれば、異常
    [(301, 0), (0, 1), (4000, 3)],
)
def test_pipeline_is_503_when_work_is_stuck(
    health_module: Any,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    oldest_pending_seconds: float,
    stalled_captures: int,
) -> None:
    _backlog_is(
        health_module,
        monkeypatch,
        oldest_pending_seconds=oldest_pending_seconds,
        stalled_captures=stalled_captures,
    )

    response = client.get("/health/pipeline")

    assert response.status_code == 503
    assert response.json() == {
        "status": "stalled",
        "oldestPendingSeconds": oldest_pending_seconds,
        "stalledCaptures": stalled_captures,
    }


def test_pipeline_is_503_without_the_reason_when_the_database_does_not_answer(
    health_module: Any, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail() -> None:
        raise OSError("could not connect to db.internal.example:5432 as misura_runtime_user")

    monkeypatch.setattr(health_module, "read_pipeline_backlog", fail, raising=False)

    response = client.get("/health/pipeline")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "checks": {"database": "unavailable"}}


async def test_reading_the_backlog_gives_up_after_the_timeout(
    health_module: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(health_module, "get_engine", lambda: _FakeEngine(hang=True))
    monkeypatch.setattr(health_module, "DATABASE_CHECK_TIMEOUT_SECONDS", 0.05)

    with pytest.raises(TimeoutError):
        await health_module.read_pipeline_backlog()


def test_a_capture_is_stuck_only_after_the_recovery_had_its_chance(health_module: Any) -> None:
    # 回復は、止まって 10 分たった行を、5 分ごとに拾う。それより前に異常にすると、自動で直る
    # 途中のものまで、知らせてしまう
    assert health_module.CAPTURE_STALLED_AFTER > STALLED_AFTER + timedelta(minutes=5)
