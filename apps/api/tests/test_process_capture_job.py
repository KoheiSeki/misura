from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from importlib import import_module
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4, uuid7

import pytest
from arq import Retry

job_module = import_module("misura.jobs.process_capture_job")

_INPUT = SimpleNamespace(user_id=uuid4(), capture_id=uuid7(), processing_generation=3)
_ANALYSIS = object()
_RESETS_AT = datetime(2026, 12, 31, 15, 0, tzinfo=UTC)


def _build(*args: object, **kwargs: object) -> object:
    """AI の部品の代わり。渡された記録係は使わない。"""

    del args, kwargs
    return object()


class _Scope:
    """1 回の `session_scope()`。commit されたか、rollback されたかを残す。"""

    def __init__(self) -> None:
        self.committed = False
        self.rolled_back = False


class _Harness:
    """job が呼ぶ部品を、呼ばれた順と、そのときの session の開き具合を残す偽物に替える。"""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        *,
        claim_result: object | None = _INPUT,
        claim_error: Exception | None = None,
        analyze_error: Exception | None = None,
        complete_error: Exception | None = None,
        release_error: Exception | None = None,
        fail_error: Exception | None = None,
        limit_reached: bool = False,
    ) -> None:
        self.events: list[str] = []
        self.scopes: list[_Scope] = []
        self.scope_of: dict[str, int] = {}
        self.open_sessions = 0
        self.open_sessions_during_analyze: int | None = None
        self.calls: dict[str, tuple[Any, ...]] = {}
        self.logged: list[dict[str, Any]] = []
        self.unrecorded: list[dict[str, Any]] = []
        # 今月の回数を調べた利用者と、そのときの scope の番号
        self.usage_checks: list[tuple[UUID, int]] = []
        harness = self

        @asynccontextmanager
        async def session_scope() -> AsyncGenerator[object]:
            scope = _Scope()
            harness.scopes.append(scope)
            harness.open_sessions += 1
            try:
                yield object()
                scope.committed = True
            except Exception:
                scope.rolled_back = True
                raise
            finally:
                harness.open_sessions -= 1

        def record(event: str, *args: Any) -> None:
            harness.events.append(event)
            harness.calls[event] = args
            # 呼ばれたとき、最後に開いた scope の番号
            harness.scope_of[event] = len(harness.scopes) - 1

        class FakeService:
            def __init__(self, **kwargs: object) -> None:
                del kwargs

            async def claim_capture(self, capture_id: UUID, generation: int) -> object | None:
                record("claim", capture_id, generation)
                if claim_error is not None:
                    raise claim_error
                return claim_result

            async def hold_capture(self, claimed: object, *, until: datetime) -> None:
                record("hold", claimed, until)

            async def complete_capture(self, claimed: object, analysis: object) -> bool:
                record("complete", claimed, analysis)
                if complete_error is not None:
                    raise complete_error
                return True

            async def release_for_retry(self, capture_id: UUID, generation: int) -> None:
                record("release", capture_id, generation)
                if release_error is not None:
                    raise release_error

            async def mark_processing_failed(self, capture_id: UUID, generation: int) -> None:
                record("fail", capture_id, generation)
                if fail_error is not None:
                    raise fail_error

        class FakeAnalyzer:
            def __init__(self, **kwargs: object) -> None:
                del kwargs

            async def analyze(self, claimed: object) -> object:
                record("analyze", claimed)
                harness.open_sessions_during_analyze = harness.open_sessions
                if analyze_error is not None:
                    raise analyze_error
                return _ANALYSIS

        class FakeUsageService:
            async def get_monthly_usage(self, user_id: UUID) -> object:
                harness.usage_checks.append((user_id, len(harness.scopes) - 1))
                return SimpleNamespace(is_limit_reached=limit_reached, resets_at=_RESETS_AT)

        monkeypatch.setattr(job_module, "session_scope", session_scope)
        # 実装前は、この名前が無い。raising=False にして、この機能の試験だけが落ちるようにする
        monkeypatch.setattr(
            job_module, "build_usage_service", lambda _session: FakeUsageService(), raising=False
        )
        monkeypatch.setattr(job_module, "CaptureRepository", lambda *, session: object())
        monkeypatch.setattr(job_module, "ProfileRepository", lambda *, session: object())
        monkeypatch.setattr(job_module, "CaptureService", FakeService)
        monkeypatch.setattr(job_module, "CaptureAnalyzer", FakeAnalyzer)
        monkeypatch.setattr(job_module, "build_capture_classifier", _build)
        monkeypatch.setattr(job_module, "build_clarification_generator", _build)
        monkeypatch.setattr(job_module, "build_scenario_details_extractor", _build)
        monkeypatch.setattr(job_module, "build_text_embedder", _build)
        monkeypatch.setattr(
            job_module, "log_job_failure", lambda **kwargs: self.logged.append(kwargs)
        )
        monkeypatch.setattr(job_module, "retry_delay", lambda attempt: attempt * 5.0)
        # 実装前は、この名前が無い。raising=False にして、この機能の試験だけが落ちるようにする
        monkeypatch.setattr(
            job_module,
            "log_final_failure_not_recorded",
            lambda **kwargs: self.unrecorded.append(kwargs),
            raising=False,
        )


@pytest.mark.asyncio
async def test_job_claims_analyzes_and_completes_in_separate_transactions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch)
    capture_id = uuid7()

    await job_module.process_capture_job({"job_try": 2}, capture_id, processing_generation=3)

    assert harness.events == ["claim", "analyze", "complete"]
    assert harness.calls["claim"] == (capture_id, 3)
    assert harness.calls["analyze"] == (_INPUT,)
    assert harness.calls["complete"] == (_INPUT, _ANALYSIS)
    # claim と complete は、別の transaction で、それぞれ commit する
    assert len(harness.scopes) == 2
    assert harness.scope_of["claim"] != harness.scope_of["complete"]
    assert all(scope.committed for scope in harness.scopes)


@pytest.mark.asyncio
async def test_job_holds_no_session_while_the_analysis_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch)

    await job_module.process_capture_job({"job_try": 1}, uuid7(), processing_generation=1)

    assert harness.open_sessions_during_analyze == 0
    # claim の transaction は、AI を呼ぶ前に commit されている
    assert harness.scopes[harness.scope_of["claim"]].committed is True


@pytest.mark.asyncio
async def test_job_stops_after_the_claim_when_the_job_does_not_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch, claim_result=None)

    await job_module.process_capture_job({"job_try": 1}, uuid7(), processing_generation=1)

    assert harness.events == ["claim"]
    assert len(harness.scopes) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("attempt", [1, 2])
async def test_job_releases_the_capture_then_schedules_a_retry_on_a_non_final_failure(
    monkeypatch: pytest.MonkeyPatch, attempt: int
) -> None:
    harness = _Harness(monkeypatch, analyze_error=RuntimeError("provider failed"))
    capture_id = uuid7()

    with pytest.raises(Retry) as retry:
        await job_module.process_capture_job(
            {"job_try": attempt}, capture_id, processing_generation=2
        )

    # release を先に書く。書かないと、再試行の claim が、processing の行に負けて、何もしない
    assert harness.events == ["claim", "analyze", "release"]
    assert harness.calls["release"] == (capture_id, 2)
    release_scope = harness.scopes[harness.scope_of["release"]]
    assert release_scope.committed is True
    assert harness.scope_of["release"] != harness.scope_of["claim"]
    assert retry.value.defer_score == attempt * 5_000
    assert isinstance(retry.value.__cause__, RuntimeError)
    assert harness.logged[0]["attempt"] == attempt


@pytest.mark.asyncio
async def test_job_releases_the_capture_when_the_completion_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch, complete_error=RuntimeError("write failed"))

    with pytest.raises(Retry):
        await job_module.process_capture_job({"job_try": 1}, uuid7(), processing_generation=1)

    assert harness.events == ["claim", "analyze", "complete", "release"]


@pytest.mark.asyncio
async def test_job_still_schedules_a_retry_when_the_release_itself_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # release の書き込みが失敗しても、行は processing のまま残り、回復が拾う。
    # release の失敗で、元の失敗と、再試行の予約を、隠さない
    harness = _Harness(
        monkeypatch,
        analyze_error=RuntimeError("provider failed"),
        release_error=RuntimeError("database is down"),
    )

    with pytest.raises(Retry) as retry:
        await job_module.process_capture_job({"job_try": 1}, uuid7(), processing_generation=1)

    assert harness.events == ["claim", "analyze", "release"]
    assert isinstance(retry.value.__cause__, RuntimeError)
    assert str(retry.value.__cause__) == "provider failed"


@pytest.mark.asyncio
async def test_job_marks_the_capture_failed_in_a_separate_transaction_on_the_final_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch, analyze_error=RuntimeError("processing failed"))
    capture_id = uuid7()

    with pytest.raises(RuntimeError, match="processing failed"):
        await job_module.process_capture_job({"job_try": 3}, capture_id, processing_generation=2)

    assert harness.events == ["claim", "analyze", "fail"]
    assert harness.calls["fail"] == (capture_id, 2)
    assert harness.scopes[harness.scope_of["fail"]].committed is True
    assert harness.scope_of["fail"] != harness.scope_of["claim"]
    assert harness.logged[0]["attempt"] == 3


@pytest.mark.asyncio
async def test_job_releases_unconditionally_when_the_claim_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # claim が失敗した transaction は rollback され、行は pending のまま。release は CAS なので、
    # 何も更新しない。claim が commit 済みで、応答だけ失われた場合は、行を pending に戻せる。
    # claim の成否を job で判定せず、常に release する
    harness = _Harness(monkeypatch, claim_error=RuntimeError("database is down"))

    with pytest.raises(Retry):
        await job_module.process_capture_job({"job_try": 1}, uuid7(), processing_generation=1)

    assert harness.events == ["claim", "release"]
    assert harness.scopes[0].rolled_back is True


@pytest.mark.asyncio
async def test_job_marks_the_capture_failed_when_the_claim_fails_on_the_final_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # pending のまま、failed にしないと、回復の対象にならず、利用者も再試行できないまま残る
    harness = _Harness(monkeypatch, claim_error=RuntimeError("database is down"))

    with pytest.raises(RuntimeError, match="database is down"):
        await job_module.process_capture_job({"job_try": 3}, uuid7(), processing_generation=1)

    assert harness.events == ["claim", "fail"]


@pytest.mark.asyncio
async def test_job_ignores_an_attempt_above_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _Harness(monkeypatch)

    await job_module.process_capture_job({"job_try": 4}, uuid7(), processing_generation=1)

    assert harness.events == []
    assert harness.scopes == []


@pytest.mark.asyncio
async def test_job_raises_the_original_error_and_logs_when_marking_failed_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # failed にする書き込みが失敗しても、元の失敗の記録と、元の例外の送出を、失わない。
    # 行は processing(または pending)のまま残り、回復が拾い直す
    harness = _Harness(
        monkeypatch,
        analyze_error=RuntimeError("processing failed"),
        fail_error=RuntimeError("database is down"),
    )
    capture_id = uuid7()

    with pytest.raises(RuntimeError, match="processing failed"):
        await job_module.process_capture_job({"job_try": 3}, capture_id, processing_generation=2)

    assert harness.events == ["claim", "analyze", "fail"]
    # 元の失敗は、これまでどおり記録する
    assert harness.logged[0]["attempt"] == 3
    # failed を書けなかったことも、別に記録する
    [unrecorded] = harness.unrecorded
    assert str(unrecorded["error"]) == "database is down"
    assert unrecorded["job_name"] == "process_capture_job"
    assert unrecorded["recovered_by"] == "recover_stalled_work"
    assert unrecorded["context"] == {"capture_id": str(capture_id), "processing_generation": 2}


@pytest.mark.asyncio
async def test_job_does_not_log_an_unrecorded_failure_when_marking_failed_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch, analyze_error=RuntimeError("processing failed"))

    with pytest.raises(RuntimeError, match="processing failed"):
        await job_module.process_capture_job({"job_try": 3}, uuid7(), processing_generation=1)

    assert harness.unrecorded == []


@pytest.mark.asyncio
async def test_job_holds_the_capture_without_calling_the_ai_at_the_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch, limit_reached=True)

    await job_module.process_capture_job({"job_try": 1}, uuid7(), processing_generation=3)

    assert harness.events == ["claim", "hold"]
    assert harness.calls["hold"] == (_INPUT, _RESETS_AT)
    # claim と同じ transaction。分けると、間に落ちたとき、processing のまま残る
    assert len(harness.scopes) == 1
    assert harness.scopes[0].committed is True


@pytest.mark.asyncio
async def test_job_checks_the_usage_of_the_owner_once(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _Harness(monkeypatch)

    await job_module.process_capture_job({"job_try": 1}, uuid7(), processing_generation=3)

    assert harness.usage_checks == [(_INPUT.user_id, harness.scope_of["claim"])]


@pytest.mark.asyncio
async def test_job_does_not_check_the_usage_when_the_job_does_not_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _Harness(monkeypatch, claim_result=None, limit_reached=True)

    await job_module.process_capture_job({"job_try": 1}, uuid7(), processing_generation=1)

    assert harness.events == ["claim"]
    assert harness.usage_checks == []
