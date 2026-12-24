# ガイド: 行レベルセキュリティ(RLS)の導入(着手順序 2c)

2026-12-24。ブランチは `feat/rls`。[38](./38-production-infrastructure.md) の着手順序の 2c にあたる。このガイドは、**背景、技術の説明、設計、作業の手順、確認すること**をまとめる。`src/` は、これまでどおり、あなたが書く。私は、RED のテストと、計画、レビューを出す。ガイドの形は、[テンプレート](../templates/guide-template.md)に従う。

## 0. このガイドの読み方

- **1 と 2 は、背景と技術の説明。** 作業の前に、読む。**2-4(BYPASSRLS は、ロールの所属で継承されない)は、参照実装で、実際に引っかかった落とし穴。** 先に読む。
- **3 が、設計。** ロール、policy、アプリの変更、ローカルの設定。
- **4 が、作業の手順とテスト。** 5 は、完了のチェックリスト。6 は、つまずいたときの症状。7 は、用語集。9 は、実験の記録。
- 確かめていないことは、「未確認」と書く。**ホスティング先(Supabase の本番)で、BYPASSRLS のロールを作れるかは、未確認**(3-2 と 3-5)。

## 1. 背景

### 1-1. なぜ、この作業をするのか

- **アプリの `user_id` の条件を 1 か所忘れると、他人の行が見える。** 今の防御は、すべてのクエリに `user_id` を条件として入れる、アプリの規律だけ。DB は、どの行を誰に見せてよいかを知らない。
- **RLS は、規律の外側の、2 つ目の防御になる。** DB が、行ごとに「この接続の利用者の行か」を確かめる。アプリが条件を忘れても、他人の行は返らない。
- **決定の根拠:** [38](./38-production-infrastructure.md) の 4-10(2026-12-21、セカンドオピニオンへの対応)。「api は RLS が効くロール、worker は RLS を迂回するロール。api は、トランザクションの先頭で `set_config` を呼ぶ。設定が無ければ、行は見えない。アプリの `user_id` の条件と、分離のテストも残す。新しい表は、最初から RLS 付きで作る」。**利用者の渡し方は、38 の `app.user_id` から、Supabase の `auth.uid()`(`request.jwt.claims`)に変えた**(2026-12-24。理由は 3-6。38 の記述は、実装のときに直す)。
- **前提:** 2b2([42](./42-guide-short-capture-transactions.md))で、トランザクションが短く、整った。`set_config(…, true)` は、トランザクションの中だけ有効なので、境界が整っているほど、確かめやすい。
- **この作業が、何の前提か:** 4b(AI 使用量の記録。新しい表を、最初から RLS 付きで作る)。

### 1-2. 今の実装(コードとローカルの DB で確認した)

| 場所 | 内容 |
| --- | --- |
| `supabase/roles.sql` | `misura_runtime`(ログイン不可、`noinherit`)と、`misura_runtime_user`(ログイン可、`inherit`)。`misura_runtime_user` が、`misura_runtime` に所属する。**パスワードは、ここに書かない**(外で設定する) |
| `supabase/migrations/*.sql` | 8 つの表(`profiles`、`captures`、`outbox_events`、`capture_scenarios`、`capture_embeddings`、`digest_reports`、`capture_term_sets`、`capture_terms`)。**すべて `user_id` を持つ**(`profiles` は主キーが `user_id`)。`misura_runtime` に `select, insert, update, delete` を与えている。**RLS は、どの表でも無効**(ローカルの DB で、`relrowsecurity = false` を確認した) |
| `app.create_auth_profile()`(トリガー) | `auth.users` への insert で、`app.profiles` に行を足す。`security definer`、`search_path = ''`。所有者(`postgres`)の権限で動く |
| `db/session.py` | `session_scope()`(commit か rollback まで面倒を見る)と、`get_session()`(`session_scope()` を、FastAPI の依存として包む)。**利用者を、DB に伝える処理は、無い** |
| `api/dependencies.py` | `get_principal`(JWT を検証して、`Principal(user_id, permissions)` を返す) |
| `modules/captures/router.py`、`modules/digests/router.py` | `_get_capture_service`、`_get_digest_service` が、`Depends(get_session)` で session を受ける。**DB に触れる経路は、この 2 つの依存だけ**(`get_session` を使うのは、ここだけ) |
| `jobs/*` | `session_scope()` を直接使う。`relay_outbox_events`、`recover_stalled_work`、`run_daily_digest`(`list_active_users`)は、**複数の利用者をまたぐ** |
| ローカルの `.env.local` | `MISURA_DATABASE_URL` は、`postgres`(RLS を迂回する)で接続している。**今のローカルの api は、RLS が効くロールでは動いていない** |
| CI の `database` job | `scripts/verify_migration.sh` が、素の Postgres に、`roles.sql` と、全 migration と、`supabase/tests/*.verify.sql` を流す |

### 1-3. 問題の整理

- **問題 1:** DB が、利用者の分離を保証しない。アプリの規律に、すべてを頼る。
- **問題 2:** api と worker が、同じ権限のロールで動く。api の環境変数が漏れると、全利用者の行を、読み書きできる(38 の 4-2 でも、api と worker でロールとパスワードを分ける、と決めた)。
- **問題 3:** ローカルの api が、RLS を迂回するロールで動くので、RLS を入れても、ローカルで気づけない。ローカルでも、本番と同じロールで動かす必要がある。

## 2. 技術の説明

### 2-1. RLS とは

表ごとに、`alter table … enable row level security` で有効にする。有効にすると、**policy が許す行だけ**が、select、insert、update、delete の対象になる。

- policy が 1 つも無い(または、当たらない)と、**行は 1 件も見えず、書けない**(エラーにはならない。0 行)。
- `using (条件)`: 見える行、更新と削除の対象になる行を決める。
- `with check (条件)`: 追加、更新で、**書き込んだあとの行**が満たすべき条件。満たさなければ、`new row violates row-level security policy` のエラー。
- 他人の行の update と delete は、`using` に当たらないので、**エラーにならず 0 行**。他人の `user_id` での insert は、`with check` に当たらないので、**エラー**。

### 2-2. 利用者を、DB に伝える: `set_config` と `auth.uid()`

`select set_config('request.jwt.claims', '{"sub": "<uuid>"}', true)` は、その **transaction の間だけ**有効な設定を作る。Supabase が提供する関数 `auth.uid()` が、この設定の `sub` を読んで、利用者の uuid を返す。policy は、`auth.uid()` で、行の持ち主を判定する。

- `request.jwt.claims` は、Supabase の PostgREST(Data API)が、JWT の中身を DB に渡すときの設定名。**このプロジェクトの api は、PostgREST を通らない**ので、JWT を検証した api が、同じ名前の設定を、自分で作る。

- **第 3 引数は、必ず `true`。** `false` だと、セッション(プールの接続)に残る。接続が、次の別の利用者のリクエストに使い回されて、**前の利用者の設定が漏れる**(41 の 2 節で、session モードでは、接続が使い回されることを書いた)。
- `SET` や `SET LOCAL` の文ではなく、`set_config` を使うのは、値を、パラメータとして渡せる(SQL インジェクションを避ける)ため。
- 値は、`json.dumps({"sub": str(user_id)})` のように、JSON の文字列を作って、パラメータで渡す。文字列を連結して、SQL に埋め込まない。

### 2-3. 「設定が空」の落とし穴(空文字)

`set_config(…, true)` を呼んだ transaction が終わると、その設定は、**未設定(NULL)ではなく、空文字 `''` に戻る**(同じ接続の、次の transaction で、`current_setting('request.jwt.claims', true)` が `''` を返す。ローカルの Supabase で確かめた。9 節)。

- 自分で `current_setting(...)::uuid` と書くと、`''::uuid` で、**「invalid input syntax for type uuid」のエラー**になる。利用者が設定されていないリクエストで、500 になる。
- **`auth.uid()` は、`nullif(..., '')` で、この空文字を NULL にする**(Supabase の定義。ローカルで確かめた)。`user_id = NULL` は、どの行にも当たらない(**閉じる向きに失敗する**)。自作の関数は、要らない。
- テスト: `test_the_user_setting_does_not_leak_to_the_next_transaction`(統合)と、`rls.verify.sql` の 2 と 4-4。

### 2-4. BYPASSRLS は、ロールの所属で、継承されない

**これは、参照実装で、実際に引っかかった。**

- PostgreSQL のロールの**権限**(表の select など)は、所属(`grant A to B`)で、`inherit` なら引き継がれる。
- **ロールの属性**(`LOGIN`、`SUPERUSER`、`CREATEDB`、**`BYPASSRLS`** など)は、**所属では引き継がれない**。
- そのため、`misura_worker`(グループ)に `bypassrls` を付けて、`misura_worker_user`(ログインのロール)を所属させても、**ログインのロールは、RLS を迂回できない**。worker が、0 行しか見えなくなる。
- 直し方: `bypassrls` を、**アプリが接続するログインのロール(`misura_worker_user`)に付ける**。表の権限は、グループ(`misura_worker`)に与えて、継承させる。
- 確かめ方: `supabase/tests/rls.verify.sql` の 4-5 は、`set role misura_worker_user`(ログインのロール)で確かめる。グループだけに付けた版では、この検証が落ちることを確かめた(9 節)。

### 2-5. policy の書き方と、性能

```sql
create policy captures_owner on app.captures
  for all to misura_runtime
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));
```

- **`(select auth.uid())` と、`select` で包む。**(Supabase の資料も、この書き方を勧めている) 包むと、PostgreSQL は、行ごとに関数を呼ばず、1 回だけ評価する(initplan)。包まないと、行の数だけ呼ぶ。
- 索引: どの表も、`user_id` で始まる索引か、主キーを持つ(`ix_captures__user_id_created_at`、`ix_capture_embeddings__user_id`、`ix_capture_term_sets__user_id` など)。policy の条件が、既存の索引に載る。実測は、未確認(3-4)。
- `for all to misura_runtime` は、policy が、`misura_runtime` に所属するロール(`misura_runtime_user`)に効く。`to public` にしない(`anon` や `authenticated` に、意図せず効かないように)。
- **`misura_runtime` に、`auth` スキーマの `usage` は、与えない(与えられない)。** policy の中の `auth.uid()` の呼び出しは、関数の `execute` の権限だけで動く(`execute` は、既定で全員にある)。ローカルの Supabase で、`usage` なしで動くことを確かめた(9 節)。`postgres` は、`auth` スキーマの `usage` に、付与の権限を持たない(付与しても、効かない)。

### 2-6. 所有者と `FORCE ROW LEVEL SECURITY`

表の所有者(`postgres`)は、RLS の対象外(`BYPASSRLS` 属性を持つ)。`force row level security` は、所有者にも RLS を適用するが、**`BYPASSRLS` 属性を持つロールには、効かない**。このプロジェクトは、migration とトリガー(`create_auth_profile`)を、所有者で動かすので、**`force` は使わない**。

## 3. 設計

### 3-1. 方針

```
api (misura_runtime_user)                       worker (misura_worker_user)
  │ リクエスト                                    │ job
  │ 1. get_principal(JWT)で user_id               │ session_scope()  ← 利用者を設定しない
  │ 2. get_user_session:                          │ BYPASSRLS の属性で、全行が見える
  │    session_scope(user_id=...)                 │ (relay、recover、定期バッチは、
  │    └ 先頭で set_config(                       │  利用者をまたぐ)
  │        'request.jwt.claims', {sub}, true)     │
  │ 3. policy が、user_id = auth.uid()            │
  └────────────────────────────────────────────────┘
```

- **api:** RLS が効くロール。リクエストの transaction の先頭で、利用者を設定する。設定が無ければ、1 行も見えない。
- **worker:** RLS を迂回するロール。job は、複数の利用者の行を、まとめて扱う(outbox の中継、止まった行の回復、定期バッチ)。**worker の利用者ごとの分離は、この PR では、しない**(job が、行から `user_id` を読んで動くため。必要になったら、別の PR)。
- **アプリの `user_id` の条件は、残す。** RLS は、2 つ目の防御。条件が消えても、RLS が守る。逆に、RLS の設定を忘れても、条件が守る(閉じる向きに失敗する)。

### 3-2. ロール(`supabase/roles.sql`)

| ロール | 属性 | 役割 |
| --- | --- | --- |
| `misura_runtime` | nologin、noinherit(既存) | api の表の権限を持つグループ。policy の `to` の宛先 |
| `misura_runtime_user` | login、inherit(既存) | api が接続する。`misura_runtime` に所属 |
| `misura_worker`(新規) | nologin、noinherit | worker の表の権限を持つグループ |
| `misura_worker_user`(新規) | login、inherit、**bypassrls** | worker が接続する。`misura_worker` に所属。**`bypassrls` は、ここに付ける**(2-4) |

- 既存と同じく、`roles.sql` は、冪等(何回流しても同じ)。パスワードは、ここに書かない。
- **BYPASSRLS のロールを、Supabase の本番で作れるかは、未確認。** `postgres`(Supabase の管理ロール)は、superuser でない。ローカルの Supabase では、`postgres` が作れることを確かめた(9 節)。本番の Supabase で、`create role … bypassrls` が通るかは、デプロイの時期(38 の着手順序 7)に確かめる。
- **作れなかったときの代案(B):** `bypassrls` を使わず、`misura_worker` に、全行を許す policy(`for all to misura_worker using (true) with check (true)`)を、表ごとに足す。権限は、同じ「全行」になる。振る舞いは変わらないので、**このガイドのテストは、どちらの方式でも通る**(属性でなく、振る舞いで確かめている)。38 の決定(迂回する)は、A として実装し、作れないと分かった時点で、B に替える。

### 3-3. migration(`supabase/migrations/<日時>_row_level_security.sql`)

1. `grant usage on schema app to misura_worker`。(利用者を返す関数は、作らない。Supabase の `auth.uid()` を使う。)
3. 8 つの表それぞれに:
   - `alter table app.<表> enable row level security`
   - `grant select, insert, update, delete on app.<表> to misura_worker`
   - policy `<表>_owner`(2-5 の形。`auth.uid()`)
4. **migration では、ロールを作らない。** ロールは、`roles.sql`(migration の前に流す)。既存の方針と同じ。
5. `anon` と `authenticated` は、すでに権限が無い。policy も付けない(RLS が有効で、policy が無いので、さらに閉じる)。

### 3-4. アプリの変更

| 場所 | 変更 |
| --- | --- |
| `db/session.py` の `session_scope` | 引数 `user_id: UUID | None = None`(キーワード専用)を足す。値があれば、`yield` の前に、`select set_config('request.jwt.claims', :claims, true)` を実行する。`:claims` は、`json.dumps({"sub": str(user_id)})`。None なら、何もしない(worker) |
| `api/dependencies.py` | `get_user_session(principal: Principal = Depends(get_principal))` を足す。`session_scope(user_id=principal.user_id)` を開いて、yield する |
| 2 つの router | `_get_capture_service` と `_get_digest_service` の `session` を、`Depends(get_user_session)` にする |
| `get_session` | 使わなくなる。**消す**(残すと、利用者を設定しない session を、つなぎ間違える余地が残る)。`tests/integration/test_db_session.py` の 2 つの試験は、`session_scope()` で書き直す |
| `jobs/*` | 変更なし(`session_scope()` のまま。worker のロールで接続する) |

- 利用者を設定する文は、transaction の最初の 1 文(SQLAlchemy は、最初の文で、transaction を始める)。
- **性能の影響:** リクエストごとに、1 回の往復(`set_config`)が増える。ローカルで、数百マイクロ秒の見込み。実測は、未確認(4-1 の 8)。

### 3-5. 接続先の設定

- **本番(ホスティング):** api と worker は、別のサービス。それぞれ、`MISURA_DATABASE_URL` に、自分のロールの URL を持つ。コードの変更は無い。**worker の URL(と、そのパスワード)は、api の環境変数に入れない**(api の環境変数が漏れても、RLS を迂回できないように。38 の 4-2)。
- **ローカル:** `.env.local` は、api と worker で共有される。次の 3 つを持つ。

| 環境変数 | ロール | 使うもの |
| --- | --- | --- |
| `MISURA_DATABASE_URL`(今のまま) | `postgres`(RLS を迂回) | 既存の統合テスト(利用者の文脈なしで、行を作る)、`just` 以外の手動操作 |
| `MISURA_API_DATABASE_URL`(新規) | `misura_runtime_user` | `just dev-api` が、`MISURA_DATABASE_URL` として、api に渡す。RLS の統合テスト |
| `MISURA_WORKER_DATABASE_URL`(新規) | `misura_worker_user` | `just dev-worker` が、`MISURA_DATABASE_URL` として、worker に渡す。RLS の統合テスト |

  プロセスの環境変数は、`.env.local` より優先される。`justfile` の `dev-api` と `dev-worker` に、`MISURA_DATABASE_URL="$MISURA_API_DATABASE_URL"` のような上書きを足す(`.env.local` の値は、`just` が読めないので、`set dotenv-path` か、`bash -c 'set -a; source .env.local; …'` で渡す。方法は、実装のときに決める)。
- プーラー経由の URL の形は、`[ロール].pooler-dev`(41 の 3-1)。直接の接続(`54322`)でも、ロールは同じ。

### 3-6. 検討した案

| 案 | 内容 | 採用しない理由 |
| --- | --- | --- |
| A(採用) | api は RLS が効くロール、worker は BYPASSRLS のログインロール。`request.jwt.claims` を `set_config` で渡し、policy は `auth.uid()` で判定する | |
| B(代案) | worker は、全行を許す policy で通す | 本番で A が作れなかったときの代案(3-2)。A が作れるなら、policy が増えないぶん、A が簡単 |
| C | api も worker も、利用者ごとに `set_config` する(worker は、job の `user_id` を使う) | relay と回復が、複数の利用者をまたぐので、結局、迂回するロールが要る。job ごとの設定は、効果が小さく、変更が広い |
| D | 独自の設定名(`app.user_id`)と、自作の関数(`app.current_user_id()`)を使う(最初の案。38 の 4-10) | 素の Postgres でも動くのが利点。だが、ローカルも本番も Supabase の Postgres で、すでに `auth.users` に結びついている。`auth.uid()` に合わせれば、自作の関数と、空文字の扱いが要らず、policy が Supabase の資料と同じ形になる。将来、Supabase の Storage や Realtime を使うときも、同じ考え方が通る。費用は、CI の素の Postgres に、`auth.uid()` の写しを置くこと(`scripts/verify_migration.sh`。写した定義は、ローカルの Supabase のもの) |
| E | `current_setting(...)::uuid` を、そのまま policy に書く | 空文字で、uuid 変換のエラーになる(2-3)。`auth.uid()` は、この処理を持つ |
| F | Supabase の `authenticated` ロールで接続し、JWT をそのまま渡す(PostgREST と同じ形) | api が JWT を検証済みなので、DB に、もう一度渡す必要は無い。`sub` だけを、`request.jwt.claims` に入れて渡す(A) |

### 3-7. 振る舞いの変化

- **利用者に見える変化は、無い。** 同じリクエストは、同じ結果を返す。
- **失敗の向きが変わる:** `set_config` を忘れた経路は、他人の行が見える代わりに、**何も見えない**(エラーにはならない)。気づきにくい。そのため、2 つの router が `get_user_session` につながっていることを、テストで確かめる(4-2)。
- **新しい表:** 最初から、RLS と policy を付ける。`supabase/tests/rls.verify.sql` の最初の確認が、RLS を忘れた表を見つけて、CI が落ちる。

## 4. 作業

### 4-1. 手順

1. **ブランチ:** `feat/rls`(作成済み)。
2. **RED のテスト(私が書いた):** 4-2 のとおり。`scripts/verify_migration.sh` に、`auth.uid()` の写しを足した(CI の素の Postgres に、`auth.uid()` が無いため)。
3. **ロール(あなた):** `supabase/roles.sql` に、`misura_worker`(nologin、noinherit)と、`misura_worker_user`(login、inherit、**bypassrls**)を足す。冪等にする。確かめ: `bash scripts/verify_migration.sh`。
4. **migration(あなた):** 3-3 のとおり。確かめ: 同じスクリプトで、`rls.verify.sql` が通る。
5. **アプリ(あなた):** 3-4 のとおり。`session_scope` の `user_id`、`get_user_session`、2 つの router、`get_session` の削除。確かめ: `uv run pytest tests/test_user_session.py`。
6. **ローカルの DB(あなた):** ロールと migration を適用し、パスワードを設定し、`.env.local` に URL を足す(4-3)。
7. **統合テスト:** `tests/integration/test_rls_isolation.py` が通る。**既存の統合テストも、通ること**(`MISURA_DATABASE_URL` を、`postgres` のまま使う)。
8. **ローカルで、動かして確かめる(あなたと私):** `just dev-api` と `just dev-worker`(新しいロール)で、Capture を作り、処理が `completed` まで進む。画面の一覧が、自分の行だけを返す。api が、RLS のロールで動くことを、`select current_user` などで確かめる。1 リクエストあたりの時間の変化を測る(任意)。
9. **文書:** 38 の 2c の行と、4-2 の「RLS は使わず」(92 行目)を直す。38 の 4-10 の `set_config('app.user_id', …)` と、102 行目の記述は、`request.jwt.claims` と `auth.uid()` に直す。

### 4-2. テスト(書いた。2026-12-24)

今は、migration と `get_user_session` が無いので、**SQL の検証は、最初の確認で落ち、単体テストは 6 件、統合テストは、新しいロールが無いため、環境変数があれば落ちる**。

**参照実装で、すべて通ることを確認した**(使い捨ての Postgres で、SQL の検証と、統合テストの全件。単体テストは、`session_scope` の修正が要るので、参照実装では確かめていない)。参照実装は、確認のあとに元へ戻した。

| ファイル | 内容 |
| --- | --- |
| `supabase/tests/rls.verify.sql`(CI の `database` job) | (1) `app` スキーマの全部の表が、RLS つきで、`misura_runtime` への policy を持つ(新しい表の、RLS の付け忘れを見つける)。(2) `auth.uid()` が、`request.jwt.claims` が空でも例外にならず NULL。設定した `sub` を返す。(3) `misura_worker` と `misura_worker_user` がある。api のロールは、RLS を迂回できない。(4) 利用者 A と B の行を作り、**A として**: 自分の行だけが見える(4 つの表)、他人の行は、更新も削除もできない(0 行)、他人の `user_id` では、足せない。設定が空なら、1 行も見えない。**worker のログインのロールは**、設定なしで、全員の行が見え、更新できる。最後に、すべて rollback する |
| `tests/test_user_session.py`(単体) | `session_scope(user_id=…)` が、`yield` の前の最初の 1 文で、`set_config('request.jwt.claims', <`sub` に利用者の id を持つ JSON>, true)` を実行する(第 3 引数が `true`)。`user_id` が無ければ、何も設定しない(worker)。失敗時は、rollback して、再送出する。`get_user_session` が、認証した利用者の `user_id` で、scope を開く。`get_user_session` が、`get_principal` に依存する。**2 つの router が、`get_user_session` につながっている**(つなぎ間違えると、何も見えなくなる) |
| `tests/integration/test_rls_isolation.py`(統合。`MISURA_API_DATABASE_URL`、`MISURA_WORKER_DATABASE_URL` が無ければ飛ばす) | api のロールは、RLS を迂回できない。利用者 A は、4 つの表で、自分の行だけが見える。id を指定しても、他人の行は見えない。他人の行は、更新も削除もできない。他人の `user_id` では、足せない(`row-level security` のエラー)。設定が無ければ、1 行も見えず、エラーにもならない。**同じ接続の、次の transaction では、設定が空になり、エラーにならず、1 行も見えない(2-3)。** アプリの `session_scope(user_id=…)` を、本物のロールで動かす。worker のロールは、設定なしで、全員の行が見え、更新できる |

流し方:

- SQL の検証: `bash scripts/verify_migration.sh`(Docker が要る。CI と同じ)
- 単体: `cd apps/api && uv run pytest tests/test_user_session.py`
- 統合: `cd apps/api && uv run pytest -m integration tests/integration/test_rls_isolation.py`(ローカルの Supabase に、ロールと migration を適用したあと)

### 4-3. ローカルの DB への適用(手順 6)

```bash
# 1. ロール(冪等)。supabase_admin でなく、postgres で流す
docker exec -i supabase_db_misura psql -U postgres < supabase/roles.sql

# 2. migration を適用する(履歴に追加。データは消さない)
supabase migration up    # 使えなければ: docker exec -i supabase_db_misura psql -U postgres < supabase/migrations/<日時>_row_level_security.sql

# 3. パスワードを設定する(ローカルだけ。値は、自由)
docker exec supabase_db_misura psql -U postgres -c \
  "alter role misura_runtime_user password '<api 用>'; alter role misura_worker_user password '<worker 用>';"
```

`.env.local` に足す(プーラー経由の例。直接なら、ホストとポートを `127.0.0.1:54322`、ユーザー名の `.pooler-dev` なし):

```
MISURA_API_DATABASE_URL=postgresql+asyncpg://misura_runtime_user.pooler-dev:<api 用>@127.0.0.1:54329/postgres
MISURA_WORKER_DATABASE_URL=postgresql+asyncpg://misura_worker_user.pooler-dev:<worker 用>@127.0.0.1:54329/postgres
```

**注意:** `.env.local` は、コミットしない(すでに、`.gitignore` の対象のはず。確認する)。

## 5. 完了の条件

- [x] `bash scripts/verify_migration.sh` が通る(`rls.verify.sql` を含む)
- [x] 単体テストが通る(`tests/test_user_session.py` を含む)
- [x] ローカルで、`test_rls_isolation.py` が通る。**既存の統合テストも通る**
- [x] CI と同じコマンドが通る: `uv run --project apps/api ruff check --no-cache apps/api/src apps/api/tests scripts`、`ruff format --no-cache --check`、`uv run --project . ty check --project . src`(`apps/api` で)、pytest(`--ignore=tests/integration`)
- [ ] (api は確認済み。worker は未確認)ローカルの api と worker が、新しいロール(`misura_runtime_user`、`misura_worker_user`)で、動いて、Capture が `completed` まで進む(4-1 の 8)
- [x] `get_session` を消し、使っていた試験を書き直した
- [x] 38 の 2c の行と、4-2 の「RLS は使わず」を直した
- [ ] 本番の Supabase で、BYPASSRLS のロールが作れるか: **デプロイの時期に確かめる**(未確認のまま、記録する)

## 6. つまずいたときの症状

| 症状 | 考えられる原因 | 対処 |
| --- | --- | --- |
| worker が、0 行しか見えない | `bypassrls` を、グループ(`misura_worker`)に付けた。属性は継承されない(2-4) | `misura_worker_user`(ログインのロール)に付ける |
| api が、どの一覧も、空を返す | `get_user_session` でなく、利用者を設定しない session を使っている。または `set_config` の第 3 引数が `false` ではなく、設定が別の transaction | router の依存を確認。`session_scope(user_id=…)` が、最初の文で設定しているか |
| 利用者が設定されていないリクエストで、500(invalid input syntax for type uuid) | policy が、`current_setting(...)::uuid` を、そのまま使っている | `auth.uid()`(空文字を NULL にする)を使う(2-3) |
| api が、どの一覧も、空を返す(設定はしている) | claims の JSON が、`sub` のキーを持たない。または、JSON として不正 | `{"sub": "<uuid>"}` の形か確認する。`select auth.uid()` を、同じ transaction で試す |
| 別の利用者のリクエストで、前の利用者の行が見える | `set_config` の第 3 引数が `false`(セッションに残る) | `true` にする(2-2) |
| 既存の統合テストが、突然、0 行しか見えず落ちる | `MISURA_DATABASE_URL` を、`misura_runtime_user` に替えた | `MISURA_DATABASE_URL` は、`postgres` のまま。api 用の URL は、`MISURA_API_DATABASE_URL`(3-5) |
| `must be superuser to create bypassrls users` | ホスティング先で、BYPASSRLS のロールを作れない | 代案 B(3-2) |
| `permission denied for table …` | 新しい表の権限(`grant`)を、`misura_worker` に与え忘れた | migration に、`grant … to misura_worker` を足す |
| 新しい表を足した PR で、CI の `database` job が落ちる | RLS か policy を付け忘れた(`rls.verify.sql` の最初の確認) | 表に、`enable row level security` と policy を足す |
| トリガー(`create_auth_profile`)が、RLS で失敗する | トリガーの関数の所有者が、RLS を迂回できない | 所有者は、`postgres`(BYPASSRLS を持つ)。`force row level security` を、使っていないか確認(2-6) |

## 7. 用語集

- **RLS(行レベルセキュリティ):** 表の行ごとに、見られるか、書けるかを、policy で決める仕組み。
- **policy:** RLS の規則。`using`(見える行)と `with check`(書ける行)。
- **BYPASSRLS:** ロールの属性。持つロールは、RLS を迂回する。所属では、継承されない。
- **`set_config(name, value, is_local)`:** 設定を変える関数。`is_local = true` は、transaction の間だけ有効。
- **`auth.uid()`:** Supabase の関数。`request.jwt.claims` の `sub` を、uuid で返す。設定が空なら、NULL。
- **`request.jwt.claims`:** PostgREST が、JWT の中身を DB に渡すときの設定名。このプロジェクトは、api が同じ名前で渡す。
- **GUC:** PostgreSQL の設定変数。`request.jwt.claims` のような、名前に `.` を含む、独自の名前も作れる。
- **initplan:** 行ごとでなく、1 回だけ評価される部分問い合わせ。
- **ロールの所属(membership):** `grant A to B`。権限は継承されるが、属性は継承されない。
- **security definer:** 関数を、呼んだ人でなく、所有者の権限で動かす指定。
- **Principal:** このプロジェクトの、認証済みの利用者(`user_id` と permissions)。

## 8. 参考

- このリポジトリ: [38](./38-production-infrastructure.md) の 4-2 と 4-10、[39](./39-second-opinion-review.md)、[40](./40-second-opinion-response.md)、[41](./41-guide-db-connection-for-pooler.md)(ロールとプーラー)、[42](./42-guide-short-capture-transactions.md)(短い transaction)。
- PostgreSQL の文書: 「Row Security Policies」、「CREATE ROLE」(`BYPASSRLS` の属性)、「Role Membership」(属性と権限の継承の違い)、「Setting Configuration Parameters」(`set_config`)。
- Supabase の文書: 「Roles, superuser access and unsupported operations」(`postgres` が superuser でないこと。BYPASSRLS の作成の可否は、記載を確認できなかった)。

## 9. 実験の記録(2026-12-24)

使い捨ての Postgres(`pgvector/pgvector:pg17`、CI の `verify_migration.sh` と同じ image)で、**参照実装**(ロール、migration)を一時的に作り、テストが、正しく書けているかを確かめた。確認のあとは、すべて削除した(リポジトリには、残っていない)。

最初は、独自の設定名(`app.user_id`)と自作の関数で書いた。**同じ日に、`auth.uid()` に合わせる形に直し、下の確認を、すべてやり直した**(自作の関数 `app.current_user_id()` は、無くなった)。

| 確かめたこと | 結果 |
| --- | --- |
| 参照実装なしで、`verify_migration.sh` を流す | `rls.verify.sql` の最初の確認で落ちる(RLS が無効の表が、8 つ並ぶ)。RED |
| 参照実装ありで、`verify_migration.sh` を流す | すべて通る |
| 参照実装ありで、`test_rls_isolation.py` を流す | 12 件のうち 11 件が通る。残る 1 件は、`session_scope(user_id=…)` が無いための失敗(あなたの実装の範囲) |
| `bypassrls` を、グループにだけ付けた版 | `rls.verify.sql` の 4-5 が「worker が、2 人分の captures を見られない」で落ちる(2-4)。テストが、この落とし穴を検出できる |
| `set_config(…, true)` の transaction が終わったあと、同じ接続での設定 | **空文字**になる(NULL ではない)。ローカルの Supabase で、`begin; select set_config('app.zz','v',true); commit;` のあとに、`current_setting('app.zz', true)` が `''` を返すことを確かめた(2-3) |
| ローカルの Supabase の `auth.uid()` の定義 | `coalesce(nullif(current_setting('request.jwt.claim.sub', true), ''), (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub'))::uuid`。`misura_runtime` は、`execute` できる |
| `auth` スキーマの `usage` を、`misura_runtime` に与えられるか | **与えられない。** `postgres` は、`auth` の `usage` を持つが、付与の権限が無い(`grant` が、黙って効かない)。ただし、policy の中の `auth.uid()` は、`usage` なしで動く(`misura_runtime` として、利用者 A の claims で 1 行、空の claims で 0 行を確かめた。transaction の中で試して、rollback した) |
| ローカルの Supabase で、`postgres` が `create role … bypassrls` を作れるか | 作れた(トランザクションの中で試して、rollback した)。`postgres` は、`rolsuper = f`、`rolbypassrls = t`、`rolcreaterole = t` |
| ローカルの Supabase の、現在のロールと RLS | `misura_runtime`、`misura_runtime_user` がある。`app` スキーマの 8 つの表は、すべて `relrowsecurity = f` |
| ホスティング先の Supabase で、BYPASSRLS のロールを作れるか | **未確認。** 検索では、確かな記述を見つけられなかった。`postgres` は superuser でなく、`supabase_admin` が、唯一の superuser、という記述はある |

テストの作成の途中で、2 つのミスを直した(記録しておく)。

- 統合テストの、`outbox_events` の件数が、capture の分だけだと思い込んでいた(digest の生成の依頼も、同じ表に入るので、1 人あたり 2 件)。
- 既存の `tests/test_job_logging.py` を、一度、上書きして、3 件の試験を消した。すぐに戻して、追記の形にした。
