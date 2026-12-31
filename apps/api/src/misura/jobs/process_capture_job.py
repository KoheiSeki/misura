from typing import Any
from uuid import UUID

from arq import Retry
from sqlalchemy.ext.asyncio import AsyncSession

from misura.ai.factory import (
    build_capture_classifier,
    build_clarification_generator,
    build_scenario_details_extractor,
    build_text_embedder,
)
from misura.ai.usage import AI_OPERATION_EMBED_DOCUMENT
from misura.db.session import session_scope
from misura.jobs.job_context import job_context
from misura.jobs.job_logging import (
    log_final_failure_not_recorded,
    log_job_failure,
    log_release_failure,
)
from misura.jobs.names import PROCESS_CAPTURE_JOB_NAME
from misura.jobs.retry import retry_delay
from misura.modules.captures.analysis import CaptureAnalyzer
from misura.modules.captures.constants import (
    CAPTURE_PROCESSING_MAX_ATTEMPTS,
)
from misura.modules.captures.repository import CaptureRepository
from misura.modules.captures.service import CaptureService
from misura.modules.profiles.repository import ProfileRepository
from misura.modules.usage.factory import build_usage_service
from misura.modules.usage.recorder import DbAiCallRecorder


def _service(session: AsyncSession) -> CaptureService:
    """job の transaction ごとに、同じ構成の CaptureService を作る。

    Args:
        session: その transaction の session。

    Returns:
        session に結び付いた CaptureService。
    """
    return CaptureService(
        session=session,
        repository=CaptureRepository(session=session),
        profiles=ProfileRepository(session=session),
    )


async def process_capture_job(
    ctx: dict[str, Any],
    capture_id: UUID,
    processing_generation: int,
    *,
    request_id: str | None = None,
    trace_id: str | None = None,
) -> None:
    """Capture の AI 処理を 1 回実行し、失敗したら指数バックオフで再試行させる。

    処理は、claim(processing にして commit)、AI の解析(DB の接続を持たない)、
    complete(結果を保存して commit)の順に進める。claim と complete は別の transaction
    で、AI を待つ間は、接続も行ロックも持たない。AI の使用量は、呼ぶたびに、別の短い transaction
    で残す。complete が失敗しても、使った分は消えない。claim できなかった job(世代違い、完了済み、
    別の job が処理中)と、complete で世代が合わなかった job は、何もせずに戻る。

    claim のあと、同じ transaction で、利用者が今月 AI を呼んだ回数を数える。上限に達していたら、
    AI を呼ばずに、Capture を on_hold にして戻る。翌月 1 日に、新しい世代の job が再開する。
    数えるのは始めの 1 回だけなので、処理の途中で、上限を数回超えることがある。

    失敗したときは、別の session で後始末をする。最終試行なら、Capture を failed にして、
    例外を再送出する。それ以外なら、Capture を同じ世代の pending に戻し(release)、
    `Retry` を送出する。戻さないと、再試行の claim が、processing の行に負けて何もしない。
    release は、claim の成否を問わず、常に呼ぶ。条件付きの更新なので、行が pending の
    ままなら何も変わらない。release が失敗しても、`Retry` を隠さず、記録だけ残す。行は
    processing のまま残り、`recover_stalled_work` が拾う。

    Args:
        ctx: arq のジョブコンテキスト。job_try から現在の試行回数を読む。
        capture_id: 処理する Capture。
        processing_generation: ジョブが想定する処理の世代。

    Raises:
        Retry: 最終試行より前に失敗した。待ち時間は `retry_delay` で決める。
        Exception: 最終試行で失敗した。元の例外をそのまま送出する。
    """

    with job_context(PROCESS_CAPTURE_JOB_NAME, request_id=request_id, trace_id=trace_id):
        attempt = int(ctx["job_try"])

        # 通常はarqが実行前に止めるが、防御的に何もしない
        if attempt > CAPTURE_PROCESSING_MAX_ATTEMPTS:
            return

        try:
            async with session_scope() as session:
                service = _service(session)
                claimed = await service.claim_capture(capture_id, processing_generation)
                if claimed is None:
                    return
                usage = await build_usage_service(session).get_monthly_usage(claimed.user_id)
                if usage.is_limit_reached:
                    await service.hold_capture(claimed, until=usage.resets_at)
                    return
                recorder = DbAiCallRecorder(
                    claimed.user_id,
                    capture_id=claimed.capture_id,
                    processing_generation=claimed.processing_generation,
                )

            analyzer = CaptureAnalyzer(
                classifier=build_capture_classifier(recorder),
                generator=build_clarification_generator(recorder),
                embedder=build_text_embedder(recorder, operation=AI_OPERATION_EMBED_DOCUMENT),
                extractor=build_scenario_details_extractor(recorder),
            )
            analysis = await analyzer.analyze(claimed)

            async with session_scope() as session:
                await _service(session).complete_capture(claimed, analysis)

        except Exception as error:
            is_final_attempt = attempt >= CAPTURE_PROCESSING_MAX_ATTEMPTS
            delay = None if is_final_attempt else retry_delay(attempt)
            context = {
                "capture_id": str(capture_id),
                "processing_generation": processing_generation,
            }

            if is_final_attempt:
                try:
                    async with session_scope() as session:
                        await _service(session).mark_processing_failed(
                            capture_id, processing_generation
                        )
                except Exception as mark_processing_error:
                    log_final_failure_not_recorded(
                        job_name=PROCESS_CAPTURE_JOB_NAME,
                        error=mark_processing_error,
                        recovered_by="recover_stalled_work",
                        context=context,
                    )
            log_job_failure(
                job_name=PROCESS_CAPTURE_JOB_NAME,
                error=error,
                attempt=attempt,
                max_attempts=CAPTURE_PROCESSING_MAX_ATTEMPTS,
                context={**context, "retry_delay_seconds": delay},
            )

            if delay is not None:
                try:
                    async with session_scope() as session:
                        await _service(session).release_for_retry(capture_id, processing_generation)
                except Exception as release_error:
                    log_release_failure(
                        job_name=PROCESS_CAPTURE_JOB_NAME, error=release_error, context=context
                    )
                raise Retry(defer=delay) from error

            raise
