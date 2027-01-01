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
| キュー | Redis 互換(arq) | 本番は Render の Key Value(Free で始める。4-3) |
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
| `MISURA_SENTRY_DSN` | 省略可。空なら、Sentry に送らない([53](./53-guide-sentry-api-worker.md)) |
| `MISURA_AI_MONTHLY_CALL_LIMIT` | 省略可。既定は `3000`(1 人の、月の AI の回数の上限。[52](./52-guide-usage-display.md)) |

web の Sentry の設定(`NEXT_PUBLIC_SENTRY_DSN` など)は、[54](./54-sentry-web.md) の 3。

ほかに足すもの: worker の service、Redis、release の識別子(git の commit SHA。[09](./09-operations.md))、health check の経路(`/api/v1/health` は残す。`/health/live` と `/health/ready` は実装済み、2026-12-25。[44](./44-guide-health-endpoints.md)。`render.yaml` の `healthCheckPath` を替えるのは 6)。

## 3. D2 で変わったこと

keyword 検索を、DB に保存した語を引く方式にしたので、本番の構成に、次の影響がある。

### image とメモリ

- sudachi の辞書(`sudachidict-core`)は、image を約 204 MB 増やす([37](./37-stored-terms-keyword-search.md))。
- 辞書を読むと、メモリが約 74 MB 増える(macOS での実測。Linux の値は未確認)。
- **api と worker が、それぞれ辞書を読む**。api は、起動時に先読みする。worker は、最初の `complete_capture`(語の保存)で読む。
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
- 書き込みは worker の `complete_capture`(`process_capture` を分けた後の保存の段)に足した。Capture 1 件の処理に、語の保存の分の時間が増える。

### migration の順番

語の表の migration(`20261215151314_capture_search_term.sql`)は、**コードより先に適用する**。コードが先に出ると、`complete_capture` の語の保存が、表が無くて失敗する。Week 11 の「DB の migration を先に適用してから、API と Worker のコードを出す」と同じ順番。

## 4. 決めること

### 4-0. 利用の規模(最初に決める)

誰が、どのくらいの規模で使うか(自分だけ、少人数、公開、卒業判定の提出物など)。**これを最初に決める。** リージョン、プランの大きさ、監視にかける手間、rate limit の厳しさ、AI の費用の上限が、これで変わる。

**決定(2026-12-20、本人): 自分と少人数の知人(数人から数十人、招待制)。** 卒業判定とポートフォリオの提出物として、実際に使える状態にする。公開の登録は閉じる。含意: 無料から最小のプランで始める。rate limit と AI の費用の上限は要る(誰かの誤操作や暴走で、費用が跳ねないため)。監視は、Sentry とログで足り、指標の集約は後回しにできる。

この 4-0 から 4-9 は、着手の順序の 1 で、**まとめて決める**。決める順番は、4-0、4-1、4-2、4-3、4-6、4-8、4-4、4-5、4-7(規模、場所、接続、キュー、監視の道具、ドメインと前段、サイズ、health check、秘密情報)。結果は、**構成図**にして、この文書に載せる。

### 4-1. リージョン

api、worker、Supabase の DB、Redis を、**同じリージョン**(またはそれに近いもの)に置く。Render と Supabase のリージョンは、作るときに選ぶ。あとで変えにくい(DB の移行になる)ので、最初に決める。web(Vercel)は、利用者に近い側でよい。

**分かっていること:** Render のリージョンは、Oregon、Ohio、Virginia、Frankfurt、Singapore の 5 つで、**東京は無い**。リージョンは、作成時に決まり、あとから変えられない([Render のリージョン](https://render.com/docs/regions))。日本から近いのは Singapore。Supabase のリージョン(Tokyo があるか)は、未確認。

**決定(2026-12-20、本人): Render も Supabase も Singapore。** api、worker、DB、Redis を同じリージョンに置き、api と DB の往復を、数 ms の見込みにする。利用者(日本)から api までの距離(約 70 ms の見積り。未測定)は、どの案でも同じ。Supabase に Singapore があるかは、project の作成画面で確かめる。無ければ、この決定を見直す。

### 4-2. DB の接続

- アプリは、`asyncpg` で、`pool_size=2`、`max_overflow=3`(1 プロセスあたり、最大 5 接続)。api と worker が別々に持つ。**インスタンス数 x 5 接続**が、Supabase の接続の上限に収まる必要がある。
- Supabase の接続プーラーには、セッションモードとトランザクションモードがある。トランザクションモードは、prepared statement に対応しない(`asyncpg` では `statement_cache_size=0` が要る。[Supabase の説明](https://supabase.com/docs/guides/troubleshooting/disabling-prepared-statements-qL8lEL))。直接の接続と、セッションモードは、対応する。
- アプリの DB のロールは `misura_runtime`(必要な表の権限だけ。RLS が効く。api は、transaction の先頭で利用者を設定し、アプリの `user_id` の条件も残す。43)。本番にも同じロールを作る(`roles.sql`)。**Preview 環境は、本番の DB に接続しない**([09](./09-operations.md))。

**決定(2026-12-22、本人): Supabase のプーラーの、セッションモードを使う。アプリ側に、小さなプールを持つ。** 2026-12-20 に、トランザクションモードを決めていたが、変更した。

- **変更の理由:** DB に接続するのは、api と worker だけで、どちらも Render 上の常駐プロセス。接続を多重化する必要は、小さい(Vercel の Next.js は DB に接続しない)。一方、トランザクションモードは、prepared statement を使えず、キャッシュを切ると、問い合わせごとに、ネットワークの往復が約 2 回増える。ローカルで測った(往復 10 ms で、3 問い合わせ 1 組が、65 ms から 142 ms。[41](./41-guide-db-connection-for-pooler.md) の 8 節の E6)。セッションモードのプーラーは、直接の接続とほぼ同じ速さだった(往復 10 ms で 67 ms)。
- **接続の数の管理:** セッションモードは、クライアントの接続 1 本につき、サーバーの接続を 1 本専有する。接続の数は、**プロセス数 x(`pool_size` + `max_overflow`)**。api と worker で最大 10 本。Supabase のプーラーの接続の数(既定 15 の見込み。**未確認**)に収める。プロセスを増やすときは、この式で確かめる。
- **IPv4:** セッションモードのプーラーは、IPv4 で届く。直接の接続(IPv6 のみ)を、使わなくて済む。
- **コードの変更(着手の順序の 2b):** `db/engine.py` に `engine_options()` を作る。`pool_size=2`、`max_overflow=3` はそのまま。**`pool_pre_ping=True` を足す**(プーラーや DB の再起動、idle の切断で、プールの接続が死んでいても、次の問い合わせが失敗しない。ローカルで、`pg_terminate_backend` で接続を落として、確かめた)。prepared statement のキャッシュは、既定のまま(切らない)。
- **migration の適用と `pg_dump`:** 直接の接続か、セッションモードで行う。
- **トランザクションモードに戻す条件:** 接続の数が足りなくなったとき(プロセスの数が増えたとき)。そのときは、`statement_cache_size=0` などの設定と、`NullPool` が要る。設定は、ガイド 41 の 2-5 と、実験(E1)に記録してある。
- **RLS との関係:** `set_config('request.jwt.claims', …, true)`(トランザクションの中だけ有効。policy は `auth.uid()` で読む)は、どちらのモードでも漏れない。セッション単位の `SET` は、プールの接続に残るので使わない。
- **ローカルの検証:** ローカルの Supabase に、セッションモードのプーラー(ポート 54329)を立て、統合テストで確かめた(同時 60 個のセッションを 3 回、接続の数が上限内、死んだ接続の置き換え)。本番のプーラー(ホスト、ユーザー名の `ref`)は、デプロイの時期に確かめる。

検討したもの: トランザクションモード(2026-12-20 の決定)。接続を最も強く束ねられるが、上のとおり、prepared statement を使えない。接続の管理を 1 か所にしたい、という理由は、今の規模(常駐の 2 プロセス)では、効果が小さい。

### 4-3. Redis

arq のキューに使う。outbox パターン(DB に書いてから、worker が relay する)なので、enqueue に失敗した行は `pending` のまま、次の cron で再送される([22](./22-week4-async-capture.md))。enqueue 済みの job が Redis から失われた場合の復旧は、`recover_stalled_work` が受け持つ想定だが、**本番の Redis の永続化の設定と合わせて、要確認**。

**決定(2026-12-20、本人): キューは Redis(arq)のまま。** SQS などのほうが、リトライと DLQ(失敗した job の退避先)が最初から備わっていて、機能は優れる。それでも、費用の面から Redis にする。リトライと失敗の扱いは、arq の機能と、outbox の再送、`recover_stalled_work` で受け持つ。DLQ の代わりは無いので、失敗した job は、ログと Sentry で見つける。

**決定(2026-12-20、本人): 提供元は Render の Key Value(Redis 互換)。** api と worker と同じリージョン(Singapore)に置け、設定が少ない。`MISURA_REDIS_URL` を、api と worker の両方に設定する。プランは、下のとおり Free で始める。

**確認(2026-12-20。[39](./39-second-opinion-review.md) の 5-7):**

- **Free:** データはメモリだけ。25 MB、接続は 50 まで、workspace に 1 つ。再起動や停止で消える。Render が、いつでも再起動しうる。
- **有料:** ディスクへの永続化が既定で有効(1 秒ごと)。価格は、月 10 ドルほど(二次情報。Render の価格表で確認する)。
- **この設計は、Redis が空になっても、復旧する。** outbox は DB にあり、`recover_stalled_work` が、10 分(`STALLED_AFTER`)動かない `pending` と `processing` を、5 分ごとの実行で拾い直す。つまり、最悪で、**10 分から 15 分の遅れ**で、Capture の処理が再開する。Redis のデータは、再構築できる。
- **訂正(2026-12-21)と、その解消(2026-12-24):** 以前の `process_capture_job` は、`pending` から `processing` への更新、AI の呼び出し、完了の書き込みを、**1 つのトランザクション**で行い、`processing` が他から見えなかった。`recover_stalled_work` は `processing` の行だけを拾うので、Redis が空になって job が失われると、Capture は `pending` のまま誰にも拾われなかった。**トランザクションを、claim、AI の呼び出し(接続なし)、complete に分けて、解消した**([42](./42-guide-short-capture-transactions.md))。claim は AI の前に commit するので、`processing` が他から見え、worker が落ちても `recover_stalled_work` が拾う。ローカルの統合テスト(7 件)で、「落ちた worker の行が `pending`(世代 2)に戻り、次の job が `completed` まで進める」ことを確かめた。**実際の worker と Redis を空にした試験(下)は、まだ。**

**決定(2026-12-20、本人): Free で始める。** 「無料の範囲で始める」方針に合わせる。空にする試験(下)で、復旧を確かめる。次のいずれかになったら、有料に切り替える: (1) 再起動が頻繁で、処理の遅れが目立つ。(2) 25 MB か 50 接続の上限に当たる。(3) 遅れを数秒にしたい(永続化)。Free から有料への変更で、データは消えるが、キューだけなので問題ない。

**空になったときの復旧の試験:** 本番の前に、ステージングで、Redis を空にして(`FLUSHALL` など)、`pending` と `processing` の Capture が、すべて `completed` になることを確かめる。外形の監視(`/health/pipeline`)が、滞留を検知することも、あわせて確かめる。

### 4-4. インスタンスのサイズと数

**決定(2026-12-20、本人): api と worker は、それぞれ 1 台で、小さいサイズから始める。** Render のプランの名前は、画面で確かめる。

- **api:** 辞書(約 74 MB)を含めたメモリを、デプロイで測り、余裕のあるサイズを選ぶ。
- **worker:** 辞書、LLM と embedding の呼び出し、arq。同じく、測って決める。
- **worker の数:** cron(`relay_outbox_events` と `run_daily_digest`)は `unique=True` で、複数の worker で二重に動かない設計。ただし、1 台から始める方が、確認しやすい。
- **api の数:** 準備の判定は、プロセスごとにキャッシュする。複数台にすると、判定の問い合わせが、台数分、60 秒に 1 回ずつ増える。件数に比例する問い合わせなので、記録が増えたら、費用を見直す。

数字は、デプロイして測ってから決める。先に大きく取りすぎない。

### 4-5. health check

`/health/live`(プロセスが応答できるか。外部に依存しない)と `/health/ready`(DB など、受付に要る依存を、短い timeout で確認)は、実装済み(2026-12-25。[44](./44-guide-health-endpoints.md)、[09](./09-operations.md))。Render が、この経路で期待どおりに振る舞うかは、デプロイを見送っているので、未確認。

**案:** 語の表の準備(`stored_terms` が使えるか)は、`ready` に含めない。準備ができていなくても、検索は `scan` で動くので、受付を止める理由にならない。準備の状態は、ログ(`stored_terms_not_ready`)で見る。

### 4-6. 監視

**方針は [09](./09-operations.md) に決めてある**(JSON の構造化ログ、W3C Trace Context、Sentry、指標と通知の範囲、障害対応の runbook)。**決まっていないのは、道具(ライブラリとサービス)**。今の依存にあるのは `structlog` だけで、Sentry も OpenTelemetry も、まだ入っていない。インフラ(Render、Vercel、Supabase)の機能に依存するので、**インフラを決めるときに、一緒に決める**。

決める項目:

| 項目 | 09 の要件 | 決めること |
| --- | --- | --- |
| エラーの収集 | Sentry を web、api、worker に入れる。release は commit SHA。想定内の 4xx は送らない | Sentry のプランと、送る量の上限。web(Next.js)、api(FastAPI)、worker(arq)の SDK |
| ログ | JSON を標準出力へ。token、Cookie、本文、AI の prompt と応答は、通常のログに出さない | Render と Vercel の、ログの保存期間と検索の機能で足りるか。足りなければ、転送先(ログの集約サービス)。`structlog` の設定は、`environment`、`release`、`requestId` などの項目が、まだ足りない |
| trace | W3C Trace Context を、web から api、worker、外部 API へ伝播する | 伝播だけ(ヘッダーを渡す)か、trace を集めて見るか。後者なら、OpenTelemetry と、送り先 |
| 指標 | 09 の一覧(リクエスト数、エラー率、p50 と p95 と p99、DB の接続数、queue の長さ、job の成否、outbox の滞留、LLM の遅さと費用 など) | どれを、どこに出すか。Sentry だけでは、指標が足りない見込み。Render の指標、DB の指標(Supabase)、アプリが出す指標(Prometheus 形式か、ログから集計するか) |
| 死活 | `/health/live`、`/health/ready` | 外形の監視(外から定期的に呼ぶサービス)を使うか。Render の health check だけで足りるか |
| 通知 | 「利用者に影響があり、対応手順がある」ものだけ | 通知の経路(メール、Slack など)と、通知の対象(下) |

**この PR で決めた機能の監視**(最低限):

- `stored_terms_not_ready` の警告(語の表が最新でない記録が残っている)。出続けるのは、語の保存の失敗か、版の食い違いのしるし([運用](../operations/stored-terms-keyword-search.md))
- 検索の p95。リクエストのログの `durationMs` から。基準の上限(100 ms、500 ms。仮)と比べる
- worker の capture の処理(`process_capture_job`)の失敗数(語の保存の失敗を含む)

**決定(2026-12-20、本人):**

- **エラーの収集: Sentry**(web、api、worker)。
- **AI の監視: LangSmith を取り入れる。** Jev、LLM、embedding の呼び出しの、遅さ、失敗、使用量を見るため。条件と注意は、次のとおり。いずれも、導入の PR の前に決める。
  - **本文を送るか:** 利用者の本文と AI の prompt が、外部のサービス(LangSmith。米国)に出る。上の観点(4)と 07 の方針に当たる。**本番では、入力と出力を隠し、遅さ、失敗、モデル、使用量だけを送る**(LangSmith の `hide_inputs` と `hide_outputs`)案で進める。本文まで見るのは、開発と評価に限る。
  - **Jev の呼び出し:** Jev の SDK は、自動では trace に載らない。`@traceable` で包む。OpenAI 互換の呼び出しは、LangSmith の wrapper で載る。
  - **無料の枠:** Developer プランは、1 席、1 か月 5,000 trace(基本の trace の保存は 14 日)と読んだ。公式の価格表で、導入の前に確かめる。
  - **代わりの案:** 本文を外に出したくないなら、自分で動かせる Langfuse などがある。
  - **順序:** Sentry を先に入れ、LangSmith は、そのあとの別の PR にする。
  - **決定(2027-01-01、本人):** 本番では本文を送らない。手元では、設定で有効にしたときだけ送る。`hide_inputs` と `hide_outputs`、wrapper、`@traceable` は使わず、送る項目を自分で選ぶ([58](./58-guide-langsmith.md))。

**道具の選び方の観点:** (1) 09 の要件を満たすか、(2) Render と Vercel で、追加の設定が少ないか、(3) 無料の枠と、超えたときの費用、(4) 利用者の本文や識別子が、外部のサービスに出ないか(07 の方針)。

### 4-7. 秘密情報

`sync: false` で、Render の画面から設定する。リポジトリに、値を入れない。api と worker で、同じ値の設定(DB、Redis、AI のキー)が重なるので、Render の environment group で共有するか、2 か所に設定するかを決める。

**DB のパスワード(提案。2026-12-22):** Supabase Vault には、置かない。Vault は、DB の中に、暗号化して秘密情報を保存する拡張機能で、DB の関数や Edge Functions が、外部の API を呼ぶためのキーを置く場所。アプリが DB に接続するためのパスワードを置くと、「読むために、DB に接続する」という堂々巡りになる。

| 用途 | 置き場所 |
| --- | --- |
| api と worker(本番) | Render の環境変数(`sync: false`)。上の決定のとおり |
| `pg_dump` のバックアップ(4-9) | GitHub Actions の secrets |
| ローカル | `apps/api/.env.local`(git の管理外) |
| web(Vercel) | DB のパスワードは不要。web は DB に接続しない |

- **管理者のロールを、アプリに使わない。** `postgres` ユーザーのパスワードは、アプリの環境変数に入れない。アプリは、権限を絞ったロール(`misura_runtime_user`)で接続する
- **RLS を入れたら(4-10)、api と worker で、ロールとパスワードを分ける。** worker のロール(`misura_worker`、RLS を迂回する)のパスワードは、api に渡さない。api の環境変数が漏れても、RLS を迂回できないようにする
- プーラーを通すときの URL は、ユーザー名に `[ロール].[ref]` を含む。パスワードを変えたら、Render の環境変数、GitHub Actions の secrets、ローカルの `.env.local` を、すべて更新する(漏れたときの手順にも、この 3 か所を書く)

### 4-8. ドメイン、DNS、前段

**決定(2026-12-20、本人): DNS の管理と WAF は Cloudflare。**

**提案(同意待ち):**

- web と api は、同じドメインにしない。`app.` と `api.` のサブドメインにする。web から api への呼び出しは、Vercel のサーバーからだけなので、CORS は効かない。
- Cloudflare は、DNS と、api の前段(proxy)。web は、Vercel の推奨に従い、DNS のみ(proxy しない)。
- 前段の IP ごとの制限は、利用者ごとの制限にならない(api を呼ぶのが、Vercel のサーバーだけなので)。利用者ごとの制限と、AI の費用の上限は、アプリの中に作る。
- api の前に、nginx は置かない(Render と Cloudflare が担う)。
- Cloudflare の proxy は、最初のデプロイのあとに有効にする。

**決定(2026-12-20、本人): 当面は、独自のドメインを取らない。** web は Vercel の `<project>.vercel.app`、api は Render の `<service>.onrender.com` を使う。web から api の呼び出しは、Vercel のサーバーからだけなので、別のドメインでも CORS は効かない。独自のドメインは、公開するとき、または Cloudflare の WAF を使いたくなったときに取る。

- **Cloudflare の保留:** `vercel.app` と `onrender.com` の前には、Cloudflare を置けない。DNS と WAF を Cloudflare にする決定は、ドメインを取るまで使わない。上の `app.` と `api.` の構成も、そのときに作る。
- **web の URL:** project 名の `vercel.app` を使う(deployment ごとの URL は、deploy のたびに変わる)。
- **後から替えるときの作業:** Supabase Auth の Site URL と redirect の許可リスト、Vercel の環境変数(api の URL)を書き換える。Cookie のドメインが変わるので、利用者は、もう一度ログインする(数人なので問題ない)。
- **preview の deployment:** redirect の許可リストに入れないと、ログインできない。
- **Vercel の Deployment Protection の既定の挙動:** 未確認。deploy のときに確かめる。

**未決(独自のドメインを取るとき): 名前と、取得先。** 取得先は、Cloudflare Registrar を推す。卸値のまま売られ(更新で値上がりしない)、DNS が同じ画面になる。ただし、`.jp` は扱えない見込み(要確認)。`misura.com`、`.app`、`.dev`、`.io`、`.ai`、`.co`、`.jp` は、すでに誰かが持っている(2026-12-20 に DNS で確認)。名前の候補は、購入の画面で、空きを確かめる。

### 4-9. rate limit と AI の費用の上限

**方針(2026-12-20、本人): 既存のクラウドサービスの無料の機能を使えるところは使う。利用者ごとの制限は、アプリの中に、ライブラリを使って作る。制限は、1 日の上限ではなく、1 分あたりの回数(rate limit)で決める。** 利用者が数人から数十人の招待制で、想定する事故は、悪意ではなく、バグや暴走(ポーリングの無限ループ、リトライの連打、ボタンの連打)のため。数分の窓の rate limit で、すぐに止まる。

| 守るもの | 使うもの | 費用 |
| --- | --- | --- |
| ネットワークの攻撃(L3、L4) | Render の組み込みの DDoS 対策([Render](https://render.com/docs/ddos-protection)) | 無料(全員) |
| web の入口の、大量のリクエスト | Vercel Firewall(WAF)の rate limit | Hobby で無料。custom rule は 3 つまでで、rate limit は 1 つ。方式は fixed window([Vercel](https://vercel.com/docs/vercel-firewall/vercel-waf/rate-limiting)) |
| AI の月の費用の合計 | AI の提供元の上限。OpenAI は、project の月の上限に「Enforce a hard limit」を ON にする。超えると 429(`project_spend_limit_exceeded`)で止まる([OpenAI](https://developers.openai.com/api/docs/guides/spend-limits)) | 無料 |
| 利用者ごとの回数(1 分あたり) | api に、rate limit のライブラリ + 自分の Redis(Render の Key Value)。AI を呼ぶ経路は厳しく、それ以外は緩く | 追加の費用なし |
| 費用の最大の見積りと通知 | 下の式で、1 日の最大の費用を見積もる。OpenAI の spend alert で、止まる前に気づく | 無料 |

**分かっていること、確かめたこと:**

- **Vercel の Hobby:** 非商用の利用が条件。rate limit の閾値と窓の長さの上限は、公式の表を確かめられていない。設定するとき、画面で見る。守れるのは web の入口。
- **Render:** WAF と、設定できる rate limit は、見つからなかった(無い見込み)。
- **Cloudflare の WAF と rate limit:** 独自のドメインが要る。ドメインを取るまで使えない(4-8)。
- **api への直接のアクセス:** `onrender.com` の URL は、誰でも叩ける。JWT が無い要求は、検証で弾き、重い処理には届かない。
- **OpenAI の上限:** 超過は、少し遅れて効く(厳密には、少し超えうる)。toggle が OFF だと、通知だけで止まらない。
- **Jev の上限:** 管理画面に、組織の月の上限(超えると、組織全体の API を止める。超過は最大 10 分)と、workspace、rate limit の項目がある。課金は入力トークン数。本番用の workspace を作り、そこに上限を設定する。開発と評価は、別の workspace にする([39](./39-second-opinion-review.md) の 5-11)。
- **設定した値(2026-12-28、本人):** OpenAI は、project の月の上限(hard limit)と spend alert を設定した。Jev は、月の上限を **5 ドル/月**にした。金額の根拠は、まだ無い(Capture 1 件あたりの費用が、未確認のため)。**Jev の 5 ドルで、`capture_create` の最大(1 日 4,800 件)の何割まで使えるかは、1 件の費用を測ってから確かめる。** 足りなければ、利用者ごとの上限を下げるか、月の上限を見直す。**2026-12-31 に計算した:** 実測の 1 件(Jev 569 トークン)と、第三者のサイトにある単価(100 万トークンあたり 0.042 ドル)で、1 日 4,800 件を 30 日続けて約 3.4 ドル。5 ドルに収まる(1 人の場合。返信、再試行、長い記録は含まない。公式の価格表では、未確認)。Jev の rate limit と、開発・評価用の workspace の分離は、設定したかを、あとで確かめる。
- **提供元の上限の限界:** 全員の合計の上限なので、1 人が使い切ると、全員が使えなくなる。そのため、利用者ごとの制限が要る。
- **429 の扱い:** 提供元の上限(429)は、「低 confidence」と同一視しない([04](./04-error-handling.md))。

**利用者ごとの制限を、アプリで作る理由:** Bedrock のような有料のサービスでも、上限は、アカウント、リージョン、モデルの単位で、アプリの利用者を知らない。利用者ごとに止めるには、結局、アプリが user_id で数える。LiteLLM のような中継(gateway)は、利用者ごとの予算を持てるが、サーバーが 1 台増える。Jev の SDK は、中継を通せない。数人から数十人の規模には重い。

**ライブラリ:**

- **rate limit:** ライブラリを使う。**`limits`(非同期の Redis)に決定し、実装した**(2026-12-27。`implementation="redispy"`、依存は `limits[redis]`。[47](./47-guide-rate-limit.md))(`slowapi` は、保存先との通信が同期のため、外す)。以下は、検討の記録。候補は `slowapi`(FastAPI 向けで、中身は `limits`。key を関数で決められる。Redis を保存先にできる)。`limits` を直接使う手もある(非同期版の `limits.aio` が使えるかは、**未確認**)。**選ぶ基準:** 認証のあとの user_id を key にできること、非同期で動くこと、arq と同じ Redis に置けること。選ぶのは `feat/rate-limit-and-ai-cost-cap` の中で、小さく試してから決める。リリースの新しさは、`slowapi` 0.1.10(2026 年 6 月)、`limits` 5.8.0(2026 年 2 月)と読んだ(二次情報)。
- **上限の式(2026-12-27 の修正):** 毎時の窓を足したので、1 日の最大は `min(毎分 × 1,440, 毎時 × 24)`。`capture_create` は 200 × 24 = 4,800 件。検索(`searchCaptures`)は、api が埋め込みを同期で呼ぶので、AI の経路に足した(毎分 30、毎時 600)。
- **1 分あたりの上限:** AI の費用がかかる経路(Capture の作成、確認質問や要約など、AI を呼ぶもの)を厳しめに、それ以外(一覧、検索、設定)を緩めにする。具体的な数字は、普通に使ったときの回数を見てから、その数倍に置く。カウンターは短い窓なので、Redis が空になっても、数分で元に戻り、実害がほぼ無い(揮発は、この用途では問題にならない)。

**費用の最大の見積りと、備え:**

- **式:** 1 日の最大の費用 = 1 分あたりの上限 × 1,440 分 × Capture 1 件あたりの費用。上限の数字は、この式で、許せる範囲に収まるように決める。
- **残る穴:** 上限の範囲で、ゆっくり使い続けると、費用は積み上がる(式の最大まで)。
- **備え:** OpenAI の hard limit(月の合計の上限。最後の歯止め)と、spend alert(止まる前に、メールで気づく)。
- **1 日の Capture の上限は、今は設けない。** 必要になったら、DB で、user_id ごとの当日の Capture の件数を数える形で、後から足せる(`ix_captures__user_id_created_at` の索引がある)。日をまたぐカウンターを Redis に置くのは、揮発で空になると上限が 0 に戻るので、向かない。
- **トークン数:** `CallUsage`(入力と出力のトークン数)は、コードにある。ただし、本番の DB に user_id と一緒に保存しているかは、確かめられていない(`apps/api/src` を `input_tokens` で探すと、`ai/` と `evals/` だけに出る)。使用量を見たくなったとき(LangSmith を含む)に、足す。

### 4-10. セカンドオピニオンへの対応

別のレビューを受け、**構成は変えず、運用の信頼性を足す**ことにした。指摘、照合、検討は [39](./39-second-opinion-review.md)。決めたことだけ、ここに残す。

- **RLS を入れる。** api は RLS が効くロール(`misura_runtime`)、worker は RLS を迂回するロール(新しく `misura_worker`)。api は、トランザクションの先頭で `set_config('request.jwt.claims', …, true)` を呼ぶ(policy は `auth.uid()`)。設定が無ければ、行は見えない。アプリの `user_id` の条件と、分離のテストも残す。新しい表は、最初から RLS 付きで作る。Supabase のプーラーでのロールの接続は、ローカルで確認した(本番は、デプロイの時期に確かめる)。
- **RPO は 24 時間、RTO は 8 時間。無料の範囲で対応する。** Supabase の Free には自動のバックアップが無いので、GitHub Actions の定時実行で毎日 `pg_dump` し、暗号化して Cloudflare R2 に置く。招待の前に、復旧の演習を 1 回する。Free の project が、無操作で止まる(pause)ことに注意する。
- **運用の見える化。** `/health/pipeline`(outbox の最古の `pending` の経過時間と、長く `processing` の Capture の数。異常なら 5xx)を作る。Sentry の uptime monitor で見て、Sentry の cron monitor に、worker の定期実行が check-in する。どちらも無料の枠(各 1 つ)に収まる。
- **AI 使用量を、今記録する。** `app.ai_usage_events`(39 の 5-4)。profile に、usage として表示する。記録と表示は、別の PR。
- **Correlation ID を、job まで通す。** outbox に `request_id` を持たせる。定期バッチは、実行ごとに `traceId` を作る(`runId` は作らない。HTTP 起因の `traceId` と、同じ名前で引くため。2026-12-26。[46](./46-guide-correlation-id.md))。`x-request-id` は、長さと文字種を制限する。
- **CSRF。** Next.js 16.3.6 は、既知の脆弱性の修正を含み、`allowedOrigins` を設定せず、同じ origin だけを許す。認可は api が持つ。追加の対応は要らない。`httpOnly` は、要検討。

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

**デプロイの時期(2026-12-21、本人): デプロイは、当面、見送る。** 目的が学習で、費用を極力抑えたいため。ローカル(Docker の DB と Redis)で開発を続け、LLM、AI エージェント、LangGraph の学習に進む。デプロイは、卒業判定とポートフォリオの提出の時期に合わせて行う。**この文書の決定(構成、ツール、リージョン、ロールの分離、バックアップなど)は、有効なまま。実施だけを後ろにずらす。**

- **今、進める作業:** 下の表の、デプロイを前提にしないコード(2、2b、2b2、2c、3、3b、4、4b、5、5b、5c)。ホスティングに関係なく、設計と実装の学習になり、あとのデプロイでの手戻りも減る。
- **後ろにずらす作業:** 6(`render.yaml`)、7、7b、8、9、9b、10、11(アカウントと画面での設定、デプロイ、測定、バックアップの演習)。
- **デプロイするときの費用の最小化(案):** (a) 提出や面談の期間だけ、有料のインスタンスを動かし、普段は一時停止する(課金は動いた時間に比例する見込み。未確認)。(b) 常時動かすなら、Starter を 1 台に api と worker を同居させる(月 7 ドル。メモリは、測るまで分からない)。(c) デモのときだけ、ローカルの api を Cloudflare Tunnel(無料)で公開する。ほかは、すべて無料の範囲(Vercel の Hobby、Supabase の Free、Render の Key Value の Free、R2、GitHub Actions)。
- **学習の費用:** ホスティングより、LLM の API が大きくなる。Jev と OpenAI の月の上限を、先に設定する。

順序の考え方: (1) デプロイが前提にする機能を先に作る、(2) 公開の前に、安全の機能(上限、監視)を入れる、(3) 実際に出して測ってから、サイズなどの数字を決める。

| 順 | 作業 | 種類 | ブランチの案 | 先に要るもの |
| --- | --- | --- | --- | --- |
| 0 | この文書(運用の手順と、インフラの検討) | docs の PR | `docs/stored-terms-runbook-and-infrastructure` | なし |
| 1 | **インフラ構成とツールを、まとめて決める**: 利用の規模(4-0)、リージョン、Redis、DB の接続方式、監視の道具、rate limit と費用の上限、構成図(4-1 から 4-9) | 決定。結果と構成図を 38 に書く(docs の PR) | `docs/infrastructure-decisions` | 0。Supabase の production project を作り、プーラーで `asyncpg` が動くかを試す。Render と Vercel のログ機能を確かめる |
| 2 | **`/health/live` と `/health/ready`(実装済み、2026-12-25。44)** | コード | `feat/health-endpoints` | なし(1 と並行できる) |
| 2b | プーラー(セッションモード)に対応する DB 接続(`engine_options()`、`pool_pre_ping`)。ローカルのプーラーの設定。api と worker の起動時に engine を作り、終了時に閉じる | コード | `feat/db-connection-for-pooler` | 1。ローカルのプーラーで確認済み(2026-12-22)。本番の URL は、デプロイの時期に |
| 2b2 | **トランザクション境界の見直し(実装済み、2026-12-24。#26 でマージ。実 worker での確認は、capture と digest の両方を済ませた。42 の E6 と E7)**: capture の job を、claim、AI の呼び出し(接続なし)、complete の 3 つに分ける。失敗時に `pending` へ戻す。digest の weekly は、LLM の呼び出しを、接続の外に出す(状態は足さない。復旧は今のままで動く)。`recover_stalled_work` が、落ちた worker の `processing` を拾えるようにする。**Redis が空になっても、Capture が `pending` のまま残らない**ようにする([42](./42-guide-short-capture-transactions.md)) | コード | `refactor/short-capture-transactions` | 2b。設計とテストの案は 42 |
| 2c | **RLS(実装済み、2026-12-25。ロールの分離、`set_config`、ポリシー、分離のテスト。43)**(4-10) | コード | `feat/rls` | 2b と 2b2(整った境界の上で、ロールを分ける)。プーラーでのロールの接続の確認 |
| 3 | **JSON 構造化ログ、request ID と trace ID(実装済み、2026-12-26。45)** | コード | `feat/structured-logs` | 1。今ある `configure_logging` の確認 |
| 3b | **Correlation ID を job に伝播(実装済み、2026-12-26。outbox の `request_id` と `trace_id`、定期バッチの実行ごとの `traceId`)(4-10。ガイド 46)** | コード | `feat/correlation-id` | 3(完了、#32) |
| 4 | 利用者ごとの rate limit(1 分あたり。ライブラリ + Redis)。あわせて、画面で、Vercel Firewall の rate limit と、OpenAI の hard limit と spend alert を設定する(4-9) | コード + 画面 | `feat/rate-limit-and-ai-cost-cap` | なし。Redis(1)。**公開の前に要る** |
| 4b | AI 使用量の記録(テーブル、3 つの port に使用量、記録)と、profile の表示(2 つの PR)(4-10) | コード | `feat/ai-usage`、`feat/usage-display` | 2c |
| 5 | Sentry(web、api、worker)と、release の識別子(commit SHA)。1 で決めた、指標の出し方 | コード | `feat/sentry` | 1。Sentry の project(画面) |
| 5b | LangSmith(AI の呼び出しの trace。本番は、本文を隠す) | コード | `feat/langsmith` | 5。本文を送るかの決定(4-6) |
| 5c | `/health/pipeline`、Sentry の uptime monitor と cron monitor(4-10) | コード + 画面 | `feat/pipeline-health` | 2、5 |
| 6 | `render.yaml` に、worker、Redis、不足している環境変数、health check の経路を足す | コード(設定) | `feat/render-blueprint` | 1 と 2 |
| 7 | Supabase production に、migration とロールを適用する。適用の記録を残す | 画面と CLI。記録は docs | なし(記録は `docs/operations/`) | 1 |
| 7b | バックアップ(GitHub Actions の `pg_dump` → 暗号化 → R2)と、復旧の演習(4-10) | CI と画面。記録は docs | `chore/db-backup`(記録は `docs/operations/`) | 7。**招待の前に要る** |
| 8 | api と worker を、Render へ deploy する | 画面 | なし | 6 と 7 |
| 9 | **デプロイ先で測る**: 起動時間、メモリ(api と worker)、検索の p95(往復の遅れを含む)、`stored_terms_not_ready` が出ないこと | 測定。結果は報告書(docs の PR) | `docs/production-measurement` | 8 |
| 9b | Redis を空にして、復旧の動作を試す(4-3) | 試験。結果は docs | 9 と同じ | 8 |
| 10 | 9 の結果から、インスタンスのサイズと数を決める | 画面と docs | 9 と同じ | 9 |
| 11 | web を Vercel へ deploy する。OAuth の redirect と CORS の origin を、本番のドメインに合わせる | 画面 | なし | 8 と 10 |

**順序の理由**

- **2 を 6 より前に:** `render.yaml` の `healthCheckPath` が、`/health/live` を指す必要があるため。
- **1 を 3 と 5 より前に:** ログの項目、Sentry、指標の出し方は、道具が決まらないと、作れない。道具を先に決めれば、3 と 5 の作り直しを避けられる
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
- Redis(4-3): Render の Key Value の Free で始める(決定)。空にする試験の結果と、有料に切り替える条件の見直し
- インスタンスの具体的なプラン名とサイズ(4-4。1 台ずつ、小さいサイズから。デプロイで測る)
- ~~LangSmith に、本文を送るか~~ 決定済み(4-6)
- 独自のドメインの名前と取得先(4-8。当面は取らない。公開か、Cloudflare の WAF を使うときに決める)
- Jev の費用の上限の機能と、課金の単位(4-9)
- RLS で、api と worker を別のロールにする接続の、本番のプーラーでの確認(4-10。ローカルの Supavisor では、確認済み。[41](./41-guide-db-connection-for-pooler.md) の 8 節)
- Free の Supabase の、DB の大きさ(500 MB)と、無操作での停止の影響(4-10)
- rate limit の数字の見直し(4-9。47 の値は、まず置いた値。普通に使ったときの回数と、Capture 1 件の費用を見て、最大の費用の式で確かめる)
- 既存の記録の語を作り直す手段(本番に、すでに記録があるときだけ。最初の本番は、新規なので不要)
- hybrid 全体の p95(semantic 側の全件の読み込み。[37](./37-stored-terms-keyword-search.md))
- 本番の Supabase で、pgroonga と MeCab が使えるかの確認(C2 の保留の条件)
