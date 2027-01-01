# 58. 実装ガイド: LangSmith(AI の呼び出しの trace)

作成: 2027-01-01。ブランチ: `feat/langsmith`

## 1. 何を作るか

AI を 1 回呼ぶごとに、LangSmith に 1 件の記録(trace)を送る。どの呼び出しが遅いか、失敗したか、手元では、何を渡して何が返ったかを、画面で追えるようにする。

使用量の数え方と上限は、今までどおり DB の `ai_usage_events` を使う。LangSmith は、調べるためだけの道具で、止まっても機能は変わらない。

### 送るもの

| 項目 | 手元 | 手元で本文を有効にしたとき | 本番 |
|---|---|---|---|
| 処理の種類、モデル、開始と終了、トークン数、成否 | 送る | 送る | 送る |
| 失敗の種類(`RateLimitError` など) | 送る | 送る | 送る |
| `requestId`、`traceId`、release | 送る | 送る | 送る |
| AI に渡した文、AI の応答 | 送らない | **送る** | 送らない |
| 例外の文、利用者の ID、embedding のベクトル、固定の指示文(system prompt) | 送らない | 送らない | 送らない |

- API キーが空なら、何も送らない
- 本文を送る設定(`MISURA_LANGSMITH_SEND_CONTENT`)は、`MISURA_ENVIRONMENT` が `local` のときだけ使える。ほかの環境で有効にすると、起動に失敗する
- 評価(`misura.evals`)の呼び出しは送らない。1 回の評価で何百回も呼び、無料の枠を使い切るため

### 無料の枠(公式のページで確認、2027-01-01)

- Developer プランは 1 席で、月 5,000 trace まで。保存は 14 日
- カードを登録しなければ、超えた分は 429 で断られるだけで、費用はかからない
- 1 回の呼び出しが 1 trace。記録 1 件で 3 回ほど呼ぶので、月に約 1,600 件分

## 2. 設計で気をつけること

- **`track_ai_call` の 1 か所から送る。** 本番の AI の呼び出しは、全てここを通る。以前の案(38 の 4-6)の、OpenAI の wrapper と `@traceable` は使わない。入力と応答を丸ごと送るので、隠す設定に頼ることになるため
- **SDK の `hide_inputs` と `hide_outputs` には頼らない。** この 2 つは、例外の文には効かない(SDK 0.18.5 のコードで確認)。例外の文には、送った本文が入り得る。送る項目をこちらで選んで渡せば、本文は SDK に渡らない
- **AI の処理を待たせない。** `RunTree.post` は、SDK の背後の thread に積むだけ。試作では 1 回 1 ms 前後だった。LangSmith が 429 や 500 を返しても、応答しなくても、変わらなかった
- **送れなくても、AI の処理は失敗させない。** 例外は捕まえて、ログに残す
- **終了の前に、残りを送る。** 背後に積んだ分が失われるため。待つのは 5 秒まで
- **初期化は `startup` と `lifespan` で行う。** Sentry と違い、SDK が arq や FastAPI に手を入れないので、読み込みのときでなくてよい
- **`LANGSMITH_TRACING` は使わない。** LangChain 系のライブラリが自動で本文を送る設定。C1 で LangGraph を入れても、設定しなければ自動では送られない。C1 の trace は、C1 のガイドで決める

## 3. 直す場所(`apps/api`)

docstring は、実装のあとにまとめて足す。

### 3-1. 依存

```bash
uv add "langsmith>=0.18.5,<1"
```

### 3-2. `core/config.py`

import を変える。

```python
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
```

`sentry_dsn` の下に足す。

```python
    langsmith_api_key: SecretStr = SecretStr("")
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_send_content: bool = False

    @model_validator(mode="after")
    def _keep_content_out_of_deployed_environments(self) -> Self:
        if self.langsmith_send_content and self.environment != "local":
            raise ValueError(
                "MISURA_LANGSMITH_SEND_CONTENT is allowed only in the local environment"
            )
        return self
```

### 3-3. `ai/tracing.py`(新しいファイル)

```python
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

logger = structlog.get_logger(__name__)

_CLOSE_TIMEOUT_SECONDS = 5.0

_client: Client | None = None


def configure_ai_tracing() -> None:
    global _client
    settings = get_settings()
    api_key = settings.langsmith_api_key.get_secret_value().strip()
    if not api_key:
        return
    _client = Client(
        api_key=api_key, api_url=settings.langsmith_endpoint, omit_traced_runtime_info=True
    )


async def close_ai_tracing() -> None:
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
```

- `omit_traced_runtime_info`: OS や Python の版、環境変数の一部、git の版を、SDK が足さないようにする
- `ls_model_name`: LangSmith が、モデルの名前として読む決まった項目

### 3-4. `ai/usage.py`

import に足す。

```python
from misura.ai.tracing import trace_ai_call
from misura.core.timezone import utc_now
```

`AiCallResult` を `AiCallResult` に変え、応答の文を足す。トークン数だけではなくなるため。

```python
    input_tokens: int | None = None
    output_tokens: int | None = None
    output_text: str | None = None
```

`track_ai_call` は、`input_text` を受け取り、`AiCallResult` を渡す。

```python
@asynccontextmanager
async def track_ai_call(
    recorder: AiCallRecorder | None, *, operation: AiOperation, model: str, input_text: str
) -> AsyncGenerator[AiCallResult]:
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
            call,
            started_at=started_at,
            ended_at=utc_now(),
            error_type=error_type,
            input_text=input_text,
            output_text=result.output_text,
        )
        if recorder is not None:
            await recorder.record(call)
```

`BaseException` で受けるのは、今と同じく、取り消し(`CancelledError`)も失敗として残すため。

### 3-5. AI を呼ぶ 5 か所

どれも、`input_text` を渡し、`as tokens` を `as call` に、`tokens.` を `call.` に変える。

**`llm_clarification.py`**: user の文を変数に出し、messages と `input_text` の両方で使う。

```python
        user_content = f"category: {category}\n記録:\n{text}"
```

```python
            async with track_ai_call(
                self._recorder,
                operation=AI_OPERATION_CLARIFY,
                model=get_settings().open_ai_model,
                input_text=user_content,
            ) as call:
                completion = await client.chat.completions.create(...)  # 今のまま
                if completion.usage is not None:
                    call.input_tokens = completion.usage.prompt_tokens
                    call.output_tokens = completion.usage.completion_tokens
                if completion.choices:
                    call.output_text = completion.choices[0].message.content
```

**`llm_review_summary.py`**: 同じ形。変数は `user_content = _format_review(review)`。

**`llm_scenario_details.py`**: 同じ形。`input_text=text` を渡す。

**`provider_embedder.py`**: `input_text=text` を渡す。`output_text` は入れない。ベクトルは見ても役に立たず、大きいため。

**`jev_classifier.py`**: `input_text=text` を渡し、トークン数の下に足す。

```python
                    call.output_text = f"{result.choices} {result.scores}"
```

### 3-6. 起動と終了

`api/main.py` の `lifespan` と、`jobs/main.py` の `startup`、`shutdown`。どちらも import を足す。

```python
from misura.ai.tracing import close_ai_tracing, configure_ai_tracing
```

- 起動: `get_engine()` の次に `configure_ai_tracing()`
- 終了: `await dispose_engine()` の前に `await close_ai_tracing()`

### 3-7. `.env.example`

```bash
# LangSmith。キーが空なら送らない。本文を送る設定は、手元(local)だけで使える
MISURA_LANGSMITH_API_KEY=
MISURA_LANGSMITH_ENDPOINT=https://api.smith.langchain.com
MISURA_LANGSMITH_SEND_CONTENT=false
```

## 4. LangSmith の準備

1. https://smith.langchain.com で登録する。**保存する地域は、登録のときに決まり、後から変えられない**(米国、オランダ、シドニーなど)。米国以外にしたら、`MISURA_LANGSMITH_ENDPOINT` を、その地域の API の URL にする

   | 地域 | API の URL |
   |---|---|
   | 米国(既定) | `https://api.smith.langchain.com` |
   | EU(オランダ) | `https://eu.api.smith.langchain.com` |
   | APAC(シドニー) | `https://apac.api.smith.langchain.com` |

2. Settings の API Keys でキーを作り、`.env.local` に書く。カードは登録しない
3. project(`misura-local`)は、最初の送信で自動で作られる

## 5. 残る課題

- **記録 1 件の処理は、1 つにまとまらない。** 分類、聞き返し、embedding が別々の trace になる。同じ `traceId` で絞り込んで見る
- **費用とトークン数の集計は当てにしない。** 本物の LangSmith で見ると(2027-01-02)、費用が付いたのは `gpt-6-luna` だけで、Jev と embedding には付かなかった。embedding のトークン数は、metadata には入るが、集計の欄は 0 だった。正しい使用量は `ai_usage_events` で見る
- **送信に失敗すると、SDK が warning をログに出す。** 枠を超えた後は、呼ぶたびに出る。本文は含まれず、API キーは伏せられている(試作で確認)
- **固定の指示文は送らない。** release から、git で引く

## 6. 確認

`apps/api` で実行する。

```bash
uv run ruff check . && uv run ruff format --check .
uv run ty check src
uv run pytest
# 本物の AI を呼ぶテストを除く
uv run pytest -m integration --ignore-glob='*_live.py'
```

実機では、api と worker を再起動し、テスト用の記録を 1 件作って、LangSmith の画面に出ることを見る(本物の AI を 3 回ほど呼ぶ)。

### 完了の条件

- [x] AI を呼ぶ 5 か所の全てが、1 回につき 1 件送られる
- [x] 本文を有効にしなければ、入力、応答、例外の文が送られない
- [x] 手元以外で本文を有効にすると、起動に失敗する
- [x] キーが空なら送らず、送れなくても AI の処理は続く
- [x] 手元の記録が、LangSmith に届く(2027-01-02、記録 1 件で `classify`、`extract_details`、`embed_document` の 3 件。本文なし。API で読んで確認)
