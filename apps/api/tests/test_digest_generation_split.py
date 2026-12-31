import inspect
from datetime import UTC, date, datetime
from typing import cast
from uuid import UUID

import pytest
from digest_helpers import (
    FakeCaptureRepository,
    FakeDigestRepository,
    FakeSummarizer,
    make_report,
)

from misura.ai.review_summary import ReviewSummarizer
from misura.modules.captures.repository import CaptureRepository
from misura.modules.digests.composer import DigestCompletion, DigestComposer
from misura.modules.digests.constants import DIGEST_KIND_DAILY, DIGEST_KIND_WEEKLY
from misura.modules.digests.content import EMPTY_WEEK_SUMMARY, SUMMARY_FALLBACK_TEXT
from misura.modules.digests.repository import DigestRepository
from misura.modules.digests.service import DigestService

_MONDAY = datetime(2026, 11, 9, 0, 0, tzinfo=UTC)
_REPORT_ID = UUID(int=100)


def _weekly_report():
    return make_report(kind=DIGEST_KIND_WEEKLY, period_start=date(2026, 11, 2))


def _service(digests: FakeDigestRepository) -> DigestService:
    return DigestService(
        digests=cast(DigestRepository, digests),
        captures=cast(CaptureRepository, FakeCaptureRepository()),
        clock=lambda: _MONDAY,
    )


def test_the_composer_does_not_depend_on_the_database() -> None:
    # LLM の呼び出しの間に、DB を使えないことを、作りで保証する(リポジトリも session も受け取らない)
    parameters = set(inspect.signature(DigestComposer.__init__).parameters) - {"self"}

    assert parameters == {"summarizer"}


@pytest.mark.asyncio
async def test_preparing_a_weekly_report_reads_the_week_but_does_not_call_the_summarizer() -> None:
    digests = FakeDigestRepository(report=_weekly_report(), captured_count=2, done_count=1)
    summarizer = FakeSummarizer()
    service = _service(digests)

    prepared = await service.prepare_report(_REPORT_ID)

    assert prepared is not None
    assert digests.captured_calls != []
    assert summarizer.calls == []
    assert digests.completed == []


@pytest.mark.asyncio
async def test_composing_a_weekly_report_calls_the_summarizer_once() -> None:
    digests = FakeDigestRepository(report=_weekly_report(), captured_count=2, done_count=1)
    summarizer = FakeSummarizer("先週の要約", model_name="test-model")
    prepared = await _service(digests).prepare_report(_REPORT_ID)
    assert prepared is not None

    completion = await DigestComposer(summarizer=cast(ReviewSummarizer, summarizer)).compose(
        prepared
    )

    assert len(summarizer.calls) == 1
    assert isinstance(completion, DigestCompletion)
    assert completion.summary_model == "test-model"
    assert completion.content["summary"] == "先週の要約"


@pytest.mark.asyncio
async def test_composing_an_empty_week_does_not_call_the_summarizer() -> None:
    digests = FakeDigestRepository(report=_weekly_report(), captured_count=0)
    summarizer = FakeSummarizer()
    prepared = await _service(digests).prepare_report(_REPORT_ID)
    assert prepared is not None

    completion = await DigestComposer(summarizer=cast(ReviewSummarizer, summarizer)).compose(
        prepared
    )

    assert summarizer.calls == []
    assert completion.summary_model is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("captured_count", "summary"), [(2, SUMMARY_FALLBACK_TEXT), (0, EMPTY_WEEK_SUMMARY)]
)
async def test_composing_a_weekly_report_without_a_summarizer_uses_a_fixed_text(
    captured_count: int, summary: str
) -> None:
    # 今月の上限に達しているときは、要約器が無い。集計は、いつもどおり載せる
    digests = FakeDigestRepository(report=_weekly_report(), captured_count=captured_count)
    prepared = await _service(digests).prepare_report(_REPORT_ID)
    assert prepared is not None

    completion = await DigestComposer(summarizer=None).compose(prepared)

    assert completion.content["summary"] == summary
    assert completion.content["stats"]["capturedCount"] == captured_count  # type: ignore[index]
    assert completion.summary_model is None


@pytest.mark.asyncio
async def test_composing_a_daily_report_does_not_call_the_summarizer() -> None:
    digests = FakeDigestRepository(report=make_report(kind=DIGEST_KIND_DAILY))
    summarizer = FakeSummarizer()
    prepared = await _service(digests).prepare_report(_REPORT_ID)
    assert prepared is not None

    completion = await DigestComposer(summarizer=cast(ReviewSummarizer, summarizer)).compose(
        prepared
    )

    assert summarizer.calls == []
    assert completion.summary_model is None
    assert completion.content != {}


@pytest.mark.asyncio
async def test_preparing_returns_none_when_the_report_is_missing() -> None:
    digests = FakeDigestRepository(report=None)

    assert await _service(digests).prepare_report(_REPORT_ID) is None


@pytest.mark.asyncio
async def test_completing_saves_the_content_and_reports_success() -> None:
    digests = FakeDigestRepository(report=_weekly_report(), captured_count=1)
    service = _service(digests)
    prepared = await service.prepare_report(_REPORT_ID)
    assert prepared is not None
    completion = DigestCompletion(content={"summary": "x"}, summary_model="m")

    saved = await service.complete_generated_report(_REPORT_ID, completion)

    assert saved is True
    assert digests.completed == [(_REPORT_ID, {"summary": "x"}, "m")]


@pytest.mark.asyncio
async def test_completing_reports_failure_when_another_job_finished_the_report_first() -> None:
    # 先に別の job が ready か failed にした行は、書き換えない。例外にもしない
    class FinishedFirst(FakeDigestRepository):
        async def complete_report(
            self, report_id: UUID, *, content: dict[str, object], summary_model: str | None
        ) -> bool:
            return False

    digests = FinishedFirst(report=_weekly_report())
    completion = DigestCompletion(content={"summary": "x"}, summary_model="m")

    saved = await _service(digests).complete_generated_report(_REPORT_ID, completion)

    assert saved is False
