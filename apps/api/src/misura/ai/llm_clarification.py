from collections.abc import Iterable
from typing import Protocol

from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    RateLimitError,
)
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel, ConfigDict, ValidationError

from misura.ai.classification import (
    CAPTURE_CATEGORY_CRITERIA,
    CLARIFICATION_FALLBACK_TEXT,
    ClarificationProviderError,
    normalize_clarification_text,
)
from misura.ai.usage import (
    AI_OPERATION_CLARIFY,
    AiCallRecorder,
    track_ai_call,
)
from misura.core.config import get_settings

_CATEGORY_LINES = "\n".join(
    f"- {category}: {meaning}" for category, meaning in CAPTURE_CATEGORY_CRITERIA.items()
)

# 目的(どの種類かを決める)を伝える。伝えないと、AI は内容の細部を聞き、答えてもらっても
# 分類が決まらない
_SYSTEM_PROMPT = f"""あなたは、短い記録を整理するアプリ Misura の聞き返しを作る。
目的は、記録を次の 5 つの種類のどれとして扱うかを決めること。
{_CATEGORY_LINES}
category は、確信の低い、今の推測である。

聞き返しの決まり:
- 利用者がこの記録をどう扱いたいかが分かる質問を、1 つだけ作る。
- 内容の細かい説明は求めない。種類を決める役に立たないため。
- ありそうな種類を 2 つか 3 つに絞り、普段の言葉で選べるように聞く。英語の種類の名前は出さない。
- 「聞き返し」と「返信」があれば、それまでのやり取りである。返信で分かったことを前提にし、\
同じことを聞き直さない。
- 60 文字くらいまでの、短い 1 文にする。

返答は {{"question":"..."}} の形の JSON だけにする。"""


class ClarificationModelClient(Protocol):
    async def complete_json(self, *, text: str, category: str) -> str: ...


class SdkClarificationClient:
    """OpenAI 互換の API に、聞き返しの文を要求する client。

    接続先、キー、モデル、timeout は設定から読む。呼び出しのたびに SDK の client を作る。
    """

    def __init__(self, recorder: AiCallRecorder | None = None) -> None:
        """記録係を受け取る。

        Args:
            recorder: AI の呼び出しの記録係。None なら記録しない。
        """

        self._recorder = recorder

    async def complete_json(self, *, text: str, category: str) -> str:
        client = AsyncOpenAI(
            api_key=get_settings().open_ai_api_key.get_secret_value(),
            base_url=get_settings().open_ai_base_url or None,
            timeout=get_settings().open_ai_timeout_seconds,
            max_retries=0,
        )

        user_content = f"category: {category}\n記録:\n{text}"
        messages: Iterable[ChatCompletionMessageParam] = [
            {
                "role": "system",
                "content": _SYSTEM_PROMPT,
            },
            {
                "role": "user",
                "content": user_content,
            },
        ]
        try:
            async with track_ai_call(
                self._recorder,
                operation=AI_OPERATION_CLARIFY,
                model=get_settings().open_ai_model,
                input_text=user_content,
            ) as call:
                completion = await client.chat.completions.create(
                    model=get_settings().open_ai_model,
                    messages=messages,
                    response_format={"type": "json_object"},
                )
                if completion.usage is not None:
                    call.input_tokens = completion.usage.prompt_tokens
                    call.output_tokens = completion.usage.completion_tokens
                if completion.choices:
                    call.output_text = completion.choices[0].message.content
            content = completion.choices[0].message.content
            return content if content is not None else ""
        except (
            APITimeoutError,
            APIConnectionError,
            RateLimitError,
            InternalServerError,
        ) as error:
            raise ClarificationProviderError() from error


class _ClarificationOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    question: str


class LlmClarificationGenerator:
    def __init__(self, client: ClarificationModelClient | None = None) -> None:
        self._client = client or SdkClarificationClient()

    async def generate_clarification(self, text: str, *, category: str) -> str:
        raw = await self._client.complete_json(text=text, category=category)
        return _clarification_text_from_output(raw)


def _clarification_text_from_output(raw: str) -> str:
    try:
        question = _ClarificationOutput.model_validate_json(raw).question
    except ValidationError:
        return CLARIFICATION_FALLBACK_TEXT
    return normalize_clarification_text(question)
