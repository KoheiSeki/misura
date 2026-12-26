# ガイド: Correlation ID を job まで通す(着手順序 3b)

2026-12-26。ブランチは `feat/correlation-id`。[38](./38-production-infrastructure.md) の着手順序の 3b にあたる。このガイドは、**背景、技術の説明、設計、作業の手順、確認すること**をまとめる。`src/` は、これまでどおり、あなたが書く。私は、RED のテストと、計画、レビューを出す。ガイドの形は、[テンプレート](../templates/guide-template.md)に従う。

**状態(2026-12-26):** 実装と確認が済んだ。結果は、**10**。

## 0. このガイドの読み方

- **1 と 2 は、背景と技術の説明。** 2-1(ID が、どこで生まれ、どこを通るか)を、先に読む。
- **3 が、設計。** 3-1 の図と表が、中心。3-2 は、検討した案。
- **4 が、作業の手順とテスト。** 5 は、完了のチェックリスト。6 は、つまずいたときの症状。9 は、実験の記録。
- **範囲:** この作業は、**outbox に `request_id` と `trace_id` を持たせ、job のログに、それを付けること**と、**定期バッチの実行ごとに、`trace_id` を作ること**まで。web から `traceparent` を送る部分(CORS の `allow_headers` を含む)、Sentry と OpenTelemetry(5)、Capture と digest の行に ID を持たせること(3-2 の案 D)は、しない。
- 確かめていないことは、「未確認」と書く。確かめたことは、いつ、何で確かめたかを書く(9)。**このガイドのテストは、使い捨ての試作の実装で、すべて通ることを確かめた**(9 の実験 4)。試作は、リポジトリに入れていない。

## 1. 背景

### 1-1. なぜ、この作業をするのか

- 3(構造化ログ、[45](./45-guide-structured-logs.md))で、api のログに、`requestId` と `traceId` が付いた。利用者が報告する `requestId`(応答の problem+json に入っている)で、api のログを引ける。
- **だが、その先で、辿れなくなる。** Capture は、api が受け付けて 202 を返した後、worker の job が処理する。「この Capture が、いつまでも処理中にならない」という報告を受けても、`requestId` で引けるのは、api の `request_completed` の 1 行だけ。worker のログには、`requestId` も `traceId` も無い。
- **定期バッチも、同じ。** `run_daily_digest` は、15 分ごとに、全利用者分の行を作る。ある利用者の digest が作られなかったとき、「どの実行の、どのログか」を、まとめて引く ID が無い。
- 決定の根拠は、[38](./38-production-infrastructure.md) の 4-10(「outbox に `request_id` を持たせる。定期バッチは、実行ごとに `runId` を作る」)。**このガイドで、`runId` を、`traceId` に替える**(理由は 2-1 と 3-2 の案 G)。2026-12-25 の議論で、決めた。
- 後の作業が、これを前提にする。5(Sentry の trace)、5c(`/health/pipeline`)、4b(AI 使用量の記録を、`traceId` で引く)。

### 1-2. 今の実装(コードで確認した)

| 場所 | 役割 |
| --- | --- |
| `apps/api/src/misura/modules/outbox/models.py` の `OutboxModel` | `app.outbox_events` の行。`id`、`user_id`、`aggregate_type`、`aggregate_id`、`event_type`、`processing_generation`、`status`、`available_at`、`published_at`、`created_at`。**ID を持つ列は、無い** |
| `modules/captures/repository.py`(3 か所)、`modules/digests/repository.py`(3 か所) | `OutboxModel(...)` を足す場所は、**合わせて 6 か所**。Capture の作成(`create_capture`)、Capture の再実行(`retry_failed_capture`)、止まった Capture の回復(`recover_stalled_captures`)、digest の行の作成(`claim_report`。`on_conflict_do_nothing` で、行が無いときだけ outbox を足す)、digest の再実行(`requeue_failed_report`)、止まった digest の再予約(`requeue_stalled_reports`) |
| `modules/outbox/types.py` の `OutboxEvent` | relay が読む項目。`id`、`aggregate_id`、`aggregate_type`、`processing_generation` だけ |
| `jobs/relay_outbox_events.py` | `redis.enqueue_job(job_name, *job_args, _job_id=f"outbox:{event.id}")`。**引数に、ID が無い**。失敗のログ(`log_outbox_enqueue_failure`)にも、ID が無い |
| `jobs/process_capture_job.py`、`jobs/generate_digest_report_job.py` | `process_capture_job(ctx, capture_id, processing_generation)`、`generate_digest_report_job(ctx, report_id)`。ログは、`job_name=` を呼び出しごとに、明示して渡す |
| `jobs/run_daily_digest.py`、`jobs/recover_stalled_work.py`、`jobs/relay_outbox_events.py`(cron の 3 つ) | 実行のまとまりを表す ID が、無い。`recover_stalled_work` は、止まった Capture と digest の outbox を、**新しく**足す |
| `apps/api/src/misura/core/logging.py` | `merge_contextvars` が並んでいるので、`bind_contextvars` した値は、ログに付く(3 で作った) |
| `supabase/migrations/` | 最新は `20261224132134_row_level_security.sql`。`app.outbox_events` には、RLS の policy(`outbox_events_owner`)があり、worker のロールは、RLS を迂回する |

### 1-3. 問題の整理

1. **worker のログから、利用者の報告に辿れない。** job の中のログに、`requestId` が無い。確かめ方: `job_attempt_failed` などの行を見ると、`jobName` と、呼び出しが渡した項目しか無い。
2. **outbox が、ID を持たない。** HTTP のリクエストと、job の間を、つなぐものが無い(Redis の job の引数にも、無い)。
3. **定期バッチの実行を、まとめて引けない。** `run_daily_digest` の 1 回の実行で作った複数の行と、それに続く複数の job を、1 つの ID で引けない。
4. **relay の失敗のログに、元の ID が無い。** `log_outbox_enqueue_failure` は、`outbox_id`、`aggregate_id` を出すが、元の HTTP リクエストの ID を、出さない。
5. **`job_name` を、ログごとに、手で渡している。** 新しいログを足すたびに、書き忘れうる。contextvars に入れれば、job の中の全てのログに付く(3 の `requestId` と同じ考え方)。
6. **再試行(arq の `Retry`)で、ID が保たれるか、未確認。** 保たれなければ、2 回目の試行のログが、別の ID になる(9 の実験 1 で、arq のコードから確かめる)。

## 2. 技術の説明

### 2-1. ID が、どこで生まれ、どこを通るか

4 つの種類の ID を、区別する。

| 名前 | 生まれる場所 | 範囲 | 例 |
| --- | --- | --- | --- |
| `requestId` | api の `request_context`(3) | **1 つの HTTP リクエスト** | 利用者が報告する ID。応答の `X-Request-ID` |
| `traceId` | HTTP: api の `request_context`(3)。定期バッチ: **cron の 1 回の実行の始め**(このガイド) | **1 つの操作**。api、worker、外部 API をまたぐ | 1 つの Capture の、受け付けから処理まで |
| `jobName` | job の始め(このガイド) | job の種類 | `process_capture_job` |
| `outbox_id`(job の id は `outbox:<id>`) | 既存 | 1 つの依頼 | 重複の防止。relay の失敗のログに、`outboxId` が出る |

HTTP から始まる流れと、定期バッチから始まる流れを、並べる。

```text
HTTP 起因
  Browser ──▶ api  (requestId=R, traceId=T)
                │  Capture と outbox を保存  ── outbox(request_id=R, trace_id=T)
                ▼
            worker: relay が outbox を読む ──▶ arq job (kwargs: request_id=R, trace_id=T)
                                                  ▼
                                      job のログ  requestId=R, traceId=T, jobName=process_capture_job

定期バッチ起因
  cron の実行(始めに traceId=T2 を作る)
        │  run_daily_digest が、行と outbox を保存 ── outbox(request_id=NULL, trace_id=T2)
        ▼
  relay ──▶ arq job (request_id=None, trace_id=T2) ──▶ job のログ  traceId=T2(requestId は無い)
```

- **なぜ、`requestId` だけでなく、`traceId` も要るのか。** HTTP 起因の job は、`requestId` だけでも辿れる。だが、定期バッチには、HTTP のリクエストが無い。**`traceId` を、定期バッチの実行ごとに作れば、両方の流れを、同じ名前(`traceId`)で引ける**。また、1 つの機能が、複数のリクエストにまたがるとき(Web の画面が、作成と、polling と、retry を呼ぶ)、`traceId` を共通にすれば、1 つの操作として、まとめて引ける(今は、web が `traceparent` を送らないので、リクエストごとに別の `traceId` になる。それでも、api から worker への伝播は、これで足りる)。
- **`runId` は、作らない。** 定期バッチの「実行」を表す ID は、`traceId` で足りる。同じ意味の ID が 2 つあると、どちらで引くか迷う。
- **`requestId` が、無いことがある。** 定期バッチ起因の job には、HTTP のリクエストが無い。ログに `requestId` を出さない(`null` も出さない)。

### 2-2. arq の job の引数(`*args` と `**kwargs`)

- `redis.enqueue_job(function_name, *args, **kwargs)`。`_job_id`、`_queue_name`、`_defer_by` のように、**`_` で始まる名前は、arq の予約**。それ以外の名前の kwargs は、job の関数に、そのまま渡る(`function(ctx, *args, **kwargs)`)。
- 今の呼び出しは、`enqueue_job(name, aggregate_id, generation, _job_id=...)`。ここに `request_id=...`、`trace_id=...` を足しても、予約の名前とは、ぶつからない。
- **job の関数は、`*, request_id: str | None = None, trace_id: str | None = None` で受ける**。既定値が `None` なので、**この変更の前に、Redis に積まれた job(kwargs が無い)も、そのまま動く**。
- 再試行(`raise Retry(defer=...)`)では、arq は、job を消さず、**保存した job の引数のまま**、もう一度予定に入れる(arq のコードを読んで確認した。実行での確認は、まだ。9 の実験 1)。2 回目の試行も、同じ ID を持つはず。

### 2-3. job の中で、contextvars を使う

- 3 では、api のミドルウェアが、`bind_contextvars(request_id=..., trace_id=...)` して、終わりに `clear_contextvars()` した。**job でも、同じことをする**。job の始めに `bind_contextvars(job_name=..., request_id=..., trace_id=...)`、終わりに(例外でも)`clear_contextvars()`。
- arq は、job ごとに、**別の asyncio の task** で動かす。task の contextvars は、**作った時点の値の写し**で、子の task の変更は、親に戻らない(実験で確かめた。9 の実験 2)。それでも、`clear` は行う(将来、同じ task で、続けて動かす実装に変わっても、前の値が残らないように)。
- **ログの呼び出しが、`job_name=...` を、明示して渡している場合は、明示した値が、contextvars の値に勝つ**(実験で確かめた。9 の実験 2)。そのため、既存のログの呼び出しは、**消さなくても、壊れない**。

### 2-4. DB に、ID を保存する

- 型は、どちらも `text`。`request_id` は、`[A-Za-z0-9._-]{1,64}`(3 の検証済み)。`trace_id` は、32 桁の小文字の 16 進(3 で作る)。`uuid` 型にしないのは、`request_id` が、UUID とは限らないため(クライアントが、検証を通る任意の文字列を送れる)。
- **`request_id` は NULL 可、`trace_id` は NOT NULL。** `request_id` は、HTTP のリクエストが無い、定期バッチ起因の行で、無い。`trace_id` は、HTTP でも、定期バッチでも、必ずある(api は、`request_context` が必ず作り、cron は、実行の始めに作る)。**どの行も、`trace_id` で辿れる**、という性質を、DB が守る。
- **文脈が無い書き込みは、その行が、新しい trace の始まりになる。** アプリは、bind された `trace_id` が無ければ、`new_trace_id()` で作る(3-1 の mixin)。アプリを通さない書き込み(SQL を直接流す)は、DB の既定値(`replace(gen_random_uuid()::text, '-', '')`、32 桁の小文字の 16 進)が作る。
- **既存の行は、列を足すときに、行ごとに別の値が入る**(既定値が、行ごとに評価される)。元の ID は、もう分からないので、意味のある値ではない。ただ、NOT NULL を守るために要る。
- **安全な変更。** 行ごとに違う既定値なので、列の追加で、表を書き換える。outbox は小さい表で、短い排他ロックで済む。RLS の policy は、行の持ち主(`user_id`)だけを見るので、変えない。権限は、表に対して付いているので、列の追加で、変えなくてよい(`misura_worker` と `misura_runtime` に付与済み)。
- 検査の制約を付ける: `char_length(request_id) between 1 and 64`、`trace_id ~ '^[0-9a-f]{32}$'`(`request_id` の NULL は通る)。アプリが、検証して入れるが、**DB も、守る**(後から、別の経路で書いても、形が崩れない)。

## 3. 設計

### 3-1. 方針

**全体。**

1. `app.outbox_events` に、`request_id text`(NULL 可)、`trace_id text`(NOT NULL、既定値あり)を足す(migration)。
2. **outbox の行は、INSERT のときに、その時点の contextvars から、`request_id` と `trace_id` を、列の既定値として受け取る**。repository の 6 か所は、変えない。HTTP の経路では、`request_context` が bind した値。cron の経路では、`job_context` が bind した値。既定値の仕組みは、`CorrelationMixin`(下の表)。
3. relay は、読んだ行の `request_id` と `trace_id` を、`enqueue_job` の kwargs で、job に渡す。
4. job の関数は、kwargs を受け取り、`job_context` で、`job_name`、`request_id`、`trace_id` を bind する。
5. cron の 3 つの関数(relay、`run_daily_digest`、`recover_stalled_work`)も、`job_context` の中で動く。**`trace_id` は、実行の始めに、新しく作る**。

**部品。**

| 部品 | 置き場所 | 内容 |
| --- | --- | --- |
| `Correlation`、`bind_correlation()`、`current_correlation()`、`new_trace_id()` | `core/correlation.py`(新) | **書く側と読む側を、1 つの module に置く。** contextvars の名前(`"request_id"`、`"trace_id"` の文字列)を、この module の中に閉じ込める。`Correlation` は、`request_id: str \| None` と `trace_id: str \| None` を持つ、凍結した dataclass。`bind_correlation(request_id, trace_id)` は、`None` でない値だけを `bind_contextvars` する。`current_correlation()` は、`get_contextvars()` から、2 つを読む(無ければ `None`)。`new_trace_id()` は、`uuid4().hex`。3 の `request_context` と、`job_context` は、`bind_contextvars` の代わりに、`bind_correlation` を呼ぶ |
| `CorrelationMixin` | `db/correlation.py`(新) | `request_id` と `trace_id` の 2 つの列を持つ、モデルの mixin。**各列の `default=` に、`current_correlation()` を読む関数を置く**(INSERT のときに、SQLAlchemy が呼ぶ。`processing_generation` の `default=1` と同じ仕組み)。`OutboxModel(CorrelationMixin, Base)` にする。**4b の `ai_usage_events` など、ID で引きたい次の表も、同じ mixin で足りる** |
| `job_context(job_name, *, request_id, trace_id)` | `jobs/job_logging.py` | `contextmanager`。`trace_id` が `None` なら、`new_trace_id()` で作る。`clear_contextvars()` し、`bind_contextvars(job_name=...)` と `bind_correlation(request_id, trace_id)`(`None` の `request_id` は bind しない)。`finally` で `clear_contextvars()` |
| `OutboxEvent.request_id`、`OutboxEvent.trace_id` | `modules/outbox/types.py` | relay が読む項目に足す(`request_id: str \| None`、`trace_id: str`)。`_to_outbox_event` で、詰める |

**outbox の行を足す 6 か所は、変えない。** `OutboxModel(...)` に、ID を渡さなくても、INSERT のときに、既定値が入る。

```python
class CorrelationMixin:
    request_id: Mapped[str | None] = mapped_column(default=lambda: current_correlation().request_id)
    trace_id: Mapped[str] = mapped_column(
        default=lambda: current_correlation().trace_id or new_trace_id()
    )
```

- repository は、リクエストの文脈を知らない(責務は、DB への書き込みのまま)。依存は、`CorrelationMixin` の 1 か所に集まる。
- 明示して渡した値は、既定値に勝つ(必要なら、引数で渡す形に、後から変えられる)。**`None` を明示して渡しても、既定値が入る**(ORM は、`None` を「未設定」と同じに扱う。9 の実験 2)。`request_id` を NULL にしたいときは、bind しなければよい。`trace_id` は、bind が無ければ、新しい値が入る(NULL にはならない)。

**relay。**

```python
await redis.enqueue_job(
    job_name,
    *job_args,
    request_id=event.request_id,
    trace_id=event.trace_id,
    _job_id=f"outbox:{event.id}",
)
```

失敗のログ(`log_outbox_enqueue_failure`)にも、`request_id` と `trace_id` を、引数で足す。**relay の cron の実行の `trace_id` ではなく、行の `trace_id` を出す**(元の操作から、辿るため)。引数で、明示して渡すので、contextvars の値に、勝つ(2-3)。

**job の関数。**

```python
async def process_capture_job(
    ctx, capture_id, processing_generation, *, request_id: str | None = None, trace_id: str | None = None
) -> None:
    with job_context(PROCESS_CAPTURE_JOB_NAME, request_id=request_id, trace_id=trace_id):
        ...  # 今の本体
```

`generate_digest_report_job` も、同じ。cron の 3 つは、kwargs を受けず、`with job_context(NAME, request_id=None, trace_id=None):` で、本体を包む(`trace_id` は、新しく作られる)。

**どこで、新しい `trace_id` が、作られるか(まとめ)。**

| 経路 | `request_id` | `trace_id` |
| --- | --- | --- |
| api → outbox → job(Capture の作成と再実行、digest の再実行) | api のリクエストの値 | api のリクエストの値(`traceparent` が、有効なら、その値) |
| `run_daily_digest` → outbox → job | なし(`NULL`) | **その実行の始めに作った値**。1 回の実行で作った全ての行と job が、同じ値 |
| `recover_stalled_work` → outbox → job | なし(`NULL`) | **その実行の始めに作った値**。元の Capture のリクエストの ID は、辿れない(3-2 の案 D) |
| relay、`run_daily_digest`、`recover_stalled_work` 自身のログ | なし | その実行の値 |

### 3-2. 検討した案

| 案 | 内容 | 採否と理由 |
| --- | --- | --- |
| A'(採用) | **モデルの mixin の列の既定値**が、INSERT のときに、`current_correlation()` で contextvars から ID を読む | repository の 6 か所も、service も、router も、変えない。repository の責務(DB への書き込み)に、リクエストの文脈が混ざらない。依存は、mixin の 1 か所。次の表(4b)にも、使い回せる。`created_at` の `server_default=func.now()` と同じ、「行に付く監査用の値」 |
| A(最初の案) | 6 か所の repository が、それぞれ `current_correlation()` を読む | 依存が 6 か所に散り、repository が、リクエストの文脈を知る。A' の方が、依存が少ない |
| B | router から service、repository まで、`correlation` を引数で渡す | 流れが、明示で、型で気づける。一般的な形。だが、6 か所の署名と、service の署名と、既存のテストの fake が、広く変わる。ID は、業務の判断に使わないので、引数に混ぜると、層が、運用の関心事で汚れる。**A' でも、引数で明示すれば、既定値に勝つので、B に後から移れる** |
| C | DB 側に任せる。`set_config('app.trace_id', ...)` を、セッションに設定し、列の `default` が `current_setting` を読む | アプリのコードは、増えない。RLS の `set_config`(43)と同じ形。だが、動きが、DB の中に隠れる。**単体テストで確かめられない**(fake の repository では、動かない)。cron の経路でも、`set_config` が要る |
| D | Capture と digest の行にも、ID を保存する(回復のとき、元の ID を、引き継げる) | 列が増える。「どの ID を、何のために持つか」(作成時か、最新の依頼か)が、曖昧になる。今回の目的(ログを辿る)には、outbox だけで足りる。必要になったら、別の作業で足す |
| E | job の `_job_id` に、ID を埋め込む | `_job_id` は、重複の防止に使っている(`outbox:<id>`)。意味を混ぜると、重複の判定が、壊れうる |
| F | outbox に、JSON の列(`context`)を 1 つ足す | 項目が増えるたびに、migration が要らない。だが、形が決まらず、検査の制約を付けにくい。今は、項目が 2 つで、列で足りる |
| H | `trace_id` も、NULL 可にする(最初の案) | 文脈が無い書き込みが、黙って NULL になり、その行の job は、元の操作から辿れない。relay と job に、「ID が無い」場合の分岐が残る。NOT NULL にして、文脈が無いときは、新しい trace を作る方が、どの行も辿れて、型も簡単(`trace_id: str`)。代わりに、「文脈の bind を忘れた」ことは、NULL では、見えなくなる(新しい trace の行として、現れる) |
| G | `runId` を、定期バッチの実行ごとに作る(38 の元の案) | HTTP 起因の `traceId` と、別の名前になる。ログを引くとき、どちらを使うか迷う。`traceId` で統一する |

### 3-3. 振る舞いの変化

- **利用者に見える変化は、無い。** OpenAPI も、変わらない。
- **ログに、`requestId`、`traceId`、`jobName` が、job の全てのログに付く。** `request_context` が、api のログに付けているのと、同じ形。
- **定期バッチの cron は、実行のたびに、`trace_id` を作る。** relay は、5 秒ごとなので、1 日に約 17,000 個。作るのは `uuid4().hex` の 1 つで、負荷は無視できる。ログは、失敗したときと、回復したときだけなので、行は増えない。
- **DB に、列が 2 つ増える。** 行あたり、最大でも 100 バイト程度(`request_id` は 64 文字まで、`trace_id` は 32 文字)。行数は、Capture と digest の数に比例するので、影響は小さい。
- **outbox の行は、必ず `trace_id` を持つ。** 既存の行には、migration が、行ごとに別の値を入れる(元の ID は、もう分からない)。**この変更の前に、Redis に積まれた job**(kwargs が無い)は、そのまま動き、job の始めに、新しい `trace_id` が作られる。つまり、**job のログには、必ず `traceId` が付く**。
- **デプロイの順番(デプロイを再開したときのため)。** migration を、先に流す(列が、先に要る)。その後に、api と worker を更新する。**relay と job の関数は、同じ worker のプロセスにある**ので、通常は、同時に入れ替わる。入れ替えの間に、**旧い worker が、新しい relay の job(kwargs 付き)を受け取ると、`TypeError` で失敗する**。worker は 1 つで、入れ替えが短く、失敗した job は再試行されるので、許容できる。デプロイが決まったら、再確認する(未確認)。
- **未確認:** `recover_stalled_work` が、元の ID を失うことの、運用への影響(3-2 の案 D)。

## 4. 作業

### 4-1. 手順

1. **ブランチ:** `feat/correlation-id`(作成済み)。
2. **RED のテスト(私が書いた):** 4-2 のとおり。
3. **migration(あなた):** `supabase/migrations/<日時>_outbox_correlation_ids.sql`。`alter table app.outbox_events add column request_id text, add column trace_id text not null default replace(gen_random_uuid()::text, '-', '')` と、2-4 の検査の制約(`ck_outbox_events__request_id`、`ck_outbox_events__trace_id`)。権限と RLS は、変えない。確かめ: `bash scripts/verify_migration.sh`(Docker が要る。CI と同じ)。ローカルの DB への適用は、`supabase migration up`(使えなければ、[43](./43-guide-row-level-security.md) の 4-3 のとおり、`docker exec -i supabase_db_misura psql -U postgres < <ファイル>`)。`supabase db reset` は、使わない。
4. **共通の部品(あなた):** `core/correlation.py` に `Correlation`、`bind_correlation()`、`current_correlation()`、`new_trace_id()`。`api/main.py` の `request_context` は、`bind_contextvars(request_id=..., trace_id=...)` を `bind_correlation(...)` に、`uuid4().hex` を `new_trace_id()` に替える(動きは変わらない)。確かめ: `tests/test_correlation.py` と、既存の `test_request_logging.py`。
5. **mixin と、outbox の型(あなた):** `db/correlation.py` に `CorrelationMixin`。`OutboxModel` を `OutboxModel(CorrelationMixin, Base)` にする。`OutboxEvent` に `request_id` と `trace_id` を足し、`_to_outbox_event` で詰める。確かめ: 4-2 の、mixin の統合テスト。
6. **outbox を足す 6 か所:** **変えない。** 4-2 の統合テストで、6 つの経路すべてで、ID が入ることを確かめる。
7. **relay(あなた):** `enqueue_job` に、kwargs を足す。`log_outbox_enqueue_failure` に、2 つの引数。確かめ: `tests/test_relay_outbox_events.py`。
8. **job の文脈(あなた):** `jobs/job_logging.py` に `job_context`。`process_capture_job` と `generate_digest_report_job` に、kwargs と `with job_context(...)`。cron の 3 つも、`with job_context(...)` で包む。確かめ: `tests/test_job_context.py` と、既存の job のテスト。
9. **ローカルで確かめる(あなたと私):** api と worker を起動し、`curl -X POST /api/v1/captures`(`x-request-id: abc`)で、Capture を作る。worker のログに、`requestId: abc`、`jobName: process_capture_job`、api と同じ `traceId`。`recover_stalled_work` と `run_daily_digest` の行に、`traceId` が付き、`requestId` が出ない。
10. **文書:** 38 の 4-10 と 3b の行の `runId` を、`traceId` に直す。11 の表。15(テーブル仕様)の `app.outbox_events` に、2 つの列を足す。45 の 10 の「3b への引き継ぎ」に、実装済みの印を付ける。

### 4-2. テスト(書いた。2026-12-26)

新しい単体テスト 31 件(4 ファイル)と、追従と追加の 6 件(`test_relay_outbox_events.py`)、統合テスト 13 件、SQL の検証 1 ファイル。

| ファイル | テスト | 確かめること |
| --- | --- | --- |
| `tests/test_correlation.py`(8 件) | `current_correlation` と `bind_correlation` | bind していなければ、両方 `None`。bind した値を読める。`None` は bind しない(項目ごと出ない)。bind した値が、全てのログに付く。`Correlation` は変更できない。`new_trace_id` は、32 桁の小文字の 16 進で、毎回違う。**api のリクエストの中で、`request_context` が bind した値を、`current_correlation()` で読める** |
| `tests/test_job_context.py`(9 件) | `job_context` | 中のログに、`jobName`、`traceId`、`requestId` が付く。`trace_id=None` なら、新しい 32 桁。実行ごとに別の値。`request_id=None` なら、`requestId` が出ない。中で読める。抜けたら空。例外でも空。前の job の値が、入ってこない。`job_name=` の明示が勝つ |
| `tests/test_job_correlation.py`(10 件) | `process_capture_job`、`generate_digest_report_job` | 渡した ID が、実行の間だけ、ログと contextvars にある。kwargs が無い古い job も動き、`traceId` が付く(`requestId` は出ない)。定期バッチ起因(`request_id=None`)は、`traceId` だけ。再試行になる失敗と、最終試行の失敗の、どちらのログにも ID が付き、後始末(`release_for_retry`、`mark_processing_failed`)も、同じ ID の中で動く。成功でも失敗でも、終わったら空。前の job の値が、次の job に残らない |
| `tests/test_cron_correlation.py`(4 件) | `recover_stalled_work`、`run_daily_digest`、relay | 実行ごとに、新しい `trace_id`(`request_id` は無し)。1 回の実行の中では、2 つの回復が、同じ値。実行が違えば、別の値。失敗しても、空に戻る。relay は、自身の実行には新しい `trace_id` を使い、job には、行に保存された、元の ID を渡す |
| `tests/test_relay_outbox_events.py`(追従 4 件、追加 2 件) | relay | `enqueue_job` の kwargs に、`request_id` と `trace_id` が入る。`request_id` を持たない行(定期バッチ起因)は `None`。enqueue の失敗のログに、行の ID が出る |
| `tests/integration/test_outbox_correlation.py`(13 件) | `CorrelationMixin`、outbox の 6 つの経路 | bind していれば、Capture の作成、再実行、止まった Capture の回復、digest の再実行、止まった digest の再予約で、outbox の行に ID が入る。bind していなければ、`request_id` は NULL で、`trace_id` は新しい 32 桁。trace_id だけ bind すれば、request_id は NULL。明示した値は、既定値に勝つ。DB が、形の違う値(65 文字、空文字、大文字の trace_id、短い、16 進でない)を拒否する。SQL を直接流して、`trace_id` を省けば、DB の既定値が入り、NULL は拒否される |
| `supabase/tests/outbox_correlation.verify.sql` | migration | 2 つの列がある(`text`。`request_id` は NULL 可、`trace_id` は NOT NULL)。RLS の有効、`outbox_events_owner` の policy、`misura_worker` の書き込み権限、`anon` と `authenticated` の拒否が、変わっていない。形の合う値は通る。`trace_id` を省くと、32 桁の既定値が入り、NULL は拒否される。形の合わない値は、検査の制約が拒否する |

**流し方。**

- 単体(`apps/api` で): `uv run --project . pytest tests/test_correlation.py tests/test_job_context.py tests/test_job_correlation.py tests/test_cron_correlation.py tests/test_relay_outbox_events.py`
- 統合: `set -a; source .env.local; set +a; uv run --project . pytest tests/integration/test_outbox_correlation.py -m integration -rs`(**migration を、ローカルの DB に流した後**。流す前は、列が無いので、すべて失敗する)
- SQL: `bash scripts/verify_migration.sh`(Docker が要る。CI と同じ)

**今の状態(RED)。** 4 つの新しいファイルは、`misura.core.correlation` が無いので、collect のときに error。`test_relay_outbox_events.py` は、`OutboxEvent` に `request_id` と `trace_id` が無いので、6 件が失敗(`TypeError`)。ほかの既存のテストは、すべて通る。統合テストと SQL の検証は、migration が無いので、失敗する(SQL は、ローカルの DB で、`request_id` と `trace_id` の列が無いことを、確認した)。

**統合テストの対象外。** api の `POST /api/v1/captures` から、outbox の行までの通しのテストは、書いていない(認証と、利用者ごとの session が要り、重い)。経路は、2 つのテストで繋がっている。`test_correlation.py` が、リクエストの中で、`current_correlation()` が ID を読めることを確かめ、`test_outbox_correlation.py` が、読んだ ID が、行に入ることを確かめる。通しの確認は、4-1 の 9(手で確かめる)。

### 4-3. 影響を受ける既存のテスト

- `test_relay_outbox_events.py`: **書き直した**(4-2)。`_event` が、`request_id` と `trace_id` を持つ `OutboxEvent` を作り、`enqueue_job` の期待が、`{"request_id": ..., "trace_id": ..., "_job_id": ...}` になった。
- `test_process_capture_job.py`、`test_generate_digest_report_job.py`: 変えない。job の呼び出しは、kwargs が任意なので、通る(試作で確認)。
- `test_recover_stalled_work.py`、`test_run_daily_digest.py`、`test_digest_schedule.py`: 変えない。repository の fake の呼び出しは、案 A' で、変わらない(試作で確認)。
- 統合テストの `test_capture_repository.py`、`test_digest_repository.py`: 変えない(`CorrelationMixin` の既定値が入るだけ。文脈が無くても、`trace_id` は作られる)。試作で、65 件が通った。
- `test_request_logging.py`: 変えない。`request_context` を `bind_correlation` に替えても、動きは同じ。

## 5. 完了の条件

- [x] 新しいテストが通る(4-2)。追従のテスト(4-3)も通る
- [x] 既存のテストが、すべて通る(`uv run --project . pytest --ignore=tests/integration`)
- [x] CI と同じコマンドが通る: `uv run --project apps/api ruff check --no-cache apps/api/src apps/api/tests scripts`、`ruff format --no-cache --check`、`uv run --project . ty check --project . src`(`apps/api` で)
- [x] 統合テスト(`-m integration`)が通る
- [x] `bash scripts/verify_migration.sh` が通る(新しい検証を含む)
- [x] `just openapi` を流しても、差分が出ない
- [x] ローカルで、Capture を作ると、api の `request_completed` と、worker の job のログが、同じ `requestId` と `traceId` で並ぶ(4-1 の 9)
- [x] `recover_stalled_work` と `run_daily_digest` のログに、実行ごとの `traceId` が付く
- [x] 38 の `runId` を、`traceId` に直した。11、15、45 を直した
- [ ] **未確認のまま、記録する:** 旧い worker と新しい relay の、入れ替えの間の失敗(3-3)。`recover_stalled_work` が、元の ID を失うことの影響

## 6. つまずいたときの症状

| 症状 | 考えられる原因 | 対処 |
| --- | --- | --- |
| job が、`TypeError: ... got an unexpected keyword argument 'request_id'` で失敗する | job の関数が、kwargs を受けていない。または、旧い worker が動いている | 関数に `*, request_id=None, trace_id=None` を足す。worker を、再起動する(`--reload` は、無い) |
| outbox の行の `request_id` が、いつも NULL | `request_context` が bind する前に、書き込んでいる。cron の経路で、`job_context` に包んでいない。または、`OutboxModel` に `CorrelationMixin` が付いていない | 呼び出しの順を見る。モデルの継承を見る(4-1 の 5、8) |
| `OutboxModel` の `request_id` を、`None` にしたいのに、値が入る | `None` を明示して渡しても、既定値が入る(ORM は、`None` を未設定と同じに扱う) | bind しない。または、その行だけ、別の経路で書く |
| job のログに、`requestId` が出ない | 定期バッチ起因(正しい)。または、relay が kwargs を渡していない | `outbox_events` の行の `request_id` を見る |
| job のログの `traceId` が、api のログと違う | relay が、行の `trace_id` ではなく、relay の実行の `trace_id` を渡している | `event.trace_id` を渡す(3-1) |
| 別の job のログに、前の job の `requestId` が付く | `finally` の `clear_contextvars()` が無い | `job_context` の `finally` を確かめる |
| ログに、`requestId` が `null` で出る | `None` を、そのまま bind している | `None` のときは、bind しない(3-1 の `job_context`) |
| migration で、`check constraint ... violated by some row` | 既存の行の `trace_id` が、32 桁の小文字の 16 進でない | 既定値の式を見る。`replace(gen_random_uuid()::text, '-', '')` は、32 桁の小文字の 16 進になる |
| INSERT が、`null value in column "trace_id" violates not-null constraint` で失敗する | `trace_id` に、NULL を明示して渡した(SQL を直接流した)。または、migration の前の DB に、新しいアプリを動かした | 省けば、DB の既定値が入る。migration を、先に流す(3-3 のデプロイの順番) |

## 7. 用語集

- **correlation ID:** 1 つの操作に関わるログを、まとめて引くための ID(`requestId`、`traceId`)。
- **`requestId`:** 1 つの HTTP リクエストの ID。
- **`traceId`:** 1 つの操作の ID。HTTP、job、定期バッチで、共通の名前。
- **outbox:** job の依頼を、行として DB に保存し、後から配送する仕組み。業務の行と同じ transaction で書く。
- **relay:** outbox の行を、arq の job として投入する cron。
- **`job_context`:** job の始めに、`jobName` と ID を contextvars に入れ、終わりに片付ける部品(このガイドで作る)。
- **kwargs:** 名前付きの引数。arq は、`_` で始まる名前を、自分用に予約している。

## 8. 参考

- [38](./38-production-infrastructure.md)(4-10 の correlation ID)、[45](./45-guide-structured-logs.md)(`requestId` と `traceId`、contextvars、`request_context`)、[43](./43-guide-row-level-security.md)(migration の確かめ方)、[42](./42-guide-short-capture-transactions.md)(outbox、relay、job の流れ)、[15](./15-table-catalog.md)(`app.outbox_events`)。
- arq の `enqueue_job` と `Retry`。structlog の `contextvars`。

## 9. 実験の記録(2026-12-26)

環境: Python 3.14、structlog 26.1、arq(`apps/api/.venv` の版)。

**実験 1(arq のコードを読んだ。実行はしていない)。**

- `Worker.run_job` は、job ごとに `loop.create_task` で動く。関数の呼び出しも、別の task(`create_task(function.coroutine(ctx, *args, **kwargs))`)。
- `Retry` を受けた job は、保存された引数のまま、再び予定に入る(`self.retry_jobs and isinstance(e, Retry)` の分岐)。**未確認だった:** 実際に Redis を使った、再試行の後の kwargs の値。**実装後に、実際の worker で確かめた(10。2 回目の試行にも、同じ ID が付いた)。**

**実験 2(使い捨てのスクリプト)。**

| 確かめたこと | 結果 |
| --- | --- |
| `structlog.contextvars.get_contextvars()` | `bind_contextvars` した値の dict を返す(`{'job_name': 'a', 'trace_id': 'T'}`) |
| ログの呼び出しが、`job_name=` を明示したとき | 明示した値が、contextvars の値に勝つ(出力は `explicit`) |
| 子の task の中の `bind_contextvars` は、親に戻るか | 戻らない(親は `{'trace_id': 'PARENT'}` のまま) |

**実験 3(使い捨てのモデル。sqlite のメモリ)。** `CorrelationMixin` の形(2 つの列と、`default=` の呼び出し可能な関数)を、2 つのモデルに継承させた。

| 確かめたこと | 結果 |
| --- | --- |
| bind していないときに INSERT | 両方 NULL |
| bind したあとに INSERT(`add` と `flush`) | `request_id` と `trace_id` が入る。2 つのモデルに、同じ mixin で入る |
| 引数で明示した値 | 既定値に勝つ(`request_id="explicit"` のとき、`trace_id` だけ、既定値) |
| `request_id=None` を明示して渡す | **既定値が入る**(ORM は、`None` を未設定と同じに扱う) |

**実験 4(使い捨ての試作の実装)。** 別の作業ツリーに、`core/correlation.py`、`db/correlation.py`(mixin)、`OutboxModel` と `OutboxEvent` の変更、relay、job の 4 つの関数と cron の 3 つの `job_context`、`request_context` の `bind_correlation` を書いて、4-2 のテストを流した。**試作は、リポジトリに入れていない。作業ツリーは、消した。**

- 単体テスト: 新しい 31 件と、`test_relay_outbox_events.py` の 6 件が、すべて通った。既存の単体テストも、すべて通った(ruff と ty も通った)。
- 統合テスト: ローカルの Supabase の Postgres に、**使い捨てのデータベース**(本物のスキーマの写しに、migration の列と制約を足したもの)を作って流した。新しい 13 件が通り、既存の `test_capture_repository.py` と `test_digest_repository.py`(65 件)も通った。確認のあと、データベースは削除した(開発用の DB は、変えていない)。**`test_rls_isolation.py` は、api と worker のロールの URL(本物のデータベース)に接続するので、この確認の対象外。**
- SQL の検証: ローカルの DB で、1 つの transaction の中に、migration の案(列と制約)を流して、`outbox_correlation.verify.sql` を流した。通った。そのあと rollback して、DB は、変えていない。
- **`trace_id` を NOT NULL に変えた後(同じ日)も、同じ確認をやり直した。** migration の案は `trace_id text not null default replace(gen_random_uuid()::text, '-', '')`。単体テストは、すべて通った(ruff と ty も)。統合テストは、新しい 13 件と、既存の 65 件が通った。SQL の検証も通った。
- 試作は、**テストが満たせることの確認**で、設計の良し悪しの確認ではない。実装は、あなたが書く。
- PostgreSQL(asyncpg)の非同期の session で、`CorrelationMixin` の既定値が、期待どおりに入ることも、この統合テストで確かめられた。

**未確認:**

- 実際の worker での、kwargs 付きの job の動き(**実装後に確かめた。10**)。
- 旧い worker が、kwargs 付きの job を受け取ったときの、失敗の様子(3-3)。

## 10. 実装の結果(2026-12-26)

**できたこと。** 設計どおりに、実装した(案 A')。

- **DB:** `app.outbox_events` に `request_id`(NULL 可)と `trace_id`(NOT NULL、既定は `replace(gen_random_uuid()::text, '-', '')`)、検査の制約 2 つ(`^[A-Za-z0-9._-]{1,64}$`、`^[a-f0-9]{32}$`)。migration は `20261226042651_outbox_correlation_ids.sql`。権限と RLS は、変えていない。
- **`core/correlation.py`:** `Correlation`、`bind_correlation(*, request_id: str | None, trace_id: str)`、`current_correlation()`、`new_trace_id()`。`current_correlation()` は、読むだけで、bind も補完もしない。
- **`db/correlation.py`:** `CorrelationMixin`。`OutboxModel(CorrelationMixin, Base)`。outbox を足す 6 か所の repository は、変えていない。
- **relay:** `enqueue_job` に `request_id` と `trace_id` を渡す。`log_outbox_enqueue_failure` にも渡す。
- **job:** `job_context(job_name, *, request_id, trace_id)`(`jobs/job_logging.py`)。`process_capture_job` と `generate_digest_report_job` は、kwargs を受けて、`with job_context(...)` で包む。cron の 3 つ(`relay_outbox_events`、`run_daily_digest`、`recover_stalled_work`)は、`request_id=None, trace_id=None` で包み、実行ごとに新しい trace id を使う。`names.py` に `RELAY_OUTBOX_EVENTS_JOB_NAME` を足した。

**ガイドから変えた点。**

- `bind_correlation` の `trace_id` は、`str`(`None` を受けない)。呼び出し元(`job_context` と、api の `request_context`)が、必ず値を渡すため。`Correlation.trace_id` は、「bind されていない」を読むために、`str | None` のまま。
- `request_context`(api)は、`new_trace_id()` に替えた。`bind_contextvars` は、そのまま残した(`bind_correlation` への置き換えは、しなかった。動きは同じ)。

**確認したこと。**

| 確認 | 結果 |
| --- | --- |
| ruff の check と format、ty | 通る |
| 単体テスト(`--ignore=tests/integration`) | すべて通る |
| 統合テスト(`-m integration`) | 通る(5 件の skip は、プーラーの URL 未設定) |
| `bash scripts/verify_migration.sh`(新しい検証を含む) | 通る |
| `scripts/export_openapi.py` | 差分なし |
| **実機(api と worker を起動)** | api に `x-request-id: local-check-0001` と `traceparent` を付けて Capture を作ると、`outbox_events` の行に同じ値が入った。relay が job に渡し、`process_capture_job` が、worker のロールで成功した。embedder をわざと失敗させると、`job_attempt_failed` に、`jobName`、`requestId`、`traceId` が付き、**再試行の 2 回目(`attempt: 2`)にも、同じ値が付いた** |

実機の確認は、AI のキーを空にして(fake の AI)、認証だけを差し替えた api で行った(スクリプトは、リポジトリに入れていない)。外部への通信はない。確認のあと、ローカルの DB と Redis の、テスト用のデータは消した。

**実装の途中で、見つけたこと。**

- `process_capture_job` を `with` で包むときに、最終試行の `raise` が、`except` の外に出て、成功した job でも `RuntimeError: No active exception to reraise` になった。単体テストの 6 件の失敗で気づいた。`except` の中に戻した。
- RED のテストの 5 ファイルで、`ruff` の `I001`(import の並び)が、通っていなかった。直した。

**未確認のまま。**

- 旧い worker が、kwargs 付きの job を受け取ったときの、失敗の様子(3-3)。デプロイを始めるときに確かめる。
- Render と Vercel での、ログの検索。
- 成功した job は、ログを出さない。そのため、worker のログだけでは、成功した job の ID が見えない(`outbox_events` と arq の結果で見る)。成功のログが要るかは、運用で必要になってから決める。
- `recover_stalled_work` は、元のリクエストの ID を失う(新しい trace id になる)。影響は、運用で見てから判断する。
- web から `traceparent` を送る部分と、CORS の `allow_headers` への `traceparent` の追加(web の作業で行う)。
