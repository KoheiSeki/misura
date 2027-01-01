"""AI の呼び出しにかかった量を扱う。

用途は 2 つある。`LlmUsage` は、評価のレポートで、モデルごとの費用と、壊れた出力の多さを
比べるのに使う。`track_ai_call` は、本番の呼び出しを 1 回ずつ、LangSmith と、記録係
(`AiCallRecorder`)に渡す。保存の方法は、記録係が決める。このモジュールは DB を知らない。
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Final, Literal, Protocol

from misura.ai.tracing import trace_ai_call
from misura.core.timezone import utc_now

AiOperation = Literal[
    "classify", "clarify", "extract_details", "review_summary", "embed_document", "embed_query"
]
AI_OPERATION_CLASSIFY: Final = "classify"
AI_OPERATION_CLARIFY: Final = "clarify"
AI_OPERATION_EXTRACT_DETAILS: Final = "extract_details"
AI_OPERATION_REVIEW_SUMMARY: Final = "review_summary"
AI_OPERATION_EMBED_DOCUMENT: Final = "embed_document"
AI_OPERATION_EMBED_QUERY: Final = "embed_query"
AiOutcome = Literal["succeeded", "failed"]


@dataclass
class LlmUsage:
    """LLM の呼び出し回数と、トークン数の合計を数える入れ物。

    評価の集計で、予測のトークン数を 1件ずつ足していく。そのため frozenにしない。
    トークン数は、1 回でも数が分からない呼び出しがあれば、以後ずっと None にする。
    分からない回を 0 として足すと、実際より少ない合計を、正しい値のように見せてしまうため。

    Attributes:
        calls: LLM を呼んで、応答を受け取った回数。
        input_tokens: 入力のトークン数の合計。数が分からない呼び出しが 1 回でもあれば None。
        output_tokens: 出力のトークン数の合計。数が分からない呼び出しが 1 回でもあれば None。
    """

    calls: int = 0
    input_tokens: int | None = 0
    output_tokens: int | None = 0

    def add(self, *, input_tokens: int | None, output_tokens: int | None) -> None:
        """1 回の呼び出しの量を足す。

        Args:
            input_tokens: この呼び出しの入力のトークン数。サーバーが usage を返さなければ None。
            output_tokens: この呼び出しの出力のトークン数。サーバーが usage を返さなければ None。
        """

        self.calls += 1
        self.input_tokens = _add_known(self.input_tokens, input_tokens)
        self.output_tokens = _add_known(self.output_tokens, output_tokens)


@dataclass(frozen=True, slots=True)
class AiCall:
    """AI の API を 1 回呼んだ結果。使用量の記録の 1 行になる。

    Attributes:
        operation: 処理の種類。
        model: 呼んだモデルの名前。
        outcome: API の呼び出しが、例外なしに終わったか。応答の中身の良し悪しは含まない。
        input_tokens: 入力のトークン数。失敗したときと、API が usage を返さないときは None。
        output_tokens: 出力のトークン数。embedding のように、出力のトークンが無い処理も None。
    """

    operation: AiOperation
    model: str
    outcome: AiOutcome
    input_tokens: int | None
    output_tokens: int | None


@dataclass(slots=True)
class AiCallResult:
    """`track_ai_call` の中で、応答のトークン数と文を入れる入れ物。

    応答を受け取るまで分からないので、後から書き込めるよう、frozen にしない。書き込まな
    かった項目は None のままで、「分からない」を表す。

    Attributes:
        input_tokens: 入力のトークン数。
        output_tokens: 出力のトークン数。
        output_text: 応答の文。LangSmith に送るためのもので、記録係には渡さない。
    """

    input_tokens: int | None = None
    output_tokens: int | None = None
    output_text: str | None = None


class AiCallRecorder(Protocol):
    """AI の呼び出しを 1 回ずつ受け取る記録係。

    AI を呼ぶ部品が、DB や保存の方法を知らずに済むように置いている。
    """

    async def record(self, call: AiCall) -> None:
        """呼び出し 1 回を残す。

        保存に失敗しても、例外を出さない。`track_ai_call` の `finally` から呼ばれるので、例外を
        出すと、成功した AI の処理まで失敗になり、AI の元の例外も隠れるため。

        Args:
            call: 終わった呼び出し。成功と失敗の両方が渡される。
        """

        ...


@asynccontextmanager
async def track_ai_call(
    recorder: AiCallRecorder | None, *, operation: AiOperation, model: str, input_text: str
) -> AsyncGenerator[AiCallResult]:
    """中で行う AI の呼び出し 1 回を、終わった直後に、LangSmith と記録係へ渡す。

    例外が出たときも `failed` として渡し、例外はそのまま上げる。失敗した呼び出しも、AI を使った
    回数に入るため。

    LangSmith には、記録係の有無に関係なく渡す。送るかは、`configure_ai_tracing` を呼んだかで
    決まる。

    中に入れるのは、API の呼び出しと、トークン数と文の代入だけにする。応答を使う処理まで入れると、
    AI は成功したのに、その後の例外で `failed` になる。

    Args:
        recorder: 記録係。None なら記録しない。評価の道具は渡さない。
        operation: 処理の種類。`AI_OPERATION_*` を渡す。
        model: 呼ぶモデルの名前。
        input_text: AI に渡す文。LangSmith に送るためのもので、記録係には渡さない。

    Yields:
        応答のトークン数と文を入れる入れ物。
    """

    result = AiCallResult()
    error_type: str | None = None
    started_at = utc_now()
    try:
        yield result
    except BaseException as error:
        error_type = type(error).__name__
        raise
    finally:
        call = AiCall(
            operation=operation,
            model=model,
            outcome="succeeded" if error_type is None else "failed",
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )
        trace_ai_call(
            call=call,
            started_at=started_at,
            ended_at=utc_now(),
            error_type=error_type,
            input_text=input_text,
            output_text=result.output_text,
        )
        if recorder is not None:
            await recorder.record(call)


def _add_known(total: int | None, value: int | None) -> int | None:
    """どちらかが None なら None、どちらも数なら和を返す。"""

    if total is None or value is None:
        return None
    return total + value
