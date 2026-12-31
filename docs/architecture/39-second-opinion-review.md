# 本番構成へのセカンドオピニオンと、検討の方針

2026-12-20。[38](./38-production-infrastructure.md) の構成について、別のレビュー(2 回分)を受けた。この文書は、**指摘、現状との照合、新しく取り入れるもの、方針の案、決めること**をまとめる。決まったことは、38 に反映する。

照合は、コードと migration を読んで確かめた。確かめていないものは、そう書く。

## 1. 受けた指摘

### 1 回目(優先度の表)

| 優先度 | 対象 | 指摘 |
| --- | --- | --- |
| 高 | 認証・認可 | JWT 検証後のユーザー分離、DB アクセス制御 |
| 高 | Redis | 永続化、障害時のジョブ復旧 |
| 高 | Outbox | 重複実行、再試行、冪等性 |
| 高 | Rate limit | API 単位、ユーザー単位の制限 |
| 高 | コスト | LLM、Jev、Embedding の利用上限 |
| 中 | DB | Transaction Pooler の制約 |
| 中 | 監視 | API、Worker、Redis の障害検知 |
| 中 | リージョン | 日本からの体感レイテンシ |
| 中 | セキュリティ | CORS、CSRF、秘密情報管理 |

### 2 回目(個別の評価)

- **Vercel から Render の通信:** ブラウザから api を直接呼ばず、Server Action を経由するのは良い。ただし Server Action は、公開された HTTP エンドポイントとして扱う。Server Action 側でも認証と認可を確認し、Origin 検証などの CSRF 対策を確認する。api 側でも JWT 検証と権限確認をし、user_id をリクエストのパラメータから信用しない。
- **Transaction Pooler:** 採用は妥当。prepared statement、セッション状態への依存、接続単位の設定、トランザクション外の DB 操作を確認する。`statement_cache_size=0` と `NullPool`、migration を Pooler 経由にしない判断は適切。api と worker の両方で、接続方式とトランザクション境界を確認する。
- **Redis、arq、Outbox:** 設計は高く評価。ただし Outbox を使っても Exactly Once にはならない。worker の完了直後に止まり、完了状態の更新前に再実行されると、同じ処理が再度走る。Jev と LLM の呼び出しも含めて、重複時の挙動を設計する。
- **Redis の永続化:** Render の Key Value で、データが消えたとき Outbox から再構築できるか、永続化がどの程度保証されるかを、本番の前に確認する。DB の Outbox を正にして、Redis は配送の仕組みとして扱う。
- **監視とログ:** Sentry はアプリのエラー、LangSmith は AI の trace、と役割を分ける。api(リクエスト数、エラー率、p95)、worker(処理時間、失敗数、キューの滞留)、Redis(メモリ、接続数、キューの長さ)、PostgreSQL(接続数、CPU、クエリ時間)、LLM と Jev(トークン数、回数、費用、遅さ)を見る。Capture ID を、api から worker までの共通の Correlation ID にする。
- **追加したい設計:** (A) worker の自動復旧(`processing` のまま止まったものの回収)、(B) 利用者ごとの AI 使用量の記録(トークン数、Jev の回数、embedding の回数、日次と月次の推定費用)、(C) DB のバックアップと復旧(方針、手順、RPO と RTO)。
- **総合:** 基本方針は承認できる。マイクロサービス化や Kubernetes は要らない。Modular Monolith + api と worker の分離を維持し、運用の信頼性を上げる。コスト管理と、運用と監視は、未完成。
- **将来:** 今の利用者数に最適化しつつ、AI エージェントへの拡張の余地を残す。worker は 1 台でも、複数台に水平に増やせる設計にする。LLM の呼び出しと業務ロジックを、疎結合にしておく。

## 2. 現状との照合

### すでに実装、または決定済み

| 指摘 | 現状(確かめた箇所) |
| --- | --- |
| worker の自動復旧(A) | **実装済み。** `jobs/recover_stalled_work.py` が、止まった `processing` の Capture と Digest を、世代を上げて outbox に積み直す |
| ジョブの状態、Dead Letter 相当 | `captures.status` に `pending`、`processing`、`completed`、`failed`(`modules/captures/constants.py`)。`failed` が Dead Letter 相当 |
| 重複実行への冪等性 | `claim_capture`(`modules/captures/service.py`。以前は `process_capture`)は、世代の違い、完了済み、失敗済みなら `None` を返し、job は何もせず終える。`pending` から `processing` に更新できた 1 回だけが進む。embedding は、同じ本文なら作り直さない |
| リトライと最大試行回数 | arq の `max_tries` と retry の間隔(`jobs/main.py`、`jobs/retry.py`) |
| Redis を唯一の保存先にしない | outbox(DB)が正で、Redis は配送。enqueue に失敗した行は `pending` のまま、次の cron で再送([22](./22-week4-async-capture.md)) |
| Pooler の制約 | 38 の 4-2 に決めた |
| Rate limit、費用の上限 | 38 の 4-9 に決めた(1 分あたりの rate limit、Vercel Firewall、OpenAI の hard limit) |
| リージョン | Singapore と決めた。日本から api までの往復は、デプロイ先で測る |
| 監視の道具 | Sentry と LangSmith を決めた(38 の 4-6) |
| Correlation ID | `request_id` がある(`api/exception_handlers.py`)。Capture ID を worker まで通す形は、**確認が要る** |

**残る重複の穴:** worker が AI を呼んだあと、完了の更新の前に止まると、同じ AI の呼び出し(Jev、LLM)が繰り返される。世代の仕組みでも、これは防げない。ただし試行回数に上限があるので、重複の費用は、その上限までに収まる。**許容してよい**と考える。

### 新しく取り入れる価値があるもの

1. **DB の側の分離(RLS)。** `enable row level security` は、どの migration にも無い(0 件)。`anon` と `authenticated` の権限は取り上げ、`misura_runtime` にだけ付与している。つまり分離は、api のクエリが `user_id` を条件に持つことだけに依る。1 か所でも忘れると、他の利用者の行が見える。
2. **バックアップと復旧(RPO と RTO)。** 38 に、まったく無い。日常の記録を扱うので要る。
3. **運用の見える化。** Redis と worker の死活、outbox の滞留、DB の接続数の検知は、未決。Sentry は、プロセスが静かに止まると気づけない。
4. **利用者ごとの AI 使用量の記録。** 38 の 4-9 では、「トークン数の保存は、使用量を見たくなったときに足す」とした。レビューは、保存しておくほうがよい、と言っている。

### 確認が要るもの

- **CSRF:** Server Action の Origin の検証が、使っている Next.js のバージョンで有効か。**未確認**。
- **Capture ID を、api から worker まで通す Correlation ID にできているか。** **未確認**。
- **重複した job が来ても結果が変わらないことを、テストで確かめているか。** **未確認**(`claim_capture` の分岐のテストは、`tests/test_process_capture_service.py` にある。2026-12-24 に、短い transaction に分けたあとも、同じ振る舞いを確かめた)。
- **Render の Key Value の永続化と、空になったときの復旧の動作。** 永続化は 5-7 で確認した。空にしたときの復旧の動作は、まだ試していない。

## 3. 方針の案

| 項目 | 案 | 理由 |
| --- | --- | --- |
| RLS | **案 B: 入れない。** 代わりに、「他の利用者のデータを引けない」分離のテストを、全リポジトリのメソッドに足す。「入れない」と決めたことを、38 に残す | 数人の招待制では、RLS の導入のコストが大きい(Pooler との相性、接続ごとの `user_id` の設定)。テストなら、後から退行を止められる |
| バックアップ | Supabase のバックアップの仕様と、復旧の手順を、**デプロイの前に確かめて**から、RPO と RTO を決める | プランでバックアップの有無と保持期間が違う見込み。未確認なので、確かめる前に数字を決められない |
| 見える化 | outbox の `pending` が、一定の時間を超えて残っていることを、指標にして通知する。worker の死活は、「最後に処理した時刻」で見る | Redis や worker が止まっても、DB の outbox が溜まる。DB だけで検知できる |
| AI 使用量 | 記録は、**デプロイのあと**に足す。回数とトークン数を、user_id と一緒に保存する。上限の強制は、1 分あたりの rate limit のまま | 記録は、費用の見積りと、将来の日次の上限の土台になる。公開の前に必須ではない |
| CSRF | Server Action の Origin の検証を、使っている Next.js のバージョンで確認する | 確認だけで済む見込み |
| 重複実行 | 重複した job が来ても、結果が変わらないテストがあるか確認し、無ければ足す | 冪等性の設計は、すでにある。確かめる作業 |
| 拡張 | 今は、エージェントのために作り込まない。今の port(`CaptureClassifier`、`TextEmbedder` など)と、複数の worker でも二重に動かない設計(cron は `unique=True`、outbox の取得は `FOR UPDATE SKIP LOCKED`)を維持する | 利用者の規模に、今は合わせる |

### 着手順序への追加(案)

38 の着手順序に、次を足す。

| 作業 | 種類 | 時期 |
| --- | --- | --- |
| 分離のテスト | コード(テスト) | 公開の前 |
| outbox の滞留の指標と通知 | コード + 画面 | 公開の前(監視の PR と一緒) |
| バックアップの仕様の確認と、RPO と RTO | 確認と docs | デプロイの前 |
| CSRF の確認 | 確認 | web の deploy の前 |
| 冪等性のテストの確認 | 確認とテスト | 公開の前 |
| AI 使用量の記録 | コード(migration を含む) | デプロイのあと |

## 4. 決めること

| 項目 | 選択肢 | 回答 |
| --- | --- | --- |
| RLS | 案 A: 入れる。案 B: 入れずに、分離のテストで守る | **案 A: 入れる**(2026-12-20、本人。近年のセキュリティ攻撃を考え、念のため)。設計は 5-1 |
| バックアップ | (1) 今、RPO と RTO を仮に決める。(2) Supabase の仕様を確かめてから決める | **RPO 24 時間、RTO 8 時間。最初は利用者がごく少数なので、無料の範囲で対応する**(本人)。案 A(自分で `pg_dump`)で進める。詳細は 5-9 |
| AI 使用量の記録の時期 | (1) デプロイのあと。(2) 公開の前 | **記録する。今入れる**(本人)。画面の profile に、usage として表示するため。テーブル定義の案は 5-4。進め方は 5-9 |

## 5. 回答を受けた検討(2026-12-20)

本人の回答: RLS は入れる。RPO と RTO は、一般的なアプリの目安で決める。AI 使用量は、profile 画面に usage として表示するので、保存する。Correlation ID は、定期バッチ(REST を経由しない)も考える。重複実行は、トランザクションと status で担保できているのでは、という見方。

### 5-0. 重複実行: 本人の見方の確認

**ほぼ合っている。** 担保できているのは、**DB に残る結果**。

- `pending` から `processing` への更新は、条件付きの 1 文の UPDATE(compare-and-set)なので、同時に 2 つの worker が同じ Capture を進めることは無い。
- 完了の書き込み(`complete_capture_classification`)は、`processing_generation` を条件に持つ。復旧で世代が上がったあとに、古い worker が遅れて終わっても、`completed is None` で捨てられる(`modules/captures/service.py`)。
- **担保できないのは、AI の呼び出しの回数。** 呼び出し(Jev、LLM、embedding)のあと、complete の前に worker が止まると、行は `processing` のまま残り、`recover_stalled_work` が `pending`(世代 +1)に戻して拾い直し、AI をもう一度呼ぶ。結果は同じだが、費用が二重にかかる。(2026-12-24 の更新: 2026-12-21 の訂正で、当時は AI の呼び出しが 1 つのトランザクションの中にあり、止まると `pending` に rollback される、と書いた。トランザクションを分けたあとは、claim が AI の前に commit されるので、止まると `processing` が残る。どちらも、AI の費用が二重にかかる点は同じ。[42](./42-guide-short-capture-transactions.md))
- 同じ Capture の job が重なっても、`UPDATE` の行ロックが commit まで残るので、後の job は待たされ、状態が変わっているのを見て、何もせずに戻る。
- 試行回数に上限があるので、二重の費用は、上限までに収まる。**許容する**。AI 使用量の記録(5-4)に、呼び出しごとに残せば、二重の呼び出しも見える。

### 5-1. RLS(案 A: 入れる)の設計

**前提(確かめた):** `misura_runtime` は、`anon` と `authenticated` の権限を取り上げたうえで、`app.*` の表への権限を持つロール。今の migration に、RLS は無い。

**設計の案:**

1. **ロールを 2 つに分ける。**
   - api 用(`misura_runtime`): **RLS が効く。** `BYPASSRLS` を持たせない。
   - worker 用(新しく `misura_worker`): **RLS を迂回する(`BYPASSRLS`)。** worker は、`relay_outbox_events`、`recover_stalled_work`、`run_daily_digest` のように、**全利用者を横断して読む**処理がある。1 つのロールでは、RLS と横断が両立しない。
   - migration を流すロール(表の所有者)は、RLS を迂回する。実行時のロールを、所有者にしない。
2. **api は、リクエストごとに、トランザクションの先頭で `user_id` を設定する。** `select set_config('app.user_id', :user_id, true)`(`true` はトランザクションの中だけ有効)。**Transaction Pooler と相性が良い**(セッションに状態を残さない)。ただし、api の DB への操作は、すべて、このトランザクションの中で行う(`NullPool` と合わせて、38 の 4-2 の「接続単位の設定に依存しない」を守る)。
3. **ポリシー:** `using (user_id = current_setting('app.user_id', true)::uuid)` と、同じ条件の `with check`。**設定されていないときは、行が 1 件も見えない**(失敗の側に倒れる)。
4. **今の `user_id` の条件は、残す。** RLS は、最後の防御線。アプリの条件と、分離のテストも、残す。
5. **確認が要ること(未確認):**
   - `app.*` のすべての表が、`user_id` を持つか。子の表(語の表、embedding など)の持ち方。
   - Supabase の Pooler で、api と worker が別のロールで接続できるか(ユーザー名の形式)。
   - RLS を有効にしたときの、`stored_terms` の検索の性能(索引が効くか)。再測定する。
   - `verify_migration.sh` と、統合テストへの RLS の検証の追加。
6. **ブランチと順序:** 専用の PR(`feat/rls`)。公開の前。着手順序の、DB 接続(2b)のあと。

### 5-2. RPO と RTO(一般的なアプリの目安での案)

**用語:** RPO は、失ってよいデータの時間(最悪、どこまで戻るか)。RTO は、止まってから復旧までの時間。

**Supabase の仕様(検索で確かめた。価格は未確認):** Free は、自動のバックアップが無い(自分で `supabase db dump` する)。Pro は、日次のバックアップを 7 日分。PITR(任意の時点に戻す)は、有料の追加機能で、最悪の RPO が約 2 分。PITR を有効にすると、日次のバックアップは止まる。バックアップは、Storage のファイルを含まない。

**目安(数人から数十人の、日常の記録のアプリ):**

| | 目標の案 | 理由 |
| --- | --- | --- |
| RPO | **24 時間**(最悪、前日の夜までの記録を失う) | 日々の記録なので、数時間の損失は痛いが、業務の基幹ではない。PITR の費用は、この規模に見合わない |
| RTO | **8 時間**(半日以内に、復旧する) | 招待制の個人用。24 時間 365 日の可用性は不要 |

**選択肢:**

| 案 | 内容 | RPO | 費用 |
| --- | --- | --- | --- |
| A | Free のまま、**自分で毎日 `pg_dump`** し、暗号化して、別の場所(Cloudflare R2 や S3 など)に置く。GitHub Actions の定時実行など | 24 時間 | ほぼ無料。秘密情報(DB の URL、暗号鍵)の管理が要る |
| B | Pro にして、**日次のバックアップ(7 日)** を使う | 24 時間 | Pro の月額 |
| C | Pro + PITR | 数分 | 高い。見送る |

**案の勧め:** 今は A か B を、費用と手間で選ぶ。どちらでも、**復旧の演習を、招待の前に 1 回する**(別の project に戻して、アプリが動くか見る)。演習をしていないバックアップは、使えるか分からない。

**Redis の消失:** データの損失はない(outbox が DB にある)。job の配送が、`recover_stalled_work` の間隔まで遅れるだけ。api と worker は、状態を持たないので、git から作り直せる。RTO を決めるのは、DB の復旧。

**未確認:** Pro の月額、Free の project が、一定期間の無操作で止まる(pause)条件、DB の復旧にかかる時間。

### 5-3. 運用の見える化

**問題:** Sentry は、**プロセスが静かに止まる**と、何も送ってこない。Redis か worker が止まっても、api は動くので、Capture は `pending` のまま溜まる。

**案(DB だけで検知できるものを軸にする):**

1. **外形の監視(外から、定期的に呼ぶ無料のサービス)** を 2 本。
   - `/health/ready`: api が応答でき、DB に届く。
   - `/health/pipeline`(新設。Render の health check には使わない): **outbox の最古の `pending` の経過時間** と、**一定の時間以上 `processing` のままの Capture の数** を返す。閾値を超えたら、異常(HTTP 5xx)。worker、Redis、arq のどれが止まっても、outbox が溜まるので、**原因を問わず検知できる**。
   - Render の health check に `pipeline` を使わない理由: 異常のたびに api が再起動されても、直らないため。
2. **worker の生存の確認(任意):** `relay_outbox_events` の cron が、実行のたびに、外部に check-in する(Sentry の Cron Monitors など。無料の枠と対応は未確認)。check-in が途切れたら通知。
3. **エラー:** Sentry。最終の試行で失敗した job(`failed` にした時)は、必ず Sentry に送る。
4. **Redis と DB の指標:** Render と Supabase の管理画面で見る。通知の機能は未確認。まず `/health/pipeline` で足りるかを見て、不足したら足す。
5. **道具の候補(要確認):** 外形の監視は、無料のプランがあるもの(UptimeRobot、Better Stack など)。選ぶ前に、無料の枠と、間隔を確かめる。

**通知の対象(38 の 4-6 の方針に沿う):** 利用者に影響があり、対応の手順があるものだけ。outbox の滞留、`/health/ready` の失敗、worker の check-in の途切れ。

### 5-4. AI 使用量のテーブル(案)

> 2026-12-30 に見直した。今の設計は [50](./50-guide-ai-usage.md)。

**目的:** (1) profile 画面に、利用者ごとの usage を表示する。(2) 費用の見積りの土台。(3) 二重の呼び出しを見つける。

**案(1 件の AI の呼び出しごとに 1 行):**

```sql
create table app.ai_usage_events (
  id uuid primary key,
  user_id uuid not null references app.profiles(user_id) on delete cascade,
  capture_id uuid references app.captures(id) on delete set null,
  provider text not null,              -- 'jev' | 'llm' | 'embedding'
  operation text not null,             -- 'classify' | 'clarify' | 'review_summary' | 'embed_document' | 'embed_query'
  model text not null,
  outcome text not null,               -- 'succeeded' | 'failed'
  call_count integer not null default 1,
  input_tokens integer,                -- サーバーが返さなければ null(CallUsage の None)
  output_tokens integer,
  processing_generation integer,       -- 二重の呼び出しを見分ける。api の検索では null
  request_id text,                     -- 5-5 の Correlation ID
  created_at timestamptz not null default now(),
  constraint ck_ai_usage_events__provider check (provider in ('jev', 'llm', 'embedding')),
  constraint ck_ai_usage_events__outcome check (outcome in ('succeeded', 'failed')),
  constraint ck_ai_usage_events__call_count check (call_count >= 1)
);

create index ix_ai_usage_events__user_id_created_at
  on app.ai_usage_events (user_id, created_at desc);
```

**判断の案(あなたの判断で変えてよい):**

- **費用の列は持たない。** トークン数と model を保存する。profile の画面は、回数だけを出す(33 の使用量の画面)ので、単価表は、画面には要らない(5-11)。
- **Jev も、入力トークン数を保存する。** Jev の課金は入力トークン数(SDK のスキーマに「課金される入力トークン」とあり、出力トークンは現在無料)。`call_count` と合わせて保存する(5-11 で修正)。
- **失敗した呼び出しも残す(`outcome`)。** 失敗でも、費用がかかる場合がある。
- **集計の表は作らない。** profile の表示は、`where user_id = ? and created_at >= 月初 group by provider` で足りる(1 人あたりの行数が少ない)。遅くなったら、日次の集計を足す。
- **書き込むタイミング:** AI を呼んだ直後に、**短い別のトランザクション**で書く。完了の更新と同じトランザクションに入れると、worker が途中で止まったときに、呼び出しの記録が消える。二重の呼び出しも、そのまま 2 行になる(これが目的)。
- **RLS:** api 用のロールは、自分の行の `select` と `insert` だけ(検索の `embed_query` を api が書く)。worker は、迂回する。
- **既存の仕組み:** `CallUsage`(`ai/classification.py`)と `ai/usage.py` を、記録の入口にする。
- **確認が要ること:** LLM と embedding の呼び出しが、`CallUsage` を返しているか(`jev_classifier.py`、`llm_classifier.py` は返している)。検索(api)の embedding と、確認質問、振り返りの要約の呼び出しの箇所。

**時期:** 未決。画面の usage の表示と一緒に、別の PR(`feat/ai-usage`)にする。

### 5-5. Correlation ID(定期バッチを含む)

**今(確かめた):** `request_id` は、api の middleware(`api/main.py`)が付ける。リクエストのヘッダー `x-request-id` があれば、**そのまま使う**。`jobs/` と outbox のコードには、`request_id` が出てこない。つまり、**job には渡っていない**。

**案:**

| 起点 | ID の決め方 |
| --- | --- |
| REST の要求 | 今のとおり(`request_id`)。web の Server Action が、`x-request-id` を付けて api を呼ぶ形に揃える。W3C Trace Context([09](./09-operations.md))と合わせる |
| REST から作る job(Capture の処理) | outbox の行に、`request_id` を持たせる(`outbox_events.request_id`、null 可)。relay が、enqueue の引数に渡し、job の最初で、ログの文脈に束ねる |
| 定期バッチ(`relay_outbox_events`、`run_daily_digest`、`recover_stalled_work`) | **実行ごとに、新しい `runId`(UUID)を作る。** job 名(`jobName`)と一緒にログへ出す。起点が REST ではないので、`request_id` は無い |
| 復旧で積み直した job | 新しい outbox の行に、`recovered_by`(その実行の `runId`)を残す。元の `request_id` も引き継ぐ |
| 業務のキー | `captureId`、`digestReportId` を、すべてのログに付ける。ID が途切れても、Capture ID で追える |

**注意点:**

- **`x-request-id` の検証:** クライアントが送った値を、そのままログとレスポンスに出している。長さと文字種を制限する(ログの汚染を防ぐ)。
- **名前:** ログの項目は、`requestId`(REST)、`runId`(定期バッチ)、`captureId`(業務のキー)に揃える。「Correlation ID」は、この 3 つの総称として使う。

### 5-6. CSRF の確認結果

**確かめたこと:**

- web の Next.js は **16.3.6**。Server Action の Origin の検証を迂回する既知の脆弱性(CVE-2026-27978。`Origin: null` を、無いものとして扱った。16.0.1 から 16.1.7 の手前)は、**この版では修正済み**(検索で確認。修正の版は、NVD の記載による)。
- 付属の文書(`node_modules/next/dist/docs`、16.3.6)の記載: Origin のホストを、`x-forwarded-host` か `host` と比べ、違えば拒否する。`allowedOrigins` を設定しなければ、**同じ origin だけ**を許す。**Origin が無い要求は、警告付きで通す**。検証は、本番でも動く。
- `next.config.ts` に、`serverActions.allowedOrigins` の設定は無い。つまり、既定の同じ origin だけ。**適切。**
- Supabase の Cookie(`@supabase/ssr`)の既定は、`sameSite: "lax"`。`lax` の Cookie は、他のサイトからの POST には付かない。Server Action は POST なので、これも防御になる。

**残る点:**

- **Origin が無い要求は通る。** 攻撃者のページからは、ブラウザが Origin を付けるので、実際の CSRF には当たりにくい。ただ、OWASP は、組み込みの検査を、認証と認可の代わりにしないよう勧めている。**確認した(5-10):** Server Action は、token を api に渡すだけで、認可は api の JWT 検証が行う。Next.js の側の検査を、認可の代わりにしていない。
- **Cookie の `httpOnly`:** `@supabase/ssr` の既定は `false`(ブラウザ側のクライアントが読むため)。**確認した(5-10):** ブラウザ側のクライアント(`lib/auth/browser.ts`)は、どこからも使われていない。`document.cookie` を読む箇所もない。`httpOnly: true` にできる見込み。XSS で、トークンを盗まれる危険を減らせる。変更は、3 か所の `setAll`(5-10)。実際に動くかは、ログインとセッションの更新を、手で試して確かめる。
- web の URL を、独自のドメインにするときは、`allowedOrigins` を見直す。

### 5-7. Redis(Render の Key Value)の永続化

**確かめたこと(検索。Render の文書による):**

- **Free:** データはメモリだけ。再起動、停止、Free から有料への変更で、**消える**。→ 本番には使わない。
- **有料:** ディスクへの永続化が、**既定で有効**。既定の方式は、1 秒ごとに書く(`appendfsync everysec`)。中断で、最大 1 秒ほどの書き込みを失いうる。
- **有料の別のモード:** スナップショットだけ(最後のスナップショット以降を失う)、永続化 Off(再起動で全部失う)。モードを Off との間で変えると、データが消える。

**この設計への当てはめ:**

- **決定(2026-12-20、本人): Free で始める。** Free は、25 MB、接続 50、メモリだけ(再起動で消える)。有料は 10 ドルほど(二次情報)。
- **Redis が空になっても、再構築できる。** outbox の `pending` に残っているものか、`recover_stalled_work`(10 分動かない行を、5 分ごとに拾う)が拾う。**最悪で 10 分から 15 分の遅れ**で再開する。無料の範囲で始める方針なら、Free でも、この設計に合う。案は、Free で始め、遅れが目立つか、上限に当たったら有料にする(38 の 4-3)。
- **訂正(2026-12-21)と、その解消(2026-12-24):** 以前の実装では、`processing` が他から見えず、Redis が空になると Capture が `pending` のまま残った。トランザクションを分けて、claim を AI の前に commit するようにして、解消した([42](./42-guide-short-capture-transactions.md))。ローカルの統合テストで、回復から `completed` までを確かめた。
- **実際の worker と Redis で、空になったときの復旧の動作は、まだ試していない。** 本番の前に、Redis を空にして(`FLUSHALL` など)、`pending` と `processing` の Capture が、最終的にすべて `completed` になることを、ステージングで確かめる。確かめたら、手順を運用の文書に残す。

### 5-8. 38 に反映すること(案)

- 4-3: Free は使わない。有料で永続化は既定。空にする試験。
- 4-9 の近くに、RLS の方針(5-1)、バックアップ(5-2)、見える化(5-3)。
- 着手順序の追加: `feat/rls`、`feat/ai-usage`、`/health/pipeline` と外形の監視、バックアップの演習、Correlation ID の job への伝播、Server Action の認証の確認。

### 5-9. 確認の結果と決定(2026-12-20)

本人は、5-1 から 5-8 の案に同意した。そのうえで、確認を頼まれた項目の結果と、決めたこと。

**決定:**

- **RLS:** 案 A(入れる)。api と worker でロールを分ける(5-1)。
- **RPO と RTO:** RPO 24 時間、RTO 8 時間。無料の範囲で対応する。バックアップは案 A(自分で `pg_dump`)。
- **AI 使用量の記録:** 今入れる。進め方は下の「AI 使用量の記録を、今入れる」。
- そのほかの案(見える化、Correlation ID、CSRF、Redis)に同意。

**外形の監視の無料の枠(検索。公式の価格表で、導入の前に確かめる):**

| サービス | 無料の枠 | 備考 |
| --- | --- | --- |
| Sentry | cron monitor が **1 つ**、uptime monitor が **1 つ**(全プランに含む。追加は有料) | 導入が決まっている道具で、2 つが足りる。uptime の間隔は未確認 |
| UptimeRobot | 50 monitor、**5 分間隔**、keyword monitor あり | 個人の非商用の利用が条件、という二次情報あり(未確認) |
| Better Stack | **3 分間隔**。monitor は約 10(二次情報)。heartbeat と枠を共有 | 公式で確認できたのは 3 分だけ |
| Healthchecks.io | 20 check | heartbeat(定期実行の確認)向き。間隔は未確認 |

**案:** Sentry の uptime monitor を、`/health/pipeline` に向ける(api が落ちていても失敗になるので、`/health/ready` の代わりにもなる)。Sentry の cron monitor を、worker の定期実行の check-in に使う。Sentry 自体の障害に備えるなら、UptimeRobot の無料枠で `/health/live` を、別に見る(任意)。5 分間隔で足りる(RTO が 8 時間)。

**無料でバックアップをする案 A の確認:**

- **Supabase の Free:** 自動のバックアップは無い。**1 週間ほど、DB の操作が少ないと、project が止まる(pause)。** 招待した利用者が、日常的に使っていれば起きにくいが、外形の監視が DB に触れる形(`/health/pipeline` は DB を引く)なら、止まりにくくなる見込み(未確認)。DB の大きさの上限は 500 MB で、語の表(`capture_terms`)が大きくなる。**サイズを、測って見る。**
- **実行:** GitHub Actions の定時実行。private のリポジトリは、月 2,000 分まで無料(公式の記載。単位が金額に変わった、という二次情報があり、要確認)。毎日 1 回の dump は、数分で足りる見込み。
- **置き場所:** **Cloudflare R2**。無料の枠は 10 GB と、読み書きの回数の上限があり、取り出し(egress)が無料。GitHub の artifact は、Free で 500 MB なので、足りない。
- **暗号化:** dump は、個人の記録を含む。`age` などで暗号化して置く。鍵は、リポジトリの外に、別に保管する。
- **接続:** Supabase の直接の接続は、IPv6 のみの見込みで、GitHub の runner は IPv6 に対応しない場合がある。session モードのプーラーを使う(未確認。試して確かめる)。
- **保持:** 毎日分を 7 日、毎週分を 4 週、など(R2 の lifecycle rule で消す)。
- **復旧の演習:** 招待の前に 1 回。Free は active な project を 2 つまで持てるので、2 つ目の project に dump を戻して、アプリが動くか見る。演習の手順と所要時間を、運用の文書に残す(RTO の根拠になる)。

**RLS の確認の結果:**

- 8 つの表(`profiles`、`captures`、`outbox_events`、`capture_scenarios`、`capture_embeddings`、`digest_reports`、`capture_term_sets`、`capture_terms`)は、**すべて `user_id` を持つ**(migration を読んで確認)。ポリシーを、同じ形で書ける。
- Supabase のプーラーで、別のロールで接続するときの、ユーザー名は `[ROLE].[PROJECT-REF]`(ポート 6543 が transaction モード)。ロールを変えた接続の例は、公式の文書に見つからなかった。**試して確かめる**(38 の着手順序 1 の、プーラーの確認と一緒に行う)。
- RLS の下での検索の性能は、実装したあとに、`measure_keyword_latency.py` で再測定する。

**CSRF の確認の結果(5-6 の追記):**

- Server Action(`features/*/actions.ts`)は、`lib/api/server-context.ts` で、`supabase.auth.getSession()` から access token を取り、api に **Bearer で渡す**。token が無ければ、`unauthenticated` を返す。**Server Action 自体は、token を検証しない。検証は api(JWKS)が行う。** api が認可を持つ設計なので、問題ない。
- ただし Supabase は、サーバー側の `getSession()` を、信頼の根拠にしないよう勧めている。ここは、token を渡すだけで、信頼の判断に使っていない。ページの保護は `requireUser`(`getUser()`)と、`proxy.ts`(全リクエストで `getUser()` を呼び、セッションを更新する)が担う。
- **結論:** 今の実装で、API 側の認可を Next.js の側で代替していない。5-6 の「残る点」の、Server Action の中の確認は、**api の検証に任せる形で足りる**。`httpOnly` の変更の可否は、引き続き要検討。

**AI 使用量の記録に必要な変更(確認の結果):**

- `CallUsage` を返すのは、**分類の 2 つ(`jev_classifier.py`、`llm_classifier.py`)だけ**。確認質問(`llm_clarification.py`)、振り返りの要約(`llm_review_summary.py`)、embedding(`provider_embedder.py`)は、**トークン数を返していない**。
- そのため、記録を入れるには、**この 3 つの port の戻り値に、使用量を足す**変更が要る。呼び出し元(`CaptureService`、検索、振り返りの生成)も変わる。

### AI 使用量の記録を、今入れる

**同意する。** 理由は、profile の画面に表示する機能で、あとから足すと、過去の分の記録が残らないため。

**ただし、2 つの PR に分けて進める:**

1. **`feat/ai-usage`(記録):** テーブル(5-4)と migration、3 つの port の戻り値に使用量を足す、呼び出しの直後に記録する。先に **RLS の PR(`feat/rls`)** を入れておけば、新しい表を、最初から RLS 付きで作れる。
2. **`feat/usage-display`(表示):** api に利用者自身の usage を返すエンドポイントを足し、`just openapi` で client を再生成し、web の profile に表示する。

**順序:** プーラー対応(2b)→ RLS → 記録 → 表示。デプロイの前に、記録までを入れる。

**未決:** 単価表(費用の推定の元)の持ち方。profile に出す単位(月ごとか、直近 30 日か)。Jev の課金の単位(未確認)。

### 5-10. CSRF と Cookie の追加の確認(2026-12-20)

- **Server Action の認証:** `features/capture/actions.ts` などは、`lib/api/server-context.ts` の `getServerApiContext()` を通る。ここで `supabase.auth.getSession()` から access token を取り、**無ければ `unauthenticated` を返し、api を呼ばない**。token があれば Bearer で api に渡し、api が JWKS で検証する。Server Action の中に、`getUser()` は無い。**検証は api の責任**で、Server Action の側で、認可を代替していない。
- **ページの保護:** `requireUser()`(`getUser()`)と、`proxy.ts`(全リクエストで `getUser()` を呼び、セッションを更新する)が担う。
- **`getSession()` の注意:** Supabase は、サーバー側の `getSession()` の値を、信頼の根拠にしないよう勧める。ここは、値を api に渡すだけで、信頼の判断に使っていない(判断は api)。問題ない。
- **`httpOnly` の変更の対象:** Cookie を書く箇所は 3 つ。`lib/auth/server.ts` の `setAll`(Server Action と Route Handler で使う)、`lib/auth/proxy.ts` の `setAll`、`app/auth/callback/route.ts`(`server.ts` を使う)。**`server.ts` と `proxy.ts` の `setAll` で、`options` に `httpOnly: true` を足す**。ブラウザ側のクライアントは、どこからも使われていないので、Cookie を読む箇所はない。
- **残る確認:** 変更後、ログイン、ログアウト、セッションの更新(長い無操作のあと)が動くこと。これは、手で試す。
- **`allowedOrigins`:** 独自のドメインにするときに、見直す(`app.` と `api.` の構成)。

### 5-11. 残っていた 5 項目の検討(2026-12-21)

**1. Jev の費用の上限(確認済み)。** Jev の管理画面の「Spend limits」に、**組織の月の上限**がある。上限に達すると、組織全体の API の使用を止める。**超過は、最大 10 分ほど起こりうる**(画面の説明)。「Workspaces」と「Rate limits」の項目もある。**決定:** (1) 本番用の workspace を作り、その workspace に、月の上限と rate limit を設定する。開発と評価(`evals`)は、別の workspace にして、本番の予算を食わない。(2) 組織の上限も、外側の歯止めとして設定する。金額は、本人が決める。(3) トークン数(入力)を、AI 使用量の表に保存する(5-4)。(4) 429 は、「低 confidence」と別に扱う(38 の 4-9)。

**2. rate limit のライブラリ。** `limits`(非同期の Redis)を直接使う。本人の確認: `slowapi` は、エンドポイントの非同期には対応するが、Redis などの保存先との通信は、同期で動く。これで `slowapi` を外す根拠が増えた。数字の案(Capture の作成は毎分 10 と毎時 200、AI を呼ぶその他は毎分 5 と毎時 60、読み取りは毎分 120)で、同意。

**3. 単価表と profile の表示。** 本人の提案: 単価が変わるなら、定期バッチで外部から取得し、キャッシュとして持つ。
- **判断: 今は、単価表そのものが要らない。** 既存の UI の設計(33 の「使用量」)は、**回数と上限**を出す。費用は出さない。画面に費用を出さないなら、単価表は、画面のために要らない。
- 自動取得は、見送る。OpenAI と Jev の単価を、機械が読める形で配る、公式の仕組みは、確認できていない(未確認)。ウェブの表の取り込みは、壊れやすい。取得に失敗した単価が、静かに古くなる危険もある。
- 費用を見たくなったら(自分の予算の確認用)、トークン数(保存する)に、手元の単価をかけた集計を、報告書として出す。必要になってから、作る。
- profile の表示は、33 の「使用量」で決めた方針のとおり。実装との対応と、追加(100% に達したときの画面)を、33 に追記した。**未決: 上限に達したときの AI 処理の扱い**。

**4. ログ、指標、通知。** Sentry を軸にする、で合意(38 の 4-6)。

**5. インスタンス。** 未決。本人の質問は、月 14 ドル(Starter を 2 台)が高いので、ほかのアプリサーバーを検討すべきか、だった。比較は、チャットの回答にある。

## 6. 追記欄

(ここに、考えたことや、決めたことを書き足す)
