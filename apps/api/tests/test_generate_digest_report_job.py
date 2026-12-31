from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from importlib import import_module
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4, uuid7

import pytest
from arq import Retry

from misura.ai.review_summary import ReviewProviderError

job_module = import_module("misura.jobs.generate_digest_report_job")

# spec: 3 回目の失敗で failed にする
_FINAL_ATTEMPT = 3

_PREPARED = SimpleNamespace(user_id=uuid4())
_COMPLETION = object()
_SUMMARIZER = object()


class _Scope:
    """1 回の `session_scope()`。どの session か、commit されたか、rollback されたかを残す。"""

    def __init__(self, session: object) -> None:
        self.session = session
        self.committed = False
        self.rolled_back = False


class FakeDigestRepository:
    """`fail_report` が、どの session で呼ばれたかを記録する fake。"""

    failed: list[tuple[object, UUID, str]] = []  # noqa: RUF012
    fail_error: Exception | None = None

    def __init__(self, session: object) -> None:
        self._session = session

    async def fail_report(self, report_id: UUID, *, error_code: str) -> bool:
        self.failed.append((self._session, report_id, error_code))
        if self.fail_error is not None:
            raise self.fail_error
        return True


@pytest.fixture(autouse=True)
def _reset_failed() -> None:
    FakeDigestRepository.failed = []
    FakeDigestRepository.fail_error = None


class _Harness:
    """job が呼ぶ部品を、呼ばれた順と、そのときの session の開き具合を残す偽物に替える。"""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        *,
        prepared: object | None = _PREPARED,
        prepare_error: Exception | None = None,
        compose_error: Exception | None = None,
        complete_error: Exception | None = None,
        limit_reached: bool = False,
    ) -> None:
        self.events: list[str] = []
        self.scopes: list[_Scope] = []
        self.calls: dict[str, tuple[Any, ...]] = {}
        self.open_sessions = 0
        self.open_sessions_during_compose: int | None = None
        self.logged: list[dict[str, Any]] = []
        self.unrecorded: list[dict[str, Any]] = []
        self.usage_checks: list[UUID] = []
        self.summarizers: list[object | None] = []
        harness = self

        @asynccontextmanager
        async def session_scope() -> AsyncGenerator[object]:
            scope = _Scope(object())
            harness.scopes.append(scope)
            harness.open_sessions += 1
            try:
                yield scope.session
                scope.committed = True
            except Exception:
                scope.rolled_back = True
                raise
            finally:
                harness.open_sessions -= 1

        class FakeService:
            def __init__(self, **kwargs: object) -> None:
                del kwargs

            async def prepare_report(self, report_id: UUID) -> object | None:
                harness.events.append("prepare")
                harness.calls["prepare"] = (report_id,)
                if prepare_error is not None:
                    raise prepare_error
                return prepared

            async def complete_generated_report(self, report_id: UUID, completion: object) -> bool:
                harness.events.append("complete")
                harness.calls["complete"] = (report_id, completion)
                if complete_error is not None:
                    raise complete_error
                return True

        class FakeComposer:
            def __init__(self, *, summarizer: object | None) -> None:
                harness.summarizers.append(summarizer)

            async def compose(self, prepared_input: object) -> object:
                harness.events.append("compose")
                harness.calls["compose"] = (prepared_input,)
                harness.open_sessions_during_compose = harness.open_sessions
                if compose_error is not None:
                    raise compose_error
                return _COMPLETION

        class FakeUsageService:
            async def get_monthly_usage(self, user_id: UUID) -> object:
                harness.usage_checks.append(user_id)
                return SimpleNamespace(is_limit_reached=limit_reached)

        monkeypatch.setattr(job_module, "session_scope", session_scope)
        # 実装前は、この名前が無い。raising=False にして、この機能の試験だけが落ちるようにする
        monkeypatch.setattr(
            job_module, "build_usage_service", lambda _session: FakeUsageService(), raising=False
        )
        monkeypatch.setattr(job_module, "DigestRepository", FakeDigestRepository)
        monkeypatch.setattr(job_module, "CaptureRepository", lambda session: object())
        monkeypatch.setattr(job_module, "DigestService", FakeService)
        monkeypatch.setattr(job_module, "DigestComposer", FakeComposer)
        monkeypatch.setattr(job_module, "build_review_summarizer", lambda _recorder: _SUMMARIZER)
        monkeypatch.setattr(
            job_module, "log_job_failure", lambda **kwargs: self.logged.append(kwargs)
        )
        # 実装前は、この名前が無い。raising=False にして、この機能の試験だけが落ちるようにする
        monkeypatch.setattr(
            job_module,
            "log_final_failure_not_recorded",
            lambda **kwargs: self.unrecorded.append(kwargs),
            raising=False,
        )


@pytest.mark.asyncio
async def test_job_prepares_composes_and_completes_in_separate_transactions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch)
    report_id = uuid7()

    await job_module.generate_digest_report_job({"job_try": 2}, report_id)

    assert harness.events == ["prepare", "compose", "complete"]
    assert harness.calls["prepare"] == (report_id,)
    assert harness.calls["compose"] == (_PREPARED,)
    assert harness.calls["complete"] == (report_id, _COMPLETION)
    assert len(harness.scopes) == 2
    assert all(scope.committed for scope in harness.scopes)
    assert FakeDigestRepository.failed == []


@pytest.mark.asyncio
async def test_job_holds_no_session_while_the_summary_is_composed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch)

    await job_module.generate_digest_report_job({"job_try": 1}, uuid7())

    assert harness.open_sessions_during_compose == 0


@pytest.mark.asyncio
async def test_job_stops_after_preparing_when_there_is_nothing_to_do(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch, prepared=None)

    await job_module.generate_digest_report_job({"job_try": 1}, uuid7())

    assert harness.events == ["prepare"]
    assert len(harness.scopes) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("attempt", [1, 2])
async def test_job_schedules_a_retry_before_the_final_attempt(
    monkeypatch: pytest.MonkeyPatch, attempt: int
) -> None:
    harness = _Harness(monkeypatch, compose_error=RuntimeError("generation failed"))

    with pytest.raises(Retry) as retry:
        await job_module.generate_digest_report_job({"job_try": attempt}, uuid7())

    # digest は、processing の状態を持たない。行は pending のまま、次の試行が、そのまま進める
    assert harness.events == ["prepare", "compose"]
    assert retry.value.defer_score is not None
    assert retry.value.defer_score > 0
    assert isinstance(retry.value.__cause__, RuntimeError)
    assert harness.logged[0]["attempt"] == attempt
    # 最終試行より前は、failed にしない。次の試行で成功するかもしれない
    assert FakeDigestRepository.failed == []


@pytest.mark.asyncio
async def test_job_schedules_a_retry_when_the_completion_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch, complete_error=RuntimeError("write failed"))

    with pytest.raises(Retry):
        await job_module.generate_digest_report_job({"job_try": 1}, uuid7())

    assert harness.events == ["prepare", "compose", "complete"]
    assert harness.scopes[-1].rolled_back is True
    assert FakeDigestRepository.failed == []


@pytest.mark.asyncio
async def test_job_marks_failed_on_the_final_attempt_in_a_separate_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch, compose_error=RuntimeError("raw title: 牛乳を買う"))
    report_id = uuid7()

    with pytest.raises(RuntimeError):
        await job_module.generate_digest_report_job({"job_try": _FINAL_ATTEMPT}, report_id)

    # failed への更新は、別の session で行う。error_code は理由の種類だけ
    [(session, failed_id, error_code)] = FakeDigestRepository.failed
    assert session is harness.scopes[-1].session
    assert session is not harness.scopes[0].session
    assert harness.scopes[-1].committed is True
    assert failed_id == report_id
    # 例外のメッセージ(本文の断片を含み得る)は入れない
    assert error_code == "generation_failed"
    assert "牛乳" not in error_code
    assert harness.logged[0]["attempt"] == _FINAL_ATTEMPT


@pytest.mark.asyncio
async def test_job_marks_a_provider_failure_with_its_own_error_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # LLM の一時的な障害は、画面で「要約を作れなかった」と出し分けるため、別の識別子にする
    _Harness(monkeypatch, compose_error=ReviewProviderError())
    report_id = uuid7()

    with pytest.raises(ReviewProviderError):
        await job_module.generate_digest_report_job({"job_try": _FINAL_ATTEMPT}, report_id)

    [(_, failed_id, error_code)] = FakeDigestRepository.failed
    assert failed_id == report_id
    assert error_code == "review_provider_error"


@pytest.mark.asyncio
async def test_job_does_nothing_after_the_final_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    # 通常は arq が実行前に止める。防御的に、何も変えない
    harness = _Harness(monkeypatch)

    await job_module.generate_digest_report_job({"job_try": _FINAL_ATTEMPT + 1}, uuid7())

    assert harness.events == []
    assert harness.scopes == []
    assert FakeDigestRepository.failed == []


@pytest.mark.asyncio
async def test_job_raises_the_original_error_and_logs_when_marking_failed_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # failed にする書き込みが失敗しても、元の失敗の記録と、元の例外の送出を、失わない。
    # 行は pending のまま残り、`requeue_stalled_reports` が拾い直す
    harness = _Harness(monkeypatch, compose_error=RuntimeError("summary failed"))
    FakeDigestRepository.fail_error = RuntimeError("database is down")
    report_id = uuid7()

    with pytest.raises(RuntimeError, match="summary failed"):
        await job_module.generate_digest_report_job({"job_try": _FINAL_ATTEMPT}, report_id)

    assert harness.logged[0]["attempt"] == _FINAL_ATTEMPT
    [unrecorded] = harness.unrecorded
    assert str(unrecorded["error"]) == "database is down"
    assert unrecorded["job_name"] == "generate_digest_report_job"
    assert unrecorded["recovered_by"] == "requeue_stalled_reports"
    assert unrecorded["context"] == {"report_id": str(report_id)}


@pytest.mark.asyncio
async def test_job_does_not_log_an_unrecorded_failure_when_marking_failed_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch, compose_error=RuntimeError("summary failed"))

    with pytest.raises(RuntimeError, match="summary failed"):
        await job_module.generate_digest_report_job({"job_try": _FINAL_ATTEMPT}, uuid7())

    assert harness.unrecorded == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("limit_reached", "summarizer"), [(False, _SUMMARIZER), (True, None)])
async def test_job_composes_without_the_summarizer_at_the_limit(
    monkeypatch: pytest.MonkeyPatch, limit_reached: bool, summarizer: object | None
) -> None:
    harness = _Harness(monkeypatch, limit_reached=limit_reached)

    await job_module.generate_digest_report_job({"job_try": 1}, uuid7())

    assert harness.usage_checks == [_PREPARED.user_id]
    assert harness.summarizers == [summarizer]
    # 上限でも、振り返りそのものは作る
    assert harness.events == ["prepare", "compose", "complete"]
