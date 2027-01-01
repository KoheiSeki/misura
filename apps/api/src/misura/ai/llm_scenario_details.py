from collections.abc import Iterable
from datetime import date, time
from typing import Literal, Protocol

import structlog
from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    RateLimitError,
)
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from misura.ai.classification import (
    CAPTURE_CATEGORY_EXPENSE,
    CAPTURE_CATEGORY_REMINDER,
)
from misura.ai.scenario_details import ScenarioDetails, ScenarioDetailsProviderError
from misura.ai.usage import AI_OPERATION_EXTRACT_DETAILS, AiCallRecorder, track_ai_call
from misura.core.config import get_settings

logger = structlog.get_logger(__name__)

_INPUT_DESCRIPTION = """入力は、日付の一覧と、記録の本文である。\
「聞き返し」と「返信」が続くことがある。
かっこの中は、それを書いた日時である。日を数える起点にだけ使う。予定の日時ではない。"""

_REMINDER_PROMPT = f"""短い記録から、予定の日時を読み取る。
{_INPUT_DESCRIPTION}

次の順に決め、この順の項目の JSON だけを返す。
1. words: 予定の日や時刻を表す言葉を、本文と返信から、そのまま抜き出す。無ければ null。\
かっこの中の日時は、抜き出さない。
2. from: words を書いた日。本文にあれば本文の、返信にあればその返信の、かっこの中の日付。
3. status: 下の決まりで選ぶ。
4. day: 予定の日を、日付の一覧から 1 行、曜日も含めてそのまま写す。\
一覧に無い日なら「YYYY-MM-DD」だけを書く。日が決まらなければ null。
5. date: day の日付。day が null なら null。
6. time: 予定の時刻。24 時間の「HH:MM」。言葉に時刻が無ければ null。

status の決まり:
- found: words から、日が 1 つに決まる。
- undecided: 日が決まらず、利用者が、未定、分からない、のように答えた。
- missing: 日が決まらず、決まらないと役に立たない予定。予約、受診、面談、会議、行事、締め切り\
など、決まった日時に行うもの。「来月」のように、時期だけが書かれているものも含む。
- not_needed: 日が決まらず、決まっていなくても役に立つ。「傘を持っていく」「部屋を片付ける」\
のように、いつ行ってもよいことや、覚えておくだけのもの。
- words が null なら、found にしない。missing か not_needed かで迷ったら、not_needed にする。

日の決まり:
- 「明日」「3日後」などは、from から数える。本文の日ではなく、その言葉を書いた日から数える。
- 曜日だけなら、from より後の、最初のその曜日とする。from と同じ曜日は、書いた時刻より後の\
時刻なら from の日、前の時刻なら 7 日後とする。
- 「来週」は、from の次の月曜から日曜まで。「再来週」は、その次の 7 日間。その中で、曜日が\
同じ行を選ぶ。
- 「4/8」は 4 月 8 日。一覧に無い日でもよい。年が無ければ、from か、その後の、最も近い年とする。
- 時刻だけなら、from の日とする。
- 新しい返信を優先する。返信が日か時刻の片方だけを変えたら、もう片方は前のものを引き継ぐ。
- 聞き返しにある日時は、返信がそれを認めたときだけ使う。
- 暦に無い日付や、「来月の10時」のように日を 1 つに決められないものは、null にする。推測しない。

例(2026-04-01 水 12:00 に書いた本文):
「来週の土曜 16時 花見」
{{"words":"来週の土曜 16時","from":"2026-04-01","status":"found","day":"2026-04-11 土",\
"date":"2026-04-11","time":"16:00"}}
「授業参観」
{{"words":null,"from":null,"status":"missing","day":null,"date":null,"time":null}}"""

_EXPENSE_PROMPT = f"""短い記録から、支出の金額を読み取る。
{_INPUT_DESCRIPTION}

金額の決まり:
- 円の整数にする。「1,800円」は 1800、「3千円」は 3000、「1万2千円」は 12000。
- 新しい返信を優先する。返信が「1800」のように数字だけでも、円の金額とする。
- 金額が 2 つ以上あるときは、合計が書かれていれば合計、無ければ最初の金額とする。
- 円の金額が書かれていなければ、null にする。推測しない。

status の決まり:
- found: amount が決まった。
- undecided: amount は null で、返信がある。利用者が、分からない、忘れた、残さない、のように、\
金額を答えられないことを伝えている。
- missing: amount は null で、金額について、利用者がまだ何も答えていない。

返答は、次のどれかの形の JSON だけにする。
{{"status":"found","amount":1800}}
{{"status":"undecided","amount":null}}
{{"status":"missing","amount":null}}"""


_PROMPTS = {
    CAPTURE_CATEGORY_REMINDER: _REMINDER_PROMPT,
    CAPTURE_CATEGORY_EXPENSE: _EXPENSE_PROMPT,
}


class ScenarioDetailsClient(Protocol):
    """`LlmScenarioDetailsExtractor` が使う client の形。テストで fake に差し替えるための型。"""

    async def complete_json(self, *, text: str, category: str) -> str: ...


class SdkScenarioDetailsClient:
    """OpenAI の API に、予定の日時か、支出の金額の読み取りを要求する client。"""

    def __init__(self, recorder: AiCallRecorder | None = None) -> None:
        """記録係を受け取る。

        Args:
            recorder: AI の呼び出しの記録係。None なら記録しない。
        """

        self._recorder = recorder

    async def complete_json(self, *, text: str, category: str) -> str:
        """文をモデルに 1 回送り、応答の本文を、解釈せずに返す。

        SDK には再試行させない。再試行は job が行うので、重なると、待ち時間と費用が増えるため。

        Args:
            text: 本文と返信に、書いた日時と、日付の一覧を付けた文。
            category: `reminder` か `expense`。指示の文を選ぶ。

        Returns:
            応答の本文。JSON のはずだが、検証していない。本文が無ければ空の文字列。

        Raises:
            ScenarioDetailsProviderError: timeout、接続失敗、429、5xx。
        """

        client = AsyncOpenAI(
            api_key=get_settings().open_ai_api_key.get_secret_value(),
            base_url=get_settings().open_ai_base_url or None,
            timeout=get_settings().open_ai_timeout_seconds,
            max_retries=0,
        )

        messages: Iterable[ChatCompletionMessageParam] = [
            {"role": "system", "content": _PROMPTS[category]},
            {
                "role": "user",
                "content": text,
            },
        ]
        try:
            async with track_ai_call(
                self._recorder,
                operation=AI_OPERATION_EXTRACT_DETAILS,
                model=get_settings().open_ai_model,
                input_text=text,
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
            raise ScenarioDetailsProviderError() from error


class _DetailsOutput(BaseModel):
    """モデルの応答の JSON を、検証してから読むための型。

    予定と支出の応答を、この 1 つの型で受ける。指示していない項目は無視する。余計な項目の
    せいで、正しい値まで捨てないため。項目名を `date` にすると、型の `date` を隠してクラスを
    作れないので、JSON の名前は alias で受ける。

    Attributes:
        due_date: 予定の日。JSON の名前は `date`。
        due_time: 予定の時刻。JSON の名前は `time`。
        amount: 円の整数。上限は、保存する列が `integer` のため。超えると保存で失敗する。
        status: 値の有無と、聞き返しが要るかの、モデルの判定。意味は指示の文に書いた。
    """

    model_config = ConfigDict(extra="ignore")
    due_date: date | None = Field(default=None, alias="date")
    due_time: time | None = Field(default=None, alias="time")
    amount: int | None = Field(default=None, ge=0, le=2_147_483_647)
    status: Literal["found", "missing", "undecided", "not_needed"] | None = None


class LlmScenarioDetailsExtractor:
    """LLM で、予定の日時か、支出の金額を読み取る。"""

    def __init__(self, client: ScenarioDetailsClient | None = None) -> None:
        """モデルを呼ぶ client を受け取る。

        Args:
            client: モデルを呼ぶ client。None なら OpenAI の SDK を使う。
        """

        self._client = client or SdkScenarioDetailsClient()

    async def extract(self, text: str, *, category: str) -> ScenarioDetails:
        """文を読み、category に応じて、日時か金額を返す。

        Args:
            text: 本文と返信に、書いた日時と、日付の一覧を付けた文。
            category: `reminder` なら日時、`expense` なら金額を読む。

        Returns:
            読み取った値。応答の形が壊れているときは、すべて既定値の、空の値。

        Raises:
            ScenarioDetailsProviderError: timeout、接続失敗、429、5xx。
        """

        raw = await self._client.complete_json(text=text, category=category)
        return _details_from_output(raw, category=category)


def _details_from_output(raw: str, *, category: str) -> ScenarioDetails:
    """応答の JSON を検証して、`ScenarioDetails` に直す。

    形が壊れているときは、読めた項目だけを使わず、全部を空にする。壊れた日付を捨てて
    時刻だけを残すと、間違った期限になるため。例外にしないのは、記録そのものを失敗に
    するほどではないため。気づけるように、ログには残す。応答の値は、記録の内容を含み得る
    ので、壊れた項目の名前と、理由の種類だけを出す。

    Args:
        raw: モデルの応答の本文。
        category: `reminder` か `expense`。聞き返しを決めるときに、日と金額のどちらを見るか。

    Returns:
        読み取った値。`should_ask` は、モデルが `missing` と答え、値も無いときだけ True。
        値があるのに `missing` と答えたときは、値を信じる。
    """

    try:
        output = _DetailsOutput.model_validate_json(raw)
    except ValidationError as error:
        logger.warning(
            "scenario_details_output_invalid",
            category=category,
            errors=[{"loc": e["loc"], "type": e["type"]} for e in error.errors()],
        )
        return ScenarioDetails()
    value = output.due_date if category == CAPTURE_CATEGORY_REMINDER else output.amount
    return ScenarioDetails(
        due_date=output.due_date,
        due_time=output.due_time,
        amount=output.amount,
        should_ask=value is None and output.status == "missing",
    )
