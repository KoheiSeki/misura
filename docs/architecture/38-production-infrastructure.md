# 本番のインフラ構成の検討

2026-12-20。Week 11([11](./11-implementation-schedule.md))のデプロイの前の検討。**決定ではなく、案と、決めること**を並べる。構成の大枠は [01](./01-architecture.md)、運用は [09](./09-operations.md)、D2(語を保存する keyword 検索)の設計は [37](./37-stored-terms-keyword-search.md)。

この文書が扱うのは、(1) 今のリポジトリの構成と、本番に要るものの差、(2) D2 で変わった点、(3) 決めること、(4) 出す順番。

## 1. 今の構成(リポジトリにあるもの)

| 単位 | デプロイ先(予定) | リポジトリの状態 |
| --- | --- | --- |
| web | Vercel | `apps/web/Dockerfile` あり。Vercel の設定は未作成 |
| api | Render Web Service | `render.yaml` に定義あり(下の不足を参照) |
| worker | Render Background Worker | **`render.yaml` に無い**。起動は `arq misura.jobs.main.WorkerSettings`(`justfile` の `dev-worker`)。api と同じ image で、コマンドだけ変える方針([01](./01-architecture.md)) |
| DB | Supabase PostgreSQL(pgvector) | migration は `supabase/migrations/`。本番の project は未作成 |
| キュー | Redis 互換(arq) | 本番の提供元は未決 |
| AI | Jev、LLM、embedding の provider | API キーは環境変数。本番の値は未設定 |

api の image は、`python:3.14.6-slim-bookworm` の 2 段(`uv sync --frozen --no-dev`)。非 root で、`uvicorn` を起動する。

## 2. `render.yaml` の不足

今の `render.yaml` は、api の web service だけで、環境変数は次の 3 つしかない。

- `MISURA_SUPABASE_URL`(`sync: false`)、`MISURA_SUPABASE_JWT_AUDIENCE`、`MISURA_CORS_ORIGINS`(`sync: false`)

アプリが読む設定(`core/config.py`)のうち、本番に要るのに無いもの:

| 設定 | 用途 |
| --- | --- |
| `MISURA_DATABASE_URL` | DB 接続(api と worker の両方) |
| `MISURA_REDIS_URL` | arq のキュー(api が enqueue、worker が実行) |
| `MISURA_JEV_API_KEY` | Jev |
| `MISURA_OPEN_AI_API_KEY`、`_BASE_URL`、`_MODEL` | LLM |
| `MISURA_OPEN_AI_EMBEDDING_API_KEY`、`_BASE_URL`、`_MODEL` | embedding |
| `MISURA_KEYWORD_SEARCH_BACKEND` | 省略可。既定は `stored_terms`(戻すときだけ `scan`) |

ほかに足すもの: worker の service、Redis、release の識別子(git の commit SHA。[09](./09-operations.md))、health check の経路(今は `/api/v1/health`。[09](./09-operations.md) の `/health/live` と `/health/ready` は、Week 11 で実装する)。

## 3. D2 で変わったこと

keyword 検索を、DB に保存した語を引く方式にしたので、本番の構成に、次の影響がある。

### image とメモリ

- sudachi の辞書(`sudachidict-core`)は、image を約 204 MB 増やす([37](./37-stored-terms-keyword-search.md))。
- 辞書を読むと、メモリが約 74 MB 増える(macOS での実測。Linux の値は未確認)。
- **api と worker が、それぞれ辞書を読む**。api は、起動時に先読みする。worker は、最初の `process_capture` で読む。
- Render のインスタンスのメモリ上限に収まるかは、デプロイで確かめる。上限と価格は、契約するプランで確かめる(この文書では、数字を決めない)。

### DB への往復

`stored_terms` の検索 1 回は、DB を数回引く。

1. 質問の語を含む行と出現回数(`find_term_postings`)
2. 完了した記録の数(`count_term_documents`。idf の分母)
3. 結果の Capture の本体(`list_captures_by_ids`)
4. 準備の判定(`count_captures_without_current_terms`)は、プロセスごとに 60 秒に 1 回

**往復の遅れ**(アプリと DB のネットワークの距離)が、検索の遅さにそのまま足される。2026-12-20 の測定は、ローカルの DB(遅れがほぼ 0)の値なので、デプロイ先では、遅れ x 往復の数が、足される。api と DB は、**同じリージョン**に置く(下の 4-1)。

### 語の表の大きさと、書き込み

- 測定の疑似データでは、20,000 件で 880,087 行(1 件あたり約 44 語)。索引(`ix_capture_terms__user_id_term`)を含む大きさの実測は、未了([37](./37-stored-terms-keyword-search.md)のリスク)。
- 書き込みは worker の `process_capture` に足した。Capture 1 件の処理に、語の保存の分の時間が増える。

### migration の順番

語の表の migration(`20261215151314_capture_search_term.sql`)は、**コードより先に適用する**。コードが先に出ると、`process_capture` の語の保存が、表が無くて失敗する。Week 11 の「DB の migration を先に適用してから、API と Worker のコードを出す」と同じ順番。

## 4. 決めること

### 4-1. リージョン

api、worker、Supabase の DB、Redis を、**同じリージョン**(またはそれに近いもの)に置く。Render と Supabase のリージョンは、作るときに選ぶ。あとで変えにくい(DB の移行になる)ので、最初に決める。web(Vercel)は、利用者に近い側でよい。

**案:** 利用者が日本なので、Render と Supabase は、日本に近いリージョンを選ぶ。選べるリージョンと、価格は、作成の画面で確かめる。

### 4-2. DB の接続

- アプリは、`asyncpg` で、`pool_size=2`、`max_overflow=3`(1 プロセスあたり、最大 5 接続)。api と worker が別々に持つ。**インスタンス数 x 5 接続**が、Supabase の接続の上限に収まる必要がある。
- Supabase の接続プーラー(トランザクションモード)は、`asyncpg` の prepared statement と合わないことがある。**要確認**。プーラーを使うか、直接の接続を使うかは、デプロイ前に、実際の本番の project で試して決める。合わないときの対処(接続の設定、セッションモード)も、そのとき決める。
- アプリの DB のロールは `misura_runtime`(必要な表の権限だけ。RLS は使わず、`user_id` を条件に入れる)。本番にも同じロールを作る(`roles.sql`)。**Preview 環境は、本番の DB に接続しない**([09](./09-operations.md))。

### 4-3. Redis

arq のキューに使う。outbox パターン(DB に書いてから、worker が relay する)なので、enqueue に失敗した行は `pending` のまま、次の cron で再送される([22](./22-week4-async-capture.md))。enqueue 済みの job が Redis から失われた場合の復旧は、`recover_stalled_work` が受け持つ想定だが、**本番の Redis の永続化の設定と合わせて、要確認**。

**案:** Render の Key Value(Redis 互換)か、別の提供元。永続化の要否、接続数、価格を比べて決める。選んだら、`MISURA_REDIS_URL` を、api と worker の両方に設定する。

### 4-4. インスタンスのサイズと数

- **api:** 辞書(約 74 MB)を含めたメモリを、デプロイで測り、余裕のあるサイズを選ぶ。
- **worker:** 辞書、LLM と embedding の呼び出し、arq。同じく、測って決める。
- **worker の数:** cron(`relay_outbox_events` と `run_daily_digest`)は `unique=True` で、複数の worker で二重に動かない設計。ただし、1 台から始める方が、確認しやすい。
- **api の数:** 準備の判定は、プロセスごとにキャッシュする。複数台にすると、判定の問い合わせが、台数分、60 秒に 1 回ずつ増える。件数に比例する問い合わせなので、記録が増えたら、費用を見直す。

数字は、デプロイして測ってから決める。先に大きく取りすぎない。

### 4-5. health check

`/health/live`(プロセスが応答できるか。外部に依存しない)と `/health/ready`(DB など、受付に要る依存を、短い timeout で確認)を、Week 11 で実装する([09](./09-operations.md))。

**案:** 語の表の準備(`stored_terms` が使えるか)は、`ready` に含めない。準備ができていなくても、検索は `scan` で動くので、受付を止める理由にならない。準備の状態は、ログ(`stored_terms_not_ready`)で見る。

### 4-6. 監視

- `stored_terms_not_ready` の警告を、通知の対象にする(Sentry か、ログの監視)。本番で出続けるのは、語の保存の失敗か、版の食い違いのしるし([運用](../operations/stored-terms-keyword-search.md))。
- 検索の p95 を、リクエストのログ(`durationMs`)から見る。基準の上限(100 ms、500 ms。仮)と比べる。

### 4-7. 秘密情報

`sync: false` で、Render の画面から設定する。リポジトリに、値を入れない。api と worker で、同じ値の設定(DB、Redis、AI のキー)が重なるので、Render の environment group で共有するか、2 か所に設定するかを決める。

## 5. 出す順番(案)

1. Supabase の production project と、Redis を作る。`misura_runtime` のロールを作る
2. **migration を適用する**(語の表を含む、すべて)。適用の記録を残す
3. `render.yaml` に、worker、Redis、不足している環境変数を足す
4. api と worker を、同じ commit で deploy する(`MISURA_KEYWORD_SEARCH_BACKEND` は、既定のまま)。新しい DB は、記録が無いので、語の表の判定は、最初から通る
5. **デプロイ先で測る**: 起動時間、メモリ(api と worker)、検索の p95(往復の遅れを含む)、`stored_terms_not_ready` が出ないこと
6. web を deploy する(Vercel)。OAuth の redirect と CORS の origin を、本番のドメインに合わせる

問題が出たら、`MISURA_KEYWORD_SEARCH_BACKEND=scan` で、検索だけ戻せる。

## 6. 着手の順序

この文書のブランチ(`docs/stored-terms-runbook-and-infrastructure`)は、文書だけ。実際の対応は、機能ごとに、`main` から別のブランチと PR で行う([05](./05-git-workflow.md))。リポジトリの外の作業(アカウントや画面での設定)は、PR にならないので、結果を文書に記録する。

順序の考え方: (1) デプロイが前提にする機能を先に作る、(2) 公開の前に、安全の機能(上限、監視)を入れる、(3) 実際に出して測ってから、サイズなどの数字を決める。

| 順 | 作業 | 種類 | ブランチの案 | 先に要るもの |
| --- | --- | --- | --- | --- |
| 0 | この文書(運用の手順と、インフラの検討) | docs の PR | `docs/stored-terms-runbook-and-infrastructure` | なし |
| 1 | リージョン、Redis の提供元、DB の接続方式を決める(4-1 から 4-3) | 決定。結果を 38 に書く(docs の PR) | `docs/infrastructure-decisions` | 0。Supabase の production project を作り、プーラーで `asyncpg` が動くかを試す |
| 2 | `/health/live` と `/health/ready` | コード | `feat/health-endpoints` | なし(1 と並行できる) |
| 3 | JSON 構造化ログ、request ID と trace ID の伝播の、不足分 | コード | `feat/structured-logs` | 今ある `configure_logging` の確認 |
| 4 | rate limit と、AI のコスト上限 | コード | `feat/rate-limit-and-ai-cost-cap` | なし。**公開の前に要る** |
| 5 | Sentry(web、api、worker)と、release の識別子(commit SHA) | コード | `feat/sentry` | Sentry の project(画面) |
| 6 | `render.yaml` に、worker、Redis、不足している環境変数、health check の経路を足す | コード(設定) | `feat/render-blueprint` | 1 と 2 |
| 7 | Supabase production に、migration とロールを適用する。適用の記録を残す | 画面と CLI。記録は docs | なし(記録は `docs/operations/`) | 1 |
| 8 | api と worker を、Render へ deploy する | 画面 | なし | 6 と 7 |
| 9 | **デプロイ先で測る**: 起動時間、メモリ(api と worker)、検索の p95(往復の遅れを含む)、`stored_terms_not_ready` が出ないこと | 測定。結果は報告書(docs の PR) | `docs/production-measurement` | 8 |
| 10 | 9 の結果から、インスタンスのサイズと数を決める | 画面と docs | 9 と同じ | 9 |
| 11 | web を Vercel へ deploy する。OAuth の redirect と CORS の origin を、本番のドメインに合わせる | 画面 | なし | 8 と 10 |

**順序の理由**

- **2 を 6 より前に:** `render.yaml` の `healthCheckPath` が、`/health/live` を指す必要があるため。
- **4 と 5 を 8 より前に:** 公開の前に、費用の上限と、エラーの見える化を入れる。出したあとでは、AI のコストの事故を防げない。
- **7 を 8 より前に:** コードが先に出ると、語の保存が、表が無くて失敗する(3 の「migration の順番」)。
- **9 の後に 10:** メモリと往復の遅れは、ローカルでは分からない。先に大きいサイズを取らず、測ってから決める。
- **11 を最後に:** web は、api が動いてから。OAuth の redirect は、本番のドメインが決まってから。

**デプロイのあとに回すこと**

- hybrid 全体の p95(semantic の全件の読み込みを含む)の測定。最初の本番は記録が少ないので、すぐには効かない。記録が増えたら、pgvector の索引と DB 側の近傍検索(別の変更)が要るかを判断する。
- 語の作り直しの job。辞書を初めて上げるときに作る。
- 本番の Supabase での MeCab の確認(C2 の保留の条件)。優先度は低い。

## 7. 未決(まとめ)

- リージョン(4-1)
- DB の接続の方式と、接続数の上限(4-2)
- Redis の提供元(4-3)
- インスタンスのサイズと数(4-4。デプロイで測る)
- 既存の記録の語を作り直す手段(本番に、すでに記録があるときだけ。最初の本番は、新規なので不要)
- hybrid 全体の p95(semantic 側の全件の読み込み。[37](./37-stored-terms-keyword-search.md))
- 本番の Supabase で、pgroonga と MeCab が使えるかの確認(C2 の保留の条件)
