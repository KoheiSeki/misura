from typing import Any
from uuid import UUID

from arq import Retry
from sqlalchemy.ext.asyncio import AsyncSession

from misura.ai.factory import build_review_summarizer
from misura.ai.review_summary import ReviewProviderError
from misura.db.session import session_scope
from misura.jobs.job_context import job_context
from misura.jobs.job_logging import log_final_failure_not_recorded, log_job_failure
from misura.jobs.names import GENERATE_DIGEST_REPORT_JOB_NAME
from misura.jobs.retry import retry_delay
from misura.modules.captures.repository import CaptureRepository
from misura.modules.digests.composer import DigestComposer
from misura.modules.digests.constants import (
    DIGEST_ERROR_GENERATION_FAILED,
    DIGEST_ERROR_REVIEW_PROVIDER,
    DIGEST_GENERATION_MAX_ATTEMPTS,
)
from misura.modules.digests.repository import DigestRepository
from misura.modules.digests.service import DigestService
from misura.modules.usage.factory import build_usage_service
from misura.modules.usage.recorder import DbAiCallRecorder


async def generate_digest_report_job(
    ctx: dict[str, Any],
    report_id: UUID,
    *,
    request_id: str | None = None,
    trace_id: str | None = None,
) -> None:
    """ダイジェストまたは週次レビューの中身を 1 回作り、失敗したら指数バックオフで再試行させる。

    outbox の relay が、行を作ったあとに投入する。引数は `report_id` だけで、`user_id` や
    期間は、行から読む。処理は 2 つの transaction に分け、間に LLM の要約を挟む。

    1. `prepare_report` で、行と材料を読む(tx1)。行は変えず、commit して接続を返す
    2. `DigestComposer.compose` で、中身を組み立てる。session を持たないので、weekly の
       LLM の要約を待つ間、DB 接続を握らない。LLM の使用量は、呼んだ直後に、別の短い
       transaction で残す
    3. `complete_generated_report` で、`pending` の行を `ready` にする(tx2)

    tx1 で、利用者が今月 AI を呼んだ回数も数える。上限に達していたら、要約器を渡さず、要約の文を
    定型文にする。振り返りそのものは、止めずに作る。

    capture と違い、tx1 は行を書かず、`processing` の状態も無い。失敗しても行は `pending`
    のままなので、戻す処理は要らず、再試行が tx1 から、そのままやり直す。arq は
    at-least-once で、同じ行に重複して届くことがあり、そのときは LLM を 2 回呼び得る。ただし、
    `complete_report` が `pending` の行だけを更新するので、先に別の job が `ready` か
    `failed` にした行は、書き換わらない。tx1 で `pending` でなかった行と、tx2 で先を越された
    結果は、何もせず終える。

    最終試行でも失敗したときは、行を `failed` にしてから例外を再送出する。`failed` への
    更新は、失敗した処理の session とは別の session で行う。元の session は例外で
    rollback されており、そのままでは書き込めないため。`error_code` には、失敗の種類を表す短い識別子
    (`DIGEST_ERROR_*`)だけを入れる。例外のクラス名やメッセージは入れない。
    内部の名前を契約にしないためと、メッセージが本文の断片を含み得るため。
    `failed` の行は、画面の「もう一度作る」で `pending` に戻り、新しい outbox から
    再実行される。

    Args:
        ctx: arq のジョブコンテキスト。`job_try` から現在の試行回数を読む。
        report_id: 中身を作る行の id。

    Raises:
        Retry: 最終試行より前に失敗した。待ち時間は指数バックオフで決める。
        Exception: 最終試行で失敗した。元の例外をそのまま送出する。
    """

    with job_context(GENERATE_DIGEST_REPORT_JOB_NAME, request_id=request_id, trace_id=trace_id):
        attempt = int(ctx["job_try"])

        # 通常はarqが実行前に止めるが、防御的に何もしない
        if attempt > DIGEST_GENERATION_MAX_ATTEMPTS:
            return

        try:
            async with session_scope() as session:
                service = _service(session)
                prepared = await service.prepare_report(report_id)
                if prepared is None:
                    return
                usage = await build_usage_service(session).get_monthly_usage(prepared.user_id)
            summarizer = (
                None
                if usage.is_limit_reached
                else build_review_summarizer(DbAiCallRecorder(prepared.user_id))
            )
            composer = DigestComposer(summarizer=summarizer)
            completion = await composer.compose(prepared)
            async with session_scope() as session:
                service = _service(session)
                await service.complete_generated_report(report_id, completion)
        except Exception as error:
            is_final_attempt = attempt >= DIGEST_GENERATION_MAX_ATTEMPTS
            delay = None if is_final_attempt else retry_delay(attempt)

            if is_final_attempt:
                try:
                    async with session_scope() as session:
                        repository = DigestRepository(session=session)
                        await repository.fail_report(report_id, error_code=_error_code(error))
                except Exception as fail_report_error:
                    log_final_failure_not_recorded(
                        job_name=GENERATE_DIGEST_REPORT_JOB_NAME,
                        error=fail_report_error,
                        recovered_by="requeue_stalled_reports",
                        context={"report_id": str(report_id)},
                    )
            log_job_failure(
                job_name=GENERATE_DIGEST_REPORT_JOB_NAME,
                error=error,
                attempt=attempt,
                max_attempts=DIGEST_GENERATION_MAX_ATTEMPTS,
                context={
                    "report_id": str(report_id),
                    "retry_delay_seconds": delay,
                },
            )
            if delay is not None:
                raise Retry(defer=delay) from error
            raise


def _service(session: AsyncSession) -> DigestService:
    """job の transaction ごとに、同じ構成の DigestService を作る。

    要約器は渡さない。LLM の呼び出しは、session を持たない `DigestComposer` が行う。

    Args:
        session: その transaction の session。

    Returns:
        session に結び付いた DigestService。
    """

    return DigestService(
        digests=DigestRepository(session=session),
        captures=CaptureRepository(session=session),
    )


def _error_code(error: Exception) -> str:
    """失敗の種類を、画面と集計で使う短い識別子にする。

    LLM の一時的な障害(`ReviewProviderError`)は `DIGEST_ERROR_REVIEW_PROVIDER`、
    それ以外はすべて `DIGEST_ERROR_GENERATION_FAILED` にする。画面は、この値で
    「要約を作れなかった」と「作れなかった」の文言を出し分ける。種類を足すときは、
    画面の文言の対応も足す。未知の値は、画面が `generation_failed` と同じ扱いにする。

    例外のクラス名やメッセージは入れない。内部の名前を契約にしないためと、
    メッセージが本文の断片を含み得るため。

    Args:
        error: 最終試行で送出された例外。

    Returns:
        `DIGEST_ERROR_*` のいずれか。
    """

    if isinstance(error, ReviewProviderError):
        return DIGEST_ERROR_REVIEW_PROVIDER

    return DIGEST_ERROR_GENERATION_FAILED
