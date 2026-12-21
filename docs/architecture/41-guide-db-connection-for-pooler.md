# ガイド: プーラー対応の DB 接続(着手順序 2b)

2026-12-21 に作り、**2026-12-22 に、セッションモード前提に書き直した**(理由は 1-1 と 8 節の E6)。ブランチの案は `feat/db-connection-for-pooler`。[38](./38-production-infrastructure.md) の着手順序の 2b にあたる。このガイドは、**背景、技術の説明、作業の手順、確認すること**をまとめる。`src/` は、これまでどおり、あなたが書く。私は、RED のテストと、計画、レビューを出す。

## 0. このガイドの読み方

- **1 と 2 は、背景と技術の説明。** 作業の前に、読む。
- **3 が、作業の手順。** 3-1 から 3-5 が、この PR の本体。**3-6 は、コードを読んで見つけた問題で、別の PR にする**(理由は 3-6)。
- **経緯:** 最初は、トランザクションモードで書いた。測定のあと、セッションモードに変えた。トランザクションモードの内容は、**戻す場合に使うので、2-4、2-5、8 節の E1 に残してある。**
- **4 は、完了のチェックリスト。** 5 は、つまずいたときの症状の一覧。6 は、用語集。
- 確かめていないことは、「未確認」と書く。**2026-12-21 に、未確認だった項目の多くを、ローカルの Supabase(Supavisor 2.9.12)と、インストール済みのライブラリで確かめた。結果は、本文と 8 節(実験の記録)にある。**

## 1. 背景

### 1-1. なぜ、この作業をするのか

- **決定(2026-12-22、本人):** Supabase のプーラー(Supavisor)の、**セッションモード**を使う。アプリ側に、小さなプールを持つ(38 の 4-2)。2026-12-20 には、トランザクションモードを決めていたが、変更した。
- **変更の理由:**
  1. DB に接続するのは、api と worker だけで、どちらも常駐プロセス。接続を多重化する必要は、小さい(Vercel の Next.js は DB に接続しない)。
  2. トランザクションモードは prepared statement を使えない。SQLAlchemy の asyncpg は、すべての文を prepare するので、キャッシュを切ると、問い合わせごとの往復が約 2 回増える。測ると、往復 10 ms で 65 ms が 142 ms になった(8 節の E6)。
  3. セッションモードのプーラーは、直接の接続とほぼ同じ速さだった(E6)。IPv4 でも届く。
- **この作業の中身:** 接続の設定を、関数 `engine_options()` にまとめ、`pool_pre_ping` を足し、ローカルにプーラーを立てて、統合テストで確かめる。**コードの変更は小さい。** 価値は、プーラー経由で動くことを、テストで確かめることと、接続の数の考え方(2-6)を決めること。
- **この作業は、RLS(2c)の前提でもある。** RLS は、トランザクションごとに `set_config('app.user_id', …, true)` を呼ぶ。この設計は、どちらのモードでも、漏れない(E3)。
- **デプロイを見送っていても、先に進める。** ローカルの Supabase に、同じ種類のプーラーを立てて、試せる(3-1)。

### 1-2. 今の接続の作り(コードで確認した)

| ファイル | 内容 |
| --- | --- |
| `db/engine.py` | `create_async_engine(url, pool_size=2, max_overflow=3)`。1 プロセスに最大 5 接続。プロセスで 1 つの engine を使い回す |
| `db/session.py` | `session_scope()`: セッションを開き、正常に終われば `commit`、例外なら `rollback`。api は `get_session`(依存関係)、worker は job の中で `session_scope()` を直接使う |
| 接続 URL | `MISURA_DATABASE_URL`(`postgresql+asyncpg://…@127.0.0.1:54322/postgres`)。ローカルの Supabase の DB へ、**直接**つなぐ |
| ドライバ | asyncpg 0.31.0、SQLAlchemy 2.1.1 |
| ロール | `misura_runtime_user`(ログイン可)が、`misura_runtime` を継承する(`supabase/roles.sql`) |

今の設定は、**DB に直接つなぐ前提**だが、そのまま、セッションモードのプーラーを通せる(8 節の E7: 同時 60 個を 3 回で、失敗 0)。足りないのは、死んだ接続への備え(`pool_pre_ping`)と、プーラーを通した確認。

## 2. 技術の説明

### 2-1. 接続と、接続プール

DB に問い合わせるには、まず**接続**を作る。接続の確立は、TCP の接続、TLS の握手、認証があり、重い(数 ms から数十 ms)。リクエストのたびに作ると遅い。そこで、作った接続を使い回す仕組みが、**接続プール**。

PostgreSQL は、接続 1 本につき、サーバーのプロセスを 1 つ作る。接続の数には、上限がある。小さい DB では、数十本が上限になる。

### 2-2. アプリ側のプールと、プロキシ側のプール

| | アプリ側のプール(今) | プロキシ側のプール(これから) |
| --- | --- | --- |
| 場所 | アプリのプロセスの中(SQLAlchemy) | アプリと DB の間(Supavisor) |
| 管理の単位 | プロセスごと | 全プロセスの合計 |
| 台数が増えると | 接続の合計が、台数に比例して増える | 合計は、プロキシの設定で、一定に保てる |

プロキシは、**多数のクライアントの接続**(アプリから見える接続)を受け、少数の**サーバーの接続**(DB への実際の接続)に束ねる。

### 2-3. Supabase の接続方式

| 方式 | ポート | 内容 |
| --- | --- | --- |
| 直接(direct) | 5432(DB のホスト) | DB に直接つなぐ。接続の数は、DB の上限に縛られる。**IPv6 のみ。** IPv4 で届かせるには、有料の add-on が要る(Pro 以上。月 4 ドルほど。公式の文書。価格は変わりうる)。prepared statement が使える |
| セッションモードのプーラー | 5432(プーラーのホスト) | クライアントが接続している間、サーバーの接続を 1 本専有する。**IPv4 で届く。** prepared statement が使える |
| トランザクションモードのプーラー | 6543 | **トランザクションの間だけ**、サーバーの接続を借りる。終わると、返す。**公式の文書は、prepared statement を、サポートしないとしている** |

プーラーを通すときの、ユーザー名は、`[ロール].[プロジェクトの ref]`。ホストは、Supabase の「Connect」の画面で、コピーする。**custom ロールで、transaction モードに接続できることを、ローカルで確かめた**(8 節の E2)。ローカルのプーラーの tenant の id は `pooler-dev` で、ユーザー名は `misura_pooler_probe.pooler-dev` の形。`ロール名だけ` だと、`no tenant identifier provided` で失敗する。本番の ref は、Supabase の画面で確認する。

**使い分け:** アプリ(api と worker)は、**セッションモードのプーラー**を使う(この決定)。GitHub Actions のような IPv4 だけの環境から届かせたいとき(`pg_dump`、migration)も、セッションモードのプーラー。直接の接続は IPv6 のみで、届かない。トランザクションモードは、接続の数が足りなくなったときに、検討する。

### 2-4. transaction モードで、何が起きるのか(使わないが、戻す場合のために残す)

**session モードでは、次の制限は、すべて無い。** クライアントの接続が続く間、同じサーバーの接続を使うので、直接の接続と同じに動く(`SET` も、prepared statement も使える)。以下は、transaction モードの説明。

「サーバーの接続を借りるのは、トランザクションの間だけ」。つまり、**同じクライアントの、次の文が、別のサーバーの接続で実行されることがある。** そのため、**接続(セッション)に残る状態に、頼れない。**

| 頼れないもの | 理由 |
| --- | --- |
| prepared statement(名前付きの準備済みの文) | 準備した接続と、実行する接続が、違うことがある |
| `SET`(セッションの設定。`SET LOCAL` はトランザクションの中だけなので、使える) | 次のトランザクションに引き継がれない |
| advisory lock(セッション単位) | 接続が変わると、ロックの持ち主がいなくなる |
| `LISTEN` / `NOTIFY` | 待ち受けは、接続に紐づく |
| 一時テーブル、`WITH HOLD` のカーソル | セッションに紐づく |

**今のコードは、`SET`、advisory lock、`LISTEN` を使っていない**(確認した)。**ローカルのプーラーで、セッション単位の `SET` が、あとのトランザクションに漏れることを確認した**(8 節の E3: 6 回のトランザクションのすべてで、前に設定した値が見えた)。RLS の `set_config(…, true)`(トランザクションの中だけ有効)は、漏れなかった。`FOR UPDATE SKIP LOCKED` は、トランザクションの中で完結するので、使える。問題になるのは、主に **prepared statement**。

### 2-5. asyncpg と SQLAlchemy の prepared statement

**session モードでは、この節の設定は要らない。** 既定のキャッシュのままでよい。切ると、往復が増える(E6)。この節は、transaction モードに戻すときのために残す。

**prepared statement とは:** SQL を、先にサーバーに「準備」させ、名前を付けて、あとで引数だけ渡して実行する仕組み。速くなる。ただし、準備した文は、**その接続の中だけ**にある。

**何が問題か:** プーラーで、準備した接続と、実行する接続が違うと、次のようなエラーになる(典型的なもの)。

- `prepared statement "__asyncpg_stmt_1__" already exists`(名前が、別のクライアントと衝突した)
- `prepared statement "__asyncpg_stmt_1__" does not exist`(準備していない接続で、実行した)

**この問題は、プールを使い回して、同じ接続が再利用されたときに、はじめて出る。** 1 回きりの接続の試験では、出ない。

**2 つのキャッシュがある:**

1. **asyncpg 自身のキャッシュ**(`statement_cache_size`、既定 100)。
2. **SQLAlchemy の asyncpg dialect のキャッシュ**(`prepared_statement_cache_size`、既定 100)。**この dialect は、すべての文を `prepare()` で実行する。** asyncpg のキャッシュだけ切っても、足りない。

**SQLAlchemy の文書(インストール済みの 2.1.1 の docstring)の、PgBouncer 向けの推奨:**

```python
engine = create_async_engine(
    url,
    poolclass=NullPool,
    connect_args={
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
        "prepared_statement_name_func": lambda: f"__asyncpg_{uuid4()}__",
    },
)
```

- `statement_cache_size=0`: asyncpg のキャッシュを切る。
- `prepared_statement_cache_size=0`: SQLAlchemy のキャッシュを切る。
- `prepared_statement_name_func`: 準備する文の名前を、毎回、一意にする。衝突を避ける。

この設定は、PgBouncer 向けの文書にある。**ローカルの Supavisor 2.9.12(transaction モード)で、確かめた**(8 節の E1)。

- 既定の設定(プール 2 から 5 接続、キャッシュあり)は、同時 60 リクエストを 3 回(計 180)で、**130 件が失敗**した(`prepared statement "__asyncpg_stmt_…__" does not exist`)。
- `statement_cache_size=0` だけでも、180 件すべて成功した。3 つの設定をすべて入れても、180 件すべて成功した。
- **最小の設定は `statement_cache_size=0` だが、SQLAlchemy の文書の 3 つの設定を、そろえて入れる**(Supavisor のバージョンや、SQLAlchemy の内部の変更に、強くするため)。**transaction モードに戻すときの話で、この PR では使わない。**
- Supabase の公式の文書は、transaction モードで prepared statement を使うことを、勧めていない。名前付きのものが動くかは、Supavisor の設定とバージョンに依る、という報告もある。**無効化が、確実。**

### 2-6. アプリ側の小さなプールと、接続の数

session モードは、**クライアントの接続 1 本につき、サーバーの接続を 1 本専有する。** そのため、DB への接続の数は、アプリ側のプールの大きさで決まる。

```
DB への接続の数 = プロセス数 x (pool_size + max_overflow)
今: 2 プロセス(api と worker) x (2 + 3) = 最大 10 本
```

- Supabase のプーラーの接続の数は、プロジェクトの設定で決まる(既定 15 の見込み。**未確認**。ローカルは `default_pool_size = 20`)。**この数に収まるように、プロセスを増やす。** 超えると、新しい接続は、空きを待つ。
- アプリ側のプールは、接続を作る手間(TCP と TLS と認証)を省く。プーラーを通すので、接続の作成は、直接の接続より、わずかに重い。
- **`pool_pre_ping=True`:** プールから接続を出すとき、先に `SELECT 1` 相当で、生きていることを確かめる。プーラーや DB の再起動、idle の切断で、プールの接続が死んでいても、問い合わせが失敗しない。**ローカルで確かめた**(8 節の E7: 接続を `pg_terminate_backend` で落とすと、無いときは `InterfaceError: connection is closed`、有るときは成功)。1 回あたり、往復が 1 回増える。
- `NullPool`(プールなし)は、使わない。接続を作る手間が、毎回かかる。transaction モードに戻すときは、`NullPool` が選択肢になる(E1)。
- **トランザクションモードに戻す条件:** プロセスの数が増え、上の式が、プーラーの接続の数を超えるとき。

### 2-7. トランザクションの長さと、接続を借りる時間

SQLAlchemy の `AsyncSession` は、最初に SQL を実行した時点で、**接続を借り、トランザクションを始める**(autobegin)。そして、`commit` か `rollback` か、閉じるまで、**接続を握ったまま**になる。

アプリ側のプールでも、プーラーでも、これが重要になる。**トランザクションが長いほど、接続を長く専有する**。DB のロックも、長く持つ。外部の API(AI の呼び出し)の待ち時間を、トランザクションの中に含めると、その間、接続が遊ぶ。

今のコードで、これが起きている(3-6)。

## 3. 作業

### 3-1. 準備

1. `main` から、ブランチを作る: `feat/db-connection-for-pooler`
2. **ローカルの Supabase に、プーラーを立てる。** `supabase/config.toml` に、`[db.pooler]` の節を足す(キーの名前は、`supabase init` が作る既定の設定と同じ。**確認した**)。**この変更は、すでに作業ツリーに入れて、再起動してある**(未コミット。`git diff supabase/config.toml` で見える)。

   ```toml
   [db.pooler]
   enabled = true
   port = 54329
   pool_mode = "session"
   default_pool_size = 20
   max_client_conn = 100
   ```

3. `supabase stop` と `supabase start` で、再起動する(データは、`stop` のバックアップから、戻る)。**`supabase status` には、プーラーは出ない**(2026-12-22 に確認。API、Studio、DB の URL だけが出る)。動作は、次で確かめる: `docker ps` に `supabase_pooler_<project>`(`healthy`、`0.0.0.0:54329->5432/tcp`)が出ること。接続できること(`psql` か、統合テストで `SELECT 1`)。**接続の数も、`status` には出ない。** 設定値は `config.toml` の `default_pool_size`(ローカルは 20)。実際の数は、`docker exec supabase_db_<project> psql -U postgres -c "select usename, application_name, count(*) from pg_stat_activity group by 1,2"` で、DB 側から見る(アプリの接続は、`postgres` ユーザーで数える)。
4. **ユーザー名の形式:** `[ロール].pooler-dev`(確かめた。例: `postgres.pooler-dev`、`misura_runtime_user.pooler-dev`)。パスワードは、そのロールのもの。
5. 試験用の URL は、`MISURA_TEST_POOLER_DATABASE_URL` に置く(3-3)。アプリの `MISURA_DATABASE_URL` は、今は、直接の URL のままでよい。

### 3-2. 接続の設定(`db/engine.py`)

**目標:** engine の作り方を、プーラー(セッションモード)に合わせる。

**設計:**

- 設定の組み立てを、**関数に切り出す**(`engine_options() -> dict[str, Any]`)。純粋な関数にすると、DB なしで、単体テストできる。`get_engine()` は、`create_async_engine(database_url, **engine_options())` で作る。
- 中身: `echo=False`、`pool_size=2`、`max_overflow=3`(今のまま)、**`pool_pre_ping=True`(新規)**。`poolclass` は指定しない(既定のプール)。`connect_args` は、渡さない(prepared statement のキャッシュは、既定のまま)。
- 1 プロセスの接続の上限は、5 のまま(2-6 の式)。
- docstring は、「なぜ、この設定か」(session モードは、接続を専有する。接続が死んでいることがある)を中心に書く。

**RED のテスト(書いた。2026-12-22):** `apps/api/tests/test_db_engine.py`(単体 5 つ)。`engine_options()` が無いので、今は、ImportError で落ちる。

| テスト | 確かめること |
| --- | --- |
| `test_engine_options_keep_a_small_app_side_pool` | `NullPool` ではない。`pool_size` は 1 以上。`pool_size + max_overflow` は 5 以下 |
| `test_engine_options_check_a_pooled_connection_before_using_it` | `pool_pre_ping` が `True` |
| `test_engine_options_keep_the_prepared_statement_caches_enabled` | 2 つのキャッシュを、切っていない。`prepared_statement_name_func` を渡していない |
| `test_get_engine_passes_the_options_to_create_async_engine` | `get_engine()` が、`engine_options()` の辞書で、`create_async_engine` を呼ぶ |
| `test_get_engine_requires_a_database_url` | URL が空なら、`MISURA_DATABASE_URL` を含む `RuntimeError` |

**インターフェース:** `misura.db.engine.engine_options() -> dict[str, Any]` が、`create_async_engine(url, **engine_options())` に渡せる辞書を返す。参照実装は、4 行(`{"echo": False, "pool_size": 2, "max_overflow": 3, "pool_pre_ping": True}`)で、すべて通ることを確認した(`engine.py` は、確認のあとに元へ戻した)。

### 3-3. ローカルのプーラーで、統合テストを流す

**目的:** 設定が、実際に、プーラーで動くことを確かめる。単体テストでは、確かめられない。

**統合テスト(書いた):** `apps/api/tests/integration/test_db_pooler.py`(5 つ)。プーラーの URL は、環境変数 `MISURA_TEST_POOLER_DATABASE_URL`(`apps/api/.env.local` に書いてもよい)で渡す。無い環境(CI など)では、skip する。

```
MISURA_TEST_POOLER_DATABASE_URL="postgresql+asyncpg://postgres.pooler-dev:postgres@127.0.0.1:54329/postgres" \
  uv run pytest -m integration tests/integration/test_db_pooler.py
```

| テスト | 確かめること |
| --- | --- |
| `test_short_sessions_run_concurrently_through_the_pooler` | 同時 60 個のセッションを 3 回流して、失敗 0(プールより多い数を、待たせて流せる) |
| `test_server_connections_stay_within_the_app_side_pool` | そのとき、DB の接続(`pg_backend_pid` の種類)が、`pool_size + max_overflow` 以下。**session モードは、接続を専有する、という性質の確認** |
| `test_a_connection_killed_while_idle_in_the_pool_is_replaced` | プールの接続を `pg_terminate_backend` で落としても、次の問い合わせが成功する |
| `test_without_pre_ping_a_killed_pooled_connection_fails_the_next_query` | **対照。** `pool_pre_ping` が無いと、同じ操作で失敗する(設定が効いていることの確認) |
| `test_a_transaction_local_setting_does_not_leak_to_the_next_transaction` | `set_config(…, true)` が、次のトランザクションに漏れない(RLS の前提) |

参照実装で、5 つすべて通ることを確認した。**既存の統合テスト(`tests/integration/`)も、プーラーの URL で流して、通ることを確かめる**(これは、実装のあと、あなたの環境で)。

### 3-4. migration と `pg_dump` は、プーラーのアプリ用の接続とは、分ける

- migration(`supabase db push` や SQL の適用)は、**直接の接続か、セッションモードのプーラー**で流す。transaction モードのプーラーでは、流さない(DDL とセッション状態)。
- アプリ(api と worker)も、セッションモードなので、同じ種類の URL を使える。ただし、**migration は、アプリの接続の数(2-6)を、使い切らないように、別の接続で、短く流す。**
- 本番の URL は、**この PR では、運用の文書に書くだけ**にする(デプロイを見送っているため、本番の URL は無い)。`docs/operations/` に、短い節を足す案。

### 3-5. 設定と文書

- `.env.example` に、プーラーの URL の例を、コメントで足す(ユーザー名は `[ロール].[ref]`、セッションモード)。
- 38 の 4-2 に、結果(ローカルのプーラーで確かめたこと、確かめられなかったこと)を記録する。
- ユーザー名の形式と、`config.toml` の設定を、この文書に反映する。

### 3-6. トランザクション境界の見直し(コードを読んで見つけた問題。別の PR にする)

#### 現状

`process_capture_job` は、`session_scope()` を **1 回**開き、その中で `service.process_capture(...)` を呼ぶ。`process_capture` の中では、次の処理が、**1 つのトランザクション**で行われる(`commit` は、`session_scope` の最後の 1 回だけ。リポジトリは `flush` のみ)。

```
begin(自動)
  SELECT  capture                                  ← 接続を借りる
  UPDATE  status: pending → processing             ← 行ロックを取る
  Jev で分類(外部 API、数秒)                       ← 接続とロックを握ったまま
  LLM で確認質問(外部 API、数秒。route によって)
  embedding(外部 API)
  UPDATE  complete_capture_classification
commit                                             ← ここで初めて、他から見える
```

`generate_digest_report_job` も、同じ形(`generate_report` の中で、要約の LLM を呼ぶ)。

**実際に動かして確かめた**(8 節の E4 と E5): 本物の `process_capture` を、ローカルの DB で動かし、分類の最中に、別の接続から状態を読んだ。結果は、`pending`(`processing` に見えない)。worker の接続は、`idle in transaction` で、直前の文は `UPDATE app.captures SET status=…`(行ロックを握っている)。

#### 問題 1: AI の待ちの間、接続と行ロックを握り続ける

AI の待ち時間の間、サーバーの接続と、行ロックを握り続ける。1 つの job で、数秒から、AI のタイムアウトまで(LLM は、既定で 30 秒)。worker の同時実行が増えると、アプリ側のプール(最大 5 本)を、AI の待ちで使い切り、api の問い合わせまで待たされる。**session モードでは、接続の数が少ないので、transaction モードより、影響が大きい。**

#### 問題 2: `recover_stalled_work` が、効かない(重要)

- `recover_stalled_work` は、`processing` のまま止まった行を拾う。**`pending` には触れない**(`recover_stalled_captures` の docstring と条件で確認した)。
- ところが、`processing` への更新は、完了と同じトランザクションの中にあり、commit されるまで、**他から見えない**。worker が途中で落ちると、rollback されて、行は `pending` に戻る。**`processing` のまま残ることは、無い。**
- arq の job が Redis に残っていれば、worker が落ちても、arq が、同じ job を再実行する(arq のソースで確認した: job は、完了するまでキューに残り、実行中の印(`in_progress` のキー)は、時間で消える。印が消えれば、別の worker が拾い、`job_try` が増える)。しかし、**Redis が空になる(Free の再起動など)と、job は失われ、Capture は `pending`、outbox は `published` のまま、誰も拾わない。**

つまり、38、39、40 に書いた「Redis が空になっても、10 分後に拾い直される」は、今の実装では、成り立たない(3 つの文書に、訂正を入れた)。空の Redis の試験は、現状では、失敗する見込み。

#### 方針の案

トランザクションを、**3 つに分ける。** AI の呼び出しの間は、接続を持たない。

```
tx1: claim     pending → processing(commit)         ← ここで processing が見える
(外部 API: 接続なし、ロックなし)
tx2: complete  結果を書き込み、completed(commit)
失敗したとき:
tx3: 非最終: processing → pending(同じ世代)       ← arq の再試行が、また claim できる
     最終  : processing → failed
```

**注意する点:**

- **再試行との整合:** 今は、失敗すると rollback で `pending` に戻るので、arq の再試行が、また `pending → processing` を取れる。分けると、失敗後も `processing` のままなので、**再試行の前に、`pending` に戻す**必要がある(tx3)。戻さないと、再試行が、何もせず終わる。
- **worker が、AI の途中で落ちたとき:** `processing` が残る。`recover_stalled_work` が、10 分後に、世代を上げて、`pending` に戻し、outbox を足す。**これが、本来の設計。** 空の Redis の試験も、通るようになる。
- **重複 job との整合:** 行ロックは、tx1 の間だけ。tx1 のあとは、`status = processing` が、重複を止める(別の job の `pending → processing` が、0 行になる)。
- **世代の守りは、変わらない。** 完了の書き込みは、世代を条件に持つ。
- **`updated_at`:** tx1 で、`now()` にする。`recover` は、これを見る。
- **サービスの API が変わる:** `process_capture` を、`claim`、`analyze`(AI。DB に触れない)、`complete` に分けるか、job の側で 3 つのセッションを使う。**サービスは、トランザクションを持たず、commit は、呼び出し側(`session_scope`)が行う**、という今の約束(`DigestService` の docstring)は、保つ。

**テストの案(私が書く。DB が要る):**

| テスト | 確かめること |
| --- | --- |
| `test_a_capture_is_visible_as_processing_while_the_classifier_runs` | 分類器の中で、別のセッションから、状態が `processing` に見える |
| `test_a_worker_that_dies_during_the_ai_call_leaves_the_capture_processing` | AI の呼び出しで落ちると(commit の前)、`processing` が残る |
| `test_recover_stalled_work_requeues_a_capture_left_processing_by_a_dead_worker` | そのあと、`recover` が、世代を上げて `pending` に戻し、outbox を足す |
| `test_a_retry_after_a_failed_attempt_can_claim_the_capture_again` | 非最終の失敗のあと、状態が `pending` に戻り、再試行が進む |
| `test_the_last_failed_attempt_marks_the_capture_failed` | 最終の失敗で、`failed` |
| `test_no_database_connection_is_held_while_the_ai_call_runs` | AI の呼び出しの間、接続を借りていない(プールの借用数で確認) |

**PR の分け方(推奨):** 3-2 から 3-5 を、1 つ目の PR(`feat/db-connection-for-pooler`)。3-6 は、**別の PR**(`refactor/short-capture-transactions` など)。理由は、(1) 3-6 は、振る舞い(再試行、復旧)を変える、(2) 設定の変更と、構造の変更を分けると、不具合の原因が分かりやすい、(3) 3-6 は、RLS(2c)の前に入れておくと、ロールの分離を、整った境界の上でできる。

**digest の job** は、同じ形に直す(`generate_report` を claim、要約、完了に分ける)。件数が少なく、優先度は、capture の次。

**api の側(確認した):** `get_session` は、リクエスト全体で 1 トランザクション。検索の `_rank_semantic` と `_rank_hybrid` は、先に `list_search_documents`(SQL)を実行し、そのあとで、検索語の embedding を作る(外部 API)。**そのため、embedding の呼び出しの間、接続を握っている。** 待ち時間は、数百 ms の見込みで、worker の AI(数秒)より短い。この PR では、直さない。先に embedding を作ってから、SQL を実行する順にすれば、握る時間を、なくせる(別の改善)。

### 3-7. 作業の順序

1. ブランチを作り、プーラーをローカルに立てる(3-1)
2. RED のテスト(3-2 の単体)を、私が書く → あなたが `engine.py` を実装する
3. 統合テスト(3-3)を、私が書く → ローカルのプーラーで流す。`pool_pre_ping` を外して失敗することも見る
4. 文書(3-4、3-5)
5. commit、PR。完了の条件(4)を確認
6. そのあと、3-6 を、別のブランチで

## 4. 完了の条件(この PR)

- [ ] 単体テストが通る(3-2)
- [ ] ローカルのプーラー(session モード)で、既存の統合テストと、新しい統合テストが通る(3-3)
- [ ] `pool_pre_ping` を外すと、対照のテスト以外の、死んだ接続のテストが失敗する(効いていることの確認。対照のテストが、これを担う)
- [ ] CI と同じコマンドが通る: `uv run --project apps/api ruff check --no-cache apps/api/src apps/api/tests scripts`、`ruff format --no-cache --check`、`uv run --project . ty check --project . src`(`apps/api` で)、pytest(`--ignore=tests/integration`)
- [ ] 38 の 4-2 に、結果を記録した(済み。2026-12-22)
- [ ] 3-6 の問題を、別の PR の予定として、38 の着手順序に足した

## 5. つまずいたときの症状

| 症状 | 考えられる原因 | 対処 |
| --- | --- | --- |
| `Tenant or user not found` | ユーザー名に、ref(tenant の id)が無い | `[ロール].[ref]` の形にする |
| `prepared statement "…" does not exist` / `already exists` | **transaction モードのプーラーに、つないでいる**(ポートが違う) | session モードの URL にする。戻す場合は、2-5 の設定 |
| `InterfaceError: connection is closed` | プールの接続が、死んでいる | `pool_pre_ping=True` を確認 |
| `remaining connection slots are reserved` / `too many clients` | 接続の数が、上限を超えた | 2-6 の式で、プロセスの数と、プールの大きさを確認 |
| 問い合わせが、待たされる | プールの接続を、長いトランザクションが握っている | 3-6 |
| 直接の接続では通り、プーラーで落ちる | transaction モードにつないでいる、または、プーラーの設定 | 2-4 の表で、該当を探す |

## 6. 用語集

- **接続プール:** DB の接続を、使い回す仕組み。
- **プーラー、プロキシ:** アプリと DB の間で、接続を束ねる中継。Supabase のものは Supavisor。PgBouncer も、同じ種類。
- **transaction モード:** トランザクションの間だけ、サーバーの接続を貸す方式。
- **session モード:** クライアントが接続している間、サーバーの接続を専有する方式。**この PR で使う。**
- **prepared statement:** サーバーに、先に準備させた SQL。名前で呼び出す。準備した接続の中だけで有効。
- **asyncpg:** PostgreSQL の、非同期のドライバ。
- **autobegin:** SQLAlchemy が、最初の SQL で、トランザクションを自動で始めること。
- **`NullPool`:** SQLAlchemy の、プールを持たない設定。transaction モードに戻すときに、使う。
- **`pool_pre_ping`:** プールから接続を出すとき、生きているかを確かめる設定。
- **RLS:** 行レベルの保護(Row Level Security)。2c で入れる。
- **outbox:** DB に書いた「あとで job にする」予約の行。

## 7. 参考

- SQLAlchemy 2.1 の asyncpg dialect の文書(「Prepared Statement Cache」と「Prepared Statement Name with PGBouncer」の節)。インストール済みの `sqlalchemy/dialects/postgresql/asyncpg.py` の docstring にある。
- Supabase の「Connect to your database」(接続方式、ポート、ユーザー名の形式)。
- このリポジトリ: [38](./38-production-infrastructure.md) の 4-2、[39](./39-second-opinion-review.md)、[40](./40-second-opinion-response.md)。

## 8. 実験の記録(2026-12-21 と 22)

E1 から E5 は、**transaction モード**で行った(2026-12-21)。E6 と E7 は、**session モード**で行った(2026-12-22)。ローカルの Supabase(Supavisor 2.9.12、`default_pool_size = 20`)と、asyncpg 0.31.0、SQLAlchemy 2.1.1 で行った。スクリプトは、作業用の一時フォルダにある(統合テストの元にする)。実験で作った行(テスト用のユーザーと Capture、ロール)は、実験の最後に削除した。

### E1. 設定ごとの、同時実行の結果

60 個のセッションを同時に、3 回(計 180 回)。1 回に 3 つの文(文の種類を変え、同じ文も繰り返す)。

| 接続先 | 設定 | 成功 | 失敗 |
| --- | --- | --- | --- |
| 直接(54322) | 既定(プール 2 + 3) | 180 | 0 |
| 直接 | `statement_cache_size=0` | 180 | 0 |
| 直接 | 2 つのキャッシュを 0 | 180 | 0 |
| 直接 | 2 つのキャッシュを 0 + 一意の名前 | 180 | 0 |
| 直接 | 推奨(`NullPool` + 3 つの設定) | 69 | 111(`too many clients already` など。**`NullPool` で、プーラーなしの直接の接続に、同時 60 件。DB の接続の上限を超えた**) |
| プーラー(54329) | 既定 | 50 | **130**(`prepared statement "__asyncpg_stmt_…__" does not exist`) |
| プーラー | `statement_cache_size=0` | 180 | 0 |
| プーラー | 2 つのキャッシュを 0 | 180 | 0 |
| プーラー | 2 つのキャッシュを 0 + 一意の名前 | 180 | 0 |
| プーラー | 推奨(`NullPool` + 3 つの設定) | 180 | 0 |

読み方: (1) 既定の設定は、プーラーで失敗する。(2) 推奨の設定は、プーラーで通る。(3) `NullPool` は、直接の接続では、DB の接続の上限に当たる。**プーラーを通すから、`NullPool` で使える**(プーラーが、サーバー側の接続を束ねる)。

### E2. custom ロールで、プーラーに接続する

`misura_runtime` を継承するロールを作り(`create role … login password … in role misura_runtime`)、`[ロール].pooler-dev` で、プーラーに接続した。`current_user` はそのロールで、`app.captures` を読めた。ロールは、実験のあとに削除した。

### E3. `set_config` と `SET` の違い

- `select set_config('app.user_id', 'user-A', true)`: 同じトランザクションの中では `'user-A'`、次のトランザクションでは `''`。**漏れない。**
- `set app.leak = 'x'`(セッション単位): 以後の 6 回のトランザクションの、すべてで `'x'` が見えた。**漏れる。**(同じサーバーの接続が、再利用されたため。2 つのトランザクションで、`pg_backend_pid` は同じだった。)
- RLS の設計(2c)は、`set_config(…, true)`(または `SET LOCAL`)だけを使う。

### E4. 外部の待ちの間、接続を握ると、どうなるか

50 個の job が、それぞれ 2 秒の外部の待ちを含む(プーラーの `default_pool_size` は 20)。

| | 全体の時間 | 失敗 |
| --- | --- | --- |
| 待ちを、トランザクションの中に置く(今の形) | 6.8 秒 | 0 |
| 待ちを、トランザクションの外に置く(3-6 の案) | 3.5 秒 | 0 |

待ちの間も、サーバーの接続を握るので、20 件ずつの波になる(3 波 x 2 秒)。外に出せば、接続は、待ちの間、他の job が使える。

### E5. 本物の `process_capture` を動かす

テスト用のユーザーと Capture を作り、分類器を、別の接続から状態を読む版に差し替えて、`session_scope` の中で `process_capture` を呼んだ。

| 確認 | 結果 |
| --- | --- |
| 分類の最中に、別の接続から見える状態 | `pending`(`processing` ではない) |
| 分類の最中の、worker の接続の状態 | `idle in transaction`(直前の文は `UPDATE app.captures SET status=…`) |
| commit の後 | `completed` |

**3-6 の問題 1 と問題 2 を、実際の動作で確認した。**

### E6. prepared statement のキャッシュを切ると、どれだけ遅くなるか(2026-12-22)

1 本の接続を使い回し、3 種類の問い合わせ(一覧、件数、ID 検索)を 1 組として 200 回流した。TCP の中継を挟み、遅延を足した。**往復の遅延が 10 ms なら、片道 5 ms。** ローカルの DB は、データが少ないので、サーバー側の解析と計画の時間は、差に出ない(未測定)。スクリプトは、作業用の一時フォルダにある(`bench.py`)。

1 組(3 問い合わせ)の、中央値:

| 往復の遅延 | 直接(キャッシュ有効) | 直接(キャッシュ無効) | session プーラー(キャッシュ有効) | session プーラー(キャッシュ無効) |
| --- | --- | --- | --- | --- |
| 0 ms | 1.8 ms | 3.5 ms | 2.2 ms | 5.4 ms |
| 10 ms | 65.6 ms | 141.8 ms | 66.9 ms | 147.2 ms |
| 30 ms | 169.6 ms | 370.5 ms | 172.6 ms | 376.3 ms |

transaction プーラー(キャッシュ無効)は、0 ms で 5.2 ms、10 ms で 147.9 ms、30 ms で 377.7 ms。

- 往復の回数は、問い合わせ 1 件あたり、キャッシュ有効で約 1.7 回、無効で約 3.7 回。**キャッシュを切ると、約 2 回増える**(SQLAlchemy の asyncpg が、prepare と execute を分けるため)。
- 往復 10 ms で、1 組あたり約 77 ms、往復 30 ms で約 200 ms、遅くなる。画面で問い合わせが 5 件あれば、100 ms から数百 ms。
- **session プーラーは、直接の接続とほぼ同じ**(往復 0 ms で +0.35 ms、10 ms で +1.3 ms)。
- Render と Supabase を、同じリージョン(Singapore)に置けば、往復は数 ms の見込み。差は小さくなるが、倍率は変わらない。

### E7. session モードのプーラーで、確かめたこと(2026-12-22)

| 確認 | 結果 |
| --- | --- |
| 既定の設定(プール 2 + 3、キャッシュ有効)で、同時 60 個を 3 回(計 180) | **失敗 0**。DB の接続(`pg_backend_pid` の種類)は、5(= 2 + 3) |
| プールの接続を `pg_terminate_backend` で落とし、次の問い合わせ(`pool_pre_ping` なし) | `InterfaceError: connection is closed` |
| 同じ操作(`pool_pre_ping=True`) | 成功 |
| セッション単位の `SET` | 同じクライアントの接続の、次の使用でも残る(`'v'`)。**プールを使う限り、セッション単位の状態は、次の利用者に漏れうる。RLS では、`set_config(…, true)` だけを使う** |

### まだ確かめていないこと

- 本番の Supabase のプーラー(ホスト、ユーザー名の `ref`)。デプロイの時期に確かめる。
- Supavisor の、ほかのバージョンでの動作。
- Redis が空のときの、arq と outbox の、実際の復旧(3-6 の修正のあとに試す)。
- 本番の Supabase の、セッションモードのプーラーの、接続の数の上限(既定 15 の見込み)。
- サーバー側の解析と計画の時間(データが増えたとき。pgvector の検索を含む)。
