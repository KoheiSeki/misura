from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    RateLimitError,
)
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel, Field, ValidationError
from pydantic.config import ConfigDict

from misura.ai.classification import CallUsage, Classification, ClassificationTimeoutError
from misura.core.config import get_settings

CAPTURE_LLM_CLASSIFY_PROMPT_VERSION = "capture-llm-classify-v1"

_SYSTEM_PROMPT = "\n".join(
    [
        "次の一文を、許可された category のどれか 1 つに分類する。",
        "shopping: 買う、注文する、在庫を補う",
        "reminder: 時刻や日付を伴う予定、想起",
        "expense: 金額を伴う支出の記録",
        "note: 後で読む、保管する情報",
        "chat: 会話、感想、上のどれにも決まらない雑談",
        "confidence は、選んだ category が正しい確率の自己評価を 0 から 1 で書く。",
        "urgency は、この一文の緊急度を 0 から 1 で書く。",
        '返答は {"category":"...","confidence":0.0,"urgency":0.0} の形の JSON だけにする。',
    ]
)


@dataclass(frozen=True, slots=True)
class CompletionResult:
    """モデルへの 1 回の要求の結果。応答の本文と、使ったトークン数。

    Attributes:
        content: 応答の本文。JSON のはずだが、検証していない。本文が無ければ空の文字列。
        input_tokens: 入力のトークン数。サーバーが報告しなければ None。手元のサーバーは
            返さないことがある。
        output_tokens: 出力のトークン数。input_tokens と同じく、報告が無ければ None。
    """

    content: str
    input_tokens: int | None
    output_tokens: int | None


class ClassificationOutput(BaseModel):
    """モデルの応答の JSON を、検証してから読むための型。

    形は、system の文で指示した `{"category":"...","confidence":0.0,"urgency":0.0}` と
    同じにする。文の形を変えるときは、この型も一緒に変える。モデルは指示していない
    項目を足すことがあるので、無視する(`extra="ignore"`)。足された項目のせいで、
    正しい分類まで捨てないため。

    category は、許可した値の `Literal` にせず、文字列のまま受ける。許可外の値を
    ここで弾くと、評価で「不正な出力」として数えられず、本番の
    `normalize_classification` が直す経路とも食い違うため。confidence と urgency は
    0 から 1 の範囲を検査する。範囲外の値は、読めない出力として扱う。

    API のスキーマではない。OpenAPI には出ず、この adapter の中だけで使う。

    Attributes:
        category: モデルが選んだ category。許可された値かどうかは検査しない。
        confidence: 選んだ category が正しい確率の、モデルの自己評価。0 から 1。
        urgency: 緊急度。0 から 1。
    """

    model_config = ConfigDict(extra="ignore")
    category: str
    confidence: float = Field(ge=0, le=1)
    urgency: float = Field(ge=0, le=1)


class ClassificationModelClient(Protocol):
    """`LlmCaptureClassifier` が使う client の形。テストで fake に差し替えるための型。

    port ではない。実装は同じファイルの `SdkClassificationClient` だけで、外部依存を
    切り離す目的はない。テストが、`SdkClassificationClient` を継承しない fake を渡しても、
    型の検査が通るようにするために置いている。`llm_review_summary.py` の
    `ReviewModelClient` と同じ形。
    """

    async def complete_json(self, *, text: str) -> CompletionResult:
        """本文をモデルに 1 回送り、応答の本文とトークン数を、解釈せずに返す。

        要求は 1 回だけにし、実装の中で再試行しない。評価は、失敗を失敗として数えて
        件数で気づく設計で、再試行すると、測った遅延と回数がゆがむため。

        Args:
            text: 分類する本文。

        Returns:
            応答の本文と、トークン数。読めない応答でも例外にせず、そのまま返す。
            検証は `LlmCaptureClassifier` が行う。

        Raises:
            ClassificationTimeoutError: timeout、接続失敗、429、5xx。
        """

        ...


class SdkClassificationClient:
    """OpenAI 互換の API に、分類を要求する client。

    本番の API だけでなく、手元のサーバー(`mlx_lm.server` など)にも向けられる。
    接続先とモデルを切り替えて、同じ評価データで比べるため。呼び出しのたびに SDK の
    client を作る。
    """

    def __init__(
        self, *, base_url: str | None = None, model: str | None = None, api_key: str | None = None
    ) -> None:
        """接続先、モデル、キーを受け取る。

        引数が None の項目は、設定の値を使う。キーは、引数も設定も空のときに限り、
        `"local"` にする。手元のサーバーはキーを見ないが、SDK は空のキーだと client を
        作る時点で失敗するため。

        Args:
            base_url: API の base URL。None なら設定の `open_ai_base_url`。
            model: モデル名。None なら設定の `open_ai_model`。
            api_key: API キー。None なら設定の `open_ai_api_key`。それも空なら `"local"`。
        """

        settings = get_settings()
        self._base_url = base_url or settings.open_ai_base_url or None
        self._model = model or settings.open_ai_model
        key = api_key if api_key is not None else settings.open_ai_api_key.get_secret_value()
        self._api_key = key.strip() or "local"

    async def complete_json(self, *, text: str) -> CompletionResult:
        """本文を OpenAI 互換の API に送り、応答の本文とトークン数を、解釈せずに返す。

        `temperature=0` と `json_object` モードで、1 回だけ要求する。temperature を 0 に
        するのは、同じ入力ならなるべく同じ答えにして、評価を繰り返したときの差を、
        モデルのばらつきではなく実装の差として読めるようにするため。system の文には、
        出力の形と `JSON` の語を書く(json_object モードの条件)。user には本文だけを入れる。

        SDK の再試行は切る(`max_retries=0`)。評価では、失敗を失敗として数え、遅延も
        実際の 1 回分で測るため。

        キーが空のときは、`"local"` を渡す。手元のサーバーはキーを見ないが、SDK は
        空のキーだと client を作る時点で失敗するため。

        トークン数は、応答の `usage` から読む。`usage` が無いサーバーでは、どちらも
        None にする。0 にすると、「使っていない」と「分からない」が混ざるため。

        Args:
            text: 分類する本文。

        Returns:
            応答の本文と、トークン数。本文が無ければ、content は空の文字列。

        Raises:
            ClassificationTimeoutError: timeout、接続失敗、429、5xx。それ以外の API の
                失敗(400 など)は、そのまま送出する。
        """

        client = AsyncOpenAI(
            api_key=self._api_key,
            base_url=self._base_url,
            timeout=get_settings().open_ai_timeout_seconds,
            max_retries=0,
        )

        messages: Iterable[ChatCompletionMessageParam] = [
            {
                "role": "system",
                "content": _SYSTEM_PROMPT,
            },
            {"role": "user", "content": text},
        ]
        try:
            completion = await client.chat.completions.create(
                model=self._model,
                messages=messages,
                temperature=0,
                response_format={"type": "json_object"},
            )
        except (
            APITimeoutError,
            APIConnectionError,
            RateLimitError,
            InternalServerError,
        ) as error:
            raise ClassificationTimeoutError() from error
        usage = completion.usage
        return CompletionResult(
            content=completion.choices[0].message.content or "",
            input_tokens=usage.prompt_tokens if usage is not None else None,
            output_tokens=usage.completion_tokens if usage is not None else None,
        )


class LlmCaptureClassifier:
    """`CaptureClassifier` の、OpenAI 互換の API を使う実装。評価のために置いている。

    HTTP の境界は `ClassificationModelClient` に任せ、このクラスは JSON の解釈だけを持つ。
    テストでは、client を fake に差し替える。

    `factory.py` には繋がない。本番の分類は Jev のままで、この実装は、Jev と比べるために
    評価で使う。本番の分類器を切り替えるかどうかは、評価の結果を見てから決める。
    """

    def __init__(self, client: ClassificationModelClient | None = None) -> None:
        """要求を送る client を受け取る。

        Args:
            client: モデルに要求を送る client。None なら `SdkClassificationClient()`。
        """

        self._client = client if client is not None else SdkClassificationClient()

    async def classify_capture(self, text: str, *, question_version: str) -> Classification:
        """本文を LLM に 1 回送り、返ってきた JSON から分類を取り出す。

        評価だけが使うので、呼び出しを `AiCallRecorder` には渡さない。使った量は、戻り値の `usage`
        から、評価のレポートに出る。

        応答が JSON として読めない、項目が足りない、範囲外のときは、再試行せず、
        category を `unknown`、confidence を 0、urgency を 0.0 にして返す。spec は、
        structured output の不正を再試行しないと決めている。評価の側は、category が
        許可された値に無いことで、不正な出力として数える。許可外の category は、この
        クラスでは直さない。直すのは、本番と同じ `normalize_classification` の役目。

        どの場合も、`usage` を付ける。読めない出力でも、トークンは使っているため。
        confidence は `Decimal(str(value))` で作り、float の誤差を持ち込まない。

        `question_version` は、受け取った値をそのまま返す。この分類器の prompt の版は
        `CAPTURE_LLM_CLASSIFY_PROMPT_VERSION` で、評価のレポートの prompt_version に残る。

        Args:
            text: 分類する本文。
            question_version: `Classification` に載せる版。

        Returns:
            取り出した分類。読めないときは unknown。

        Raises:
            ClassificationTimeoutError: client が送出したものを、そのまま上げる。
        """

        result = await self._client.complete_json(text=text)
        output = _read_output(result.content)
        usage = CallUsage(input_tokens=result.input_tokens, output_tokens=result.output_tokens)
        if output is None:
            return Classification(
                category="unknown",
                confidence=Decimal(0),
                urgency_score=0.0,
                question_version=question_version,
                usage=usage,
            )
        return Classification(
            category=output.category,
            confidence=Decimal(str(output.confidence)),
            urgency_score=output.urgency,
            question_version=question_version,
            usage=usage,
        )


def _read_output(content: str) -> ClassificationOutput | None:
    """応答の本文を検証して読む。読めなければ None。

    JSON として読めない、項目が足りない、範囲外のときは、例外にせず None にする。
    不正な出力は、再試行せず unknown として扱う方針なので、例外にすると、呼び出し側が
    全部のケースで捕まえる必要があるため。
    """

    try:
        return ClassificationOutput.model_validate_json(content)
    except ValidationError:
        return None
