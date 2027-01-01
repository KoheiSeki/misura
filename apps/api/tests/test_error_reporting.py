"""Sentry に送る範囲と、送る中身を、本物の SDK で確かめる。network には送らない。"""

import contextlib
import importlib
from collections.abc import Callable, Iterator
from typing import Any
from uuid import UUID

import arq.worker
import pytest
import sentry_sdk
from arq import Retry
from arq.worker import func
from fastapi.testclient import TestClient
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from misura.api.dependencies import get_principal
from misura.api.main import create_app
from misura.auth.principal import Principal
from misura.core.config import get_settings
from misura.core.error_reporting import configure_error_reporting
from misura.core.errors import RateLimitExceededError
from misura.jobs import main as jobs_main
from misura.jobs.job_context import job_context
from misura.modules.usage.router import _get_usage_service

_PRIVATE_TEXT = "母の病院に電話する"
_TRACE_ID = "a" * 32


class _MemoryTransport(Transport):
    def __init__(self) -> None:
        super().__init__()
        self.events: list[dict[str, Any]] = []
        self.check_ins: list[dict[str, Any]] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.check_ins += [item.payload.json for item in envelope.items if item.type == "check_in"]
        event = envelope.get_event()
        if event is not None:
            self.events.append(dict(event))


@pytest.fixture
def transport() -> _MemoryTransport:
    return _MemoryTransport()


@pytest.fixture
def start(
    monkeypatch: pytest.MonkeyPatch, transport: _MemoryTransport
) -> Iterator[Callable[..., list[dict[str, Any]]]]:
    """DSN を設定して初期化し、送られた event のリストを返す関数を渡す。"""

    real_init = sentry_sdk.init
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: real_init(**kw, transport=transport))
    monkeypatch.setenv("MISURA_SENTRY_DSN", "https://key@sentry.invalid/1")
    monkeypatch.setenv("MISURA_ENVIRONMENT", "test")
    monkeypatch.setenv("MISURA_RELEASE", "abc1234")
    get_settings.cache_clear()

    def _start(**kwargs: Any) -> list[dict[str, Any]]:
        configure_error_reporting(**kwargs)
        return transport.events

    with sentry_sdk.isolation_scope():
        yield _start

    # 初期化は process 全体に効くので、ほかのテストに残さない
    real_init(dsn="")
    sentry_sdk.get_global_scope().clear()
    get_settings.cache_clear()


def _client(error: Exception) -> TestClient:
    class _FailingService:
        async def get_monthly_usage(self, user_id: UUID) -> None:
            raw_text = _PRIVATE_TEXT
            del user_id, raw_text
            raise error

    app = create_app()
    app.dependency_overrides[_get_usage_service] = _FailingService
    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id=UUID(int=1), permissions=frozenset()
    )
    return TestClient(app, raise_server_exceptions=False)


async def _run_job(job: Callable[..., Any], *, job_try: int = 1) -> None:
    """arq と同じく `create_worker` を通した job を実行する。"""

    settings = type("Settings", (), {"functions": [func(job, name="test_job")]})
    worker = arq.worker.create_worker(settings, handle_signals=False)
    ctx = {"job_id": "job-1", "job_try": job_try}
    await worker.functions["test_job"].coroutine(ctx, _PRIVATE_TEXT)


def test_nothing_is_set_up_without_a_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: calls.append(kw))
    monkeypatch.setenv("MISURA_SENTRY_DSN", "")
    get_settings.cache_clear()

    configure_error_reporting(service="api")

    assert calls == []
    get_settings.cache_clear()


def test_an_unexpected_error_of_the_api_is_sent_once(
    start: Callable[..., list[dict[str, Any]]],
) -> None:
    events = start(service="api")

    response = _client(RuntimeError(_PRIVATE_TEXT)).get(
        "/api/v1/usage",
        params={"q": _PRIVATE_TEXT},
        headers={"X-Request-ID": "request-1", "traceparent": f"00-{_TRACE_ID}-{'b' * 16}-01"},
    )

    assert response.status_code == 500
    (event,) = events
    assert event["exception"]["values"][-1]["type"] == "RuntimeError"
    assert event["environment"] == "test"
    assert event["release"] == "abc1234"
    # ログの同じ項目で引けるように、同じ名前で付ける
    assert event["tags"]["service"] == "api"
    assert event["tags"]["requestId"] == "request-1"
    assert event["tags"]["traceId"] == _TRACE_ID


def test_the_text_of_the_user_is_not_sent_by_the_api(
    start: Callable[..., list[dict[str, Any]]],
) -> None:
    events = start(service="api")

    _client(RuntimeError(_PRIVATE_TEXT)).get("/api/v1/usage", params={"q": _PRIVATE_TEXT})

    (event,) = events
    assert _PRIVATE_TEXT not in str(event)
    assert "request" not in event
    frames = event["exception"]["values"][-1]["stacktrace"]["frames"]
    assert all("vars" not in frame for frame in frames)


def test_an_expected_error_is_not_sent(start: Callable[..., list[dict[str, Any]]]) -> None:
    events = start(service="api")

    response = _client(RateLimitExceededError(30)).get("/api/v1/usage")

    assert response.status_code == 429
    assert events == []


async def test_the_last_failure_of_a_job_is_sent_with_its_ids(
    start: Callable[..., list[dict[str, Any]]],
) -> None:
    events = start(service="worker")

    async def _job(_ctx: dict[str, Any], text: str) -> None:
        with job_context("test_job", request_id="request-1", trace_id=_TRACE_ID):
            raise ValueError(text)

    with pytest.raises(ValueError):
        await _run_job(_job, job_try=5)

    (event,) = events
    assert event["exception"]["values"][-1]["type"] == "ValueError"
    # job_context を抜けたあとに送られるので、ID が残っていることを確かめる
    assert event["tags"]["service"] == "worker"
    assert event["tags"]["jobName"] == "test_job"
    assert event["tags"]["requestId"] == "request-1"
    assert event["tags"]["traceId"] == _TRACE_ID
    assert _PRIVATE_TEXT not in str(event)


async def test_a_failure_that_will_be_retried_is_not_sent(
    start: Callable[..., list[dict[str, Any]]],
) -> None:
    events = start(service="worker")

    async def _job(_ctx: dict[str, Any], text: str) -> None:
        with job_context("test_job", request_id=None, trace_id=None):
            raise Retry(defer=1) from ValueError(text)

    with pytest.raises(Retry):
        await _run_job(_job)

    assert events == []


async def test_a_job_can_be_left_out(start: Callable[..., list[dict[str, Any]]]) -> None:
    # 5 秒ごとの relay が失敗し続けると、無料の枠を 1 日で使い切る
    events = start(service="worker", excluded_jobs={"test_job"})

    async def _job(_ctx: dict[str, Any], _text: str) -> None:
        with job_context("test_job", request_id=None, trace_id=None):
            raise ConnectionError

    with pytest.raises(ConnectionError):
        await _run_job(_job)

    assert events == []


async def _run_cron_jobs(error: Exception | None = None) -> None:
    """本物の worker の設定で、定期実行を 1 回ずつ動かす。中身は、DB に触れない関数に替える。"""

    async def job(_ctx: dict[str, Any]) -> None:
        if error is not None:
            raise error

    # 初期化は、読み込むときに行われる。DSN を設定した後で、もう一度読み込む
    settings = importlib.reload(jobs_main).WorkerSettings
    for cron_job in settings.cron_jobs:
        cron_job.coroutine = job
    worker = arq.worker.create_worker(settings, handle_signals=False)
    for cron_job in worker.cron_jobs:
        with contextlib.suppress(RuntimeError):
            await cron_job.coroutine({"job_id": "job-1", "job_try": 1})


@pytest.mark.usefixtures("start")
async def test_only_the_recovery_reports_that_the_worker_is_alive(
    transport: _MemoryTransport,
) -> None:
    await _run_cron_jobs()

    # 無料の枠は、監視 1 つ。ほかの定期実行も送ると、枠を超える
    assert [(sent["monitor_slug"], sent["status"]) for sent in transport.check_ins] == [
        ("recover_stalled_work", "in_progress"),
        ("recover_stalled_work", "ok"),
    ]
    # Sentry は、この予定をもとに、来るはずの連絡が途切れたことに気づく
    assert transport.check_ins[0]["monitor_config"]["schedule"] == {
        "type": "crontab",
        "value": "0,5,10,15,20,25,30,35,40,45,50,55 * * * *",
    }
    assert transport.check_ins[0]["environment"] == "test"


@pytest.mark.usefixtures("start")
async def test_a_failed_recovery_is_reported_without_the_text(transport: _MemoryTransport) -> None:
    await _run_cron_jobs(RuntimeError(_PRIVATE_TEXT))

    assert [sent["status"] for sent in transport.check_ins] == ["in_progress", "error"]
    assert _PRIVATE_TEXT not in str(transport.check_ins)


@pytest.mark.usefixtures("start")
async def test_a_local_worker_does_not_report(
    transport: _MemoryTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 手元の worker は、毎日止める。送ると、止めるたびに、途切れたと知らされる
    monkeypatch.setenv("MISURA_ENVIRONMENT", "local")
    get_settings.cache_clear()

    await _run_cron_jobs()

    assert transport.check_ins == []
