# ガイド: AI 使用量の記録

2026-12-30。予定表の 4b の 1 つ目(ブランチ `feat/ai-usage`)。AI を呼ぶたびに、使用量を 1 行残す。画面での表示は、2 つ目の PR(`feat/usage-display`)で作る。

## 1. 背景

設定の「使用量」に、AI を使った回数を出す([33](./33-week10-5-ui-design.md))。あとから足すと過去の分が残らないので、記録を先に始める([39](./39-second-opinion-review.md) の 5-9)。

今の状態(コードで確認した):

- AI を呼ぶ処理は 5 種類。分類、聞き返し、日時と金額の読み取り、振り返りの要約、embedding(記録と検索)。
- トークン数を返しているのは、分類だけ。ほかは、API の応答にあっても捨てている。
- どの処理も、API を 1 回だけ呼ぶ(SDK の再試行は切ってある)。だから、1 回を 1 行にできる。

## 2. 設計

### 2-1. 決めたこと

1. **AI を呼ぶ部品に記録係を渡し、呼んだ直後に書く。** 戻り値に使用量を足す案(39 の 5-9)では、失敗が例外になり、記録が残らない。
2. **使用量の保存に失敗しても、処理は続ける。** ログ(`ai_usage_not_recorded`)に残す。
3. **記録を消しても、使用量は残す。** `capture_id` だけが空になる。AI を使った事実は変わらないため。
4. **処理の種類は 6 つ。** 39 の 5 つに、`extract_details`(日時と金額の読み取り)を足す。
5. **request ID と trace ID は、`CorrelationMixin` を使う。** ログと outbox にそろえる([46](./46-guide-correlation-id.md))。
6. **fake は記録しない。** 実際には AI を使っていないため。

### 2-2. 書くとき

どの処理も、AI を呼んだ直後に、`DbAiCallRecorder` が短い transaction を開いて書く。AI を呼ぶ間はどこも DB の接続を持たないので、書くときに使う接続は 1 本で済む。

検索も同じ形にできる。[51](./51-guide-search-transaction.md) で、検索の session を AI の後に開くようにしたため。

```text
記録の処理: claim(transaction)→ AI → 使用量を書く → … → 完了(transaction)
検索:       AI → 使用量を書く → 検索(transaction)
```

### 2-3. 39 の表の案から変えたこと

- **`call_count` を持たない。** 1 回を 1 行にするので、いつも 1 になる。回数は行数で数える。
- **`provider` を持たない。** 処理の種類とモデル名で分かる。画面の内訳も、処理の種類でまとめる。

### 2-4. 残る限界

- 処理の途中で記録が削除されると、`capture_id` の外部キーで保存に失敗し、その 1 回は残らない。
- AI を呼んだ直後、書く前にプロセスが止まると残らない。

## 3. 手順

### 3-1. migration

`supabase migration new ai_usage_events` で作り、次を書く。適用は `supabase migration up`。

```sql
create table app.ai_usage_events (
    id uuid primary key,
    user_id uuid not null references app.profiles (user_id) on delete cascade,
    capture_id uuid references app.captures (id) on delete set null,
    processing_generation integer,
    operation text not null,
    model text not null,
    outcome text not null,
    input_tokens integer,
    output_tokens integer,
    request_id text,
    trace_id text not null,
    created_at timestamptz not null default now(),
    constraint ck_ai_usage_events__operation check (
        operation in ('classify', 'clarify', 'extract_details', 'review_summary', 'embed_document', 'embed_query')
    ),
    constraint ck_ai_usage_events__outcome check (outcome in ('succeeded', 'failed')),
    constraint ck_ai_usage_events__input_tokens check (input_tokens >= 0),
    constraint ck_ai_usage_events__output_tokens check (output_tokens >= 0),
    constraint ck_ai_usage_events__request_id check (request_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    constraint ck_ai_usage_events__trace_id check (trace_id ~ '^[a-f0-9]{32}$')
);

create index ix_ai_usage_events__user_id_created_at
    on app.ai_usage_events (user_id, created_at desc);
-- capture を消すときに、参照している行を探すため
create index ix_ai_usage_events__capture_id
    on app.ai_usage_events (capture_id);

revoke all on app.ai_usage_events from public, anon, authenticated;
grant select, insert on app.ai_usage_events to misura_runtime;
grant select, insert on app.ai_usage_events to misura_worker;

alter table app.ai_usage_events enable row level security;
create policy ai_usage_events_owner on app.ai_usage_events for all to misura_runtime
    using (user_id = (select auth.uid()))
    with check (user_id = (select auth.uid()));
```

更新と削除の権限は渡さない。使った量の記録は、足すだけにするため。利用者を消したときは、外部キーの cascade で消える。

### 3-2. `ai/usage.py` に足す

`LlmUsage` は評価が使うので残す。

```python
AiOperation = Literal[
    "classify", "clarify", "extract_details", "review_summary", "embed_document", "embed_query"
]
AiOutcome = Literal["succeeded", "failed"]

AI_OPERATION_CLASSIFY: Final = "classify"
AI_OPERATION_CLARIFY: Final = "clarify"
AI_OPERATION_EXTRACT_DETAILS: Final = "extract_details"
AI_OPERATION_REVIEW_SUMMARY: Final = "review_summary"
AI_OPERATION_EMBED_DOCUMENT: Final = "embed_document"
AI_OPERATION_EMBED_QUERY: Final = "embed_query"


@dataclass(frozen=True, slots=True)
class AiCall:
    operation: AiOperation
    model: str
    outcome: AiOutcome
    input_tokens: int | None
    output_tokens: int | None


class AiCallRecorder(Protocol):
    async def record(self, call: AiCall) -> None: ...


@dataclass(slots=True)
class AiCallTokens:
    input_tokens: int | None = None
    output_tokens: int | None = None


@asynccontextmanager
async def track_ai_call(
    recorder: AiCallRecorder | None, *, operation: AiOperation, model: str
) -> AsyncGenerator[AiCallTokens]:
    tokens = AiCallTokens()
    outcome: AiOutcome = "failed"
    try:
        yield tokens
        outcome = "succeeded"
    finally:
        if recorder is not None:
            await recorder.record(
                AiCall(
                    operation=operation,
                    model=model,
                    outcome=outcome,
                    input_tokens=tokens.input_tokens,
                    output_tokens=tokens.output_tokens,
                )
            )
```

`finally` で記録するので、失敗も残り、例外はそのまま上がる。

使う側は、文字列ではなく定数を渡す。`Final` を付けるのは、値を `AiOperation` の引数にそのまま渡せるようにするため。`AiOperation` は、6 つ以外の値を防ぐ型として残す。

### 3-3. AI を呼ぶ部品

API を実際に呼ぶクラスが、記録係を受け取る。`recorder` は省けるようにし、評価は渡さない。

| ファイル | クラス | operation |
| --- | --- | --- |
| `jev_classifier.py` | `JevCaptureClassifier` | `AI_OPERATION_CLASSIFY` |
| `llm_clarification.py` | `SdkClarificationClient` | `AI_OPERATION_CLARIFY` |
| `llm_scenario_details.py` | `SdkScenarioDetailsClient` | `AI_OPERATION_EXTRACT_DETAILS` |
| `llm_review_summary.py` | `SdkReviewClient` | `AI_OPERATION_REVIEW_SUMMARY` |
| `provider_embedder.py` | `SdkEmbeddingClient` | 引数 `operation` で受ける |

形は、どれも同じ。

```python
model = get_settings().open_ai_model
async with track_ai_call(
    self._recorder, operation=AI_OPERATION_CLARIFY, model=model
) as tokens:
    completion = await client.chat.completions.create(model=model, ...)
    if completion.usage is not None:
        tokens.input_tokens = completion.usage.prompt_tokens
        tokens.output_tokens = completion.usage.completion_tokens
```

- `track_ai_call` は、今の `try ... except` の内側に置く。例外の変換は変わらない。
- 包むのは、API の呼び出しと、トークン数の代入だけ。応答を使う処理まで入れると、AI は成功したのに、その後の例外で `failed` と記録される。
- embedding の応答には、出力のトークン数が無い。`input_tokens` だけを入れる。
- Jev は `result.usage.input_tokens` と `output_tokens`。`Classification.usage` は評価が使うので残す。

### 3-4. `ai/factory.py`

5 つの `build_...` が `recorder: AiCallRecorder | None = None` を受け、本物の部品にだけ渡す。

```python
return LlmClarificationGenerator(SdkClarificationClient(recorder))
```

`build_text_embedder` は、`operation: AiOperation = AI_OPERATION_EMBED_DOCUMENT` もキーワード引数で受ける。

### 3-5. `modules/usage/`(新規)

- `__init__.py`: 空
- `models.py`: `AiUsageEventModel(CorrelationMixin, Base)`。3-1 の列に合わせる。
- `recorder.py`:

```python
class DbAiCallRecorder:
    def __init__(
        self,
        user_id: UUID,
        *,
        capture_id: UUID | None = None,
        processing_generation: int | None = None,
    ) -> None: ...

    async def record(self, call: AiCall) -> None:
        try:
            async with session_scope(user_id=self._user_id) as session:
                session.add(AiUsageEventModel(id=uuid7(), ...))
        except Exception as error:
            logger.warning(
                "ai_usage_not_recorded",
                operation=call.operation,
                outcome=call.outcome,
                error_type=type(error).__name__,
                exc_info=True,
            )
```

### 3-6. つなぐ

**`process_capture_job.py`**: claim のあとで記録係を作り、4 つの部品に渡す。

```python
recorder = DbAiCallRecorder(
    claimed.user_id,
    capture_id=claimed.capture_id,
    processing_generation=claimed.processing_generation,
)
```

embedder は `build_text_embedder(recorder, operation=AI_OPERATION_EMBED_DOCUMENT)`。今は claim の前に作っているので、その行を消し、`CaptureAnalyzer` に直接渡す。

**ダイジェスト**: `PreparedDigest` に `user_id: UUID` を足し(先頭。既定値なし)、`prepare_report` で入れる。`generate_digest_report_job.py` で `DbAiCallRecorder(prepared.user_id)` を作り、`build_review_summarizer` に渡す。

**検索**: `captures/router.py` の `_get_capture_searcher` で、記録係を持たせた embedder を渡す。`CaptureSearcher` と `CaptureService` は変えない。

```python
def _get_capture_searcher(principal: Principal = Depends(get_principal)) -> CaptureSearcher:
    embedder = build_text_embedder(
        DbAiCallRecorder(principal.user_id), operation=AI_OPERATION_EMBED_QUERY
    )
    return CaptureSearcher(embedder, _build_capture_service)
```

### 3-7. `ai/metrics.py` を消す

`record_llm_call()` を呼んでいる 7 つのファイル(`fake_` の 3 つと、`llm_` の 4 つ)からも消す。数えた値は、テストでしか読んでいない。

## 4. 確認

| テスト | 確かめること |
| --- | --- |
| `test_ai_usage.py` | 6 種類の呼び出しが、モデル、成否、トークン数と一緒に記録係へ渡る。失敗しても渡り、例外はそのまま上がる |
| `test_capture_search_transaction.py` | 検索の使用量を、AI の直後、検索の session を開く前に書く。AI が失敗しても書く |
| `integration/test_ai_usage_events.py` | job が失敗しても残る。記録を消しても残る。保存の失敗が呼び出し側に伝わらない |
| `integration/test_rls_isolation.py` | 自分の行だけを読み書きできる。更新と削除はできない |

2026-12-30 に、この手順の試作で確かめた(AI は fake、表は一時的に作って消した)。単体 977 件、integration 160 件が通り、5 件はプーラーの設定が無くて飛ばした。試作は `src/` に残していない。

2026-12-31 に、実装したコードで、本物の AI でも確かめた(記録 1 件と検索 1 回)。`classify`、`extract_details`、`embed_document`、`embed_query` の 4 行が、トークン数つきで入った。`clarify` と `review_summary` は、本物の応答では確かめていない。

### つまずいたときの症状

| 症状 | 考えられる原因 |
| --- | --- |
| `jev_classifier.py` で ruff の E501 | 字下げが深くなり、指示の文が 100 文字を超えた。`questions` を、呼ぶ前に変数にする |

### 完了の条件

- [x] 単体テスト、integration テスト、`ruff check`、`ruff format --check`、`ty check` が通る
- [x] 本物の AI で記録と検索を 1 回ずつ行い、行が増え、トークン数が入る

## 5. 次の PR(表示)で決めること

2026-12-31 に決めた。詳しくは [52](./52-guide-usage-display.md)。

- 月の上限の回数: 3,000 回
- 上限に達したとき: 記録の整理だけを止め、翌月 1 日に自動で行う
- 今月の数え方は、33 のとおり(利用者のタイムゾーンで、毎月 1 日から)
