"""AI の呼び出しを、LangSmith に 1 回ずつ送る。

調べるための道具で、使用量の記録と上限には使わない。止まっても、アプリの機能は変わらない。
SDK の wrapper や `@traceable` は、入力と応答を丸ごと送るので使わない。送る項目を、ここで選ぶ。
"""

import asyncio
from datetime import datetime
from typing import TYPE_CHECKING

import structlog
from langsmith import Client, RunTree
from langsmith.schemas import ExtractedUsageMetadata

from misura.core.config import get_settings
from misura.core.correlation import current_correlation

if TYPE_CHECKING:
    from misura.ai.usage import AiCall

_CLOSE_TIMEOUT_SECONDS = 5.0

logger = structlog.get_logger(__name__)

_client: Client | None = None


def configure_ai_tracing() -> None:
    """LangSmith に送る client を作る。API キーが空なら、作らない。

    api と worker の起動のときに呼ぶ。評価は呼ばないので、送られない。1 回の評価で何百回も AI を
    呼び、無料の枠を使い切るため。

    OS や環境変数の一部など、SDK が自動で足す情報は送らない。
    """

    global _client
    setting = get_settings()
    api_key = setting.langsmith_api_key.get_secret_value()
    if not api_key:
        return
    _client = Client(
        api_key=api_key, api_url=setting.langsmith_endpoint, omit_traced_runtime_info=True
    )


async def close_ai_tracing() -> None:
    """残りを送ってから、client を閉じる。作っていなければ、何もしない。

    送信は SDK の背後の thread が行うので、待たずに終わると、残りが失われる。LangSmith が
    応答しなくても終了できるように、待つのは `_CLOSE_TIMEOUT_SECONDS` まで。`close` は処理を
    止めて待つので、event loop を塞がないように、別の thread で呼ぶ。
    """

    global _client
    client, _client = _client, None
    if client is not None:
        await asyncio.to_thread(client.close, _CLOSE_TIMEOUT_SECONDS)


def trace_ai_call(
    call: AiCall,
    *,
    started_at: datetime,
    ended_at: datetime,
    error_type: str | None,
    input_text: str,
    output_text: str | None,
) -> None:
    """終わった AI の呼び出し 1 回を送る。client を作っていなければ、何もしない。

    背後の thread に積むだけで、送信は待たない。積むのに失敗しても、例外を出さず、ログに残す。
    LangSmith の不調で、利用者の処理を失敗させないため。

    入力と応答は、設定で有効にしたときだけ送る。例外は、種類だけを受け取る。例外の文には、
    送った本文が入り得て、SDK の隠す設定も効かないため。ログや Sentry と同じ ID を付ける。

    Args:
        call: 終わった呼び出し。
        started_at: 呼び始めた時刻。
        ended_at: 終わった時刻。
        error_type: 失敗したときの、例外のクラス名。成功なら None。
        input_text: AI に渡した文。固定の指示文は含めない。
        output_text: AI の応答。失敗したときと、embedding のように文を返さない処理は None。
    """

    if _client is None:
        return
    settings = get_settings()
    correlation = current_correlation()
    usage = ExtractedUsageMetadata()
    if call.input_tokens is not None:
        usage["input_tokens"] = call.input_tokens
    if call.output_tokens is not None:
        usage["output_tokens"] = call.output_tokens
    try:
        run = RunTree(
            ls_client=_client,
            name=call.operation,
            run_type="embedding" if call.operation.startswith("embed_") else "llm",
            project_name=f"misura-{settings.environment}",
            start_time=started_at,
            end_time=ended_at,
            error=error_type,
            inputs={"text": input_text} if settings.langsmith_send_content else {},
            outputs={"text": output_text} if settings.langsmith_send_content else {},
        )
        run.add_metadata(
            {
                "ls_model_name": call.model,
                "release": settings.release,
                "requestId": correlation.request_id,
                "traceId": correlation.trace_id,
            }
        )
        run.set(usage_metadata=usage)
        run.post()
    except Exception as error:
        logger.warning(
            "ai_call_not_traced", operation=call.operation, error_type=type(error).__name__
        )
