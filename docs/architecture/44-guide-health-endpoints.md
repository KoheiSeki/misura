# ガイド: `/health/live` と `/health/ready`(着手順序 2)

2026-12-25。ブランチは `feat/health-endpoints`。[38](./38-production-infrastructure.md) の着手順序の 2 にあたる。このガイドは、**背景、技術の説明、設計、作業の手順、確認すること**をまとめる。`src/` は、これまでどおり、あなたが書く。私は、RED のテストと、計画、レビューを出す。ガイドの形は、[テンプレート](../templates/guide-template.md)に従う。

## 0. このガイドの読み方

- **1 と 2 は、背景と技術の説明。** 2-1(live と ready は、何が違うか)が、一番大事。
- **3 が、設計。** 置き場所、応答の形、timeout、検討した案。
- **4 が、作業の手順とテスト。** 5 は、完了のチェックリスト。6 は、つまずいたときの症状。7 は、用語集。9 は、実験の記録。
- 確かめていないことは、「未確認」と書く。**Render の health check が、実際にどう振る舞うかは、デプロイを見送っているので、未確認**(3-3)。

## 1. 背景

### 1-1. なぜ、この作業をするのか

- 今ある health check は `GET /api/v1/health` の 1 つだけで、**何も確認せずに `ok` を返す**。DB が落ちていても、200 を返す。
- 運用の文書([09](./09-operations.md))は、2 つに分けると決めている。`/health/live`(プロセスが応答できるか。外部に依存しない)と `/health/ready`(DB など、受付に要る依存を、短い timeout で確認する)。
- 後の作業が、これを前提にする。`render.yaml` の `healthCheckPath`(6)と、`/health/pipeline`(5c)。**2 を 6 より前に作る理由は、`healthCheckPath` が、`/health/live` を指す必要があるため**(38 の 4-10)。
- デプロイは見送っている(2026-12-21)。それでも、ローカルで作って、テストして、学べる。デプロイのときの手戻りも減る。

### 1-2. 今の実装(コードで確認した)

| 場所 | 役割 |
| --- | --- |
| `apps/api/src/misura/api/main.py` の `get_health` | `GET /api/v1/health` が、`{"data": {"status": "ok"}}`(成功の包み)を返す。何も確認しない。`operation_id="getHealth"` で、OpenAPI と、生成する TypeScript の client に出る |
| `apps/api/tests/test_api.py` の `test_health_uses_success_envelope` | 上の応答の形を確かめる |
| `render.yaml` の `healthCheckPath: /api/v1/health` | Render が呼ぶ経路 |
| `.github/workflows/ci.yml` の `Smoke test API health` | コンテナを起動して、`/api/v1/health` を、最大 30 秒、待って呼ぶ。DB の URL は、ダミー(接続しないので、よい) |
| `apps/api/src/misura/db/engine.py` の `get_engine()` | プロセスで 1 つの engine。`pool_pre_ping` あり。api の起動(`lifespan`)で、作るだけ作る |
| `apps/api/src/misura/api/main.py` の `request_context` | すべてのリクエストに、`X-Request-ID` を付ける(health check にも付く) |

- api は、**Redis を使わない**(`src` で Redis を使うのは、`jobs`、つまり worker だけ。設定の `redis_url` は、worker 用)。api が受付に要る依存は、DB だけ。
- 認証は、`Depends(get_principal)` を付けた経路だけ。health check は、付けない。

### 1-3. 問題の整理

1. **DB が落ちていても、200 を返す。** Render は、api を「正常」と見なして、トラフィックを流し続ける。利用者は、500 を見る。
2. **live と ready を分けないと、DB の障害で、api が再起動される。** 1 つの経路で DB まで確認すると、DB が落ちた間、プロセスが「死んでいる」と判定され、再起動を繰り返す。プロセスは何も悪くなく、再起動しても直らず、起動の負荷が、復旧を遅らせる。
3. **確認が固まると、health check ごと固まる。** プーラーや DB が、接続を受けて、何も返さないとき、timeout が無いと、health check が戻らない。監視の道具の側が、先に諦める。

## 2. 技術の説明

### 2-1. live と ready は、何が違うか

| | `/health/live` | `/health/ready` |
| --- | --- | --- |
| 問い | プロセスは、応答できるか | このプロセスに、トラフィックを流してよいか |
| 確認すること | なし(応答できれば、それが答え) | 受付に要る依存(DB) |
| 失敗したとき | プロセスを再起動する | **再起動しない。** トラフィックの対象から、外すだけ |
| 依存が落ちたとき | 200 のまま | 503 |

- 見る側が、別の動作をする。live の失敗は「再起動」、ready の失敗は「流さない」。**だから、DB の確認を、live に入れてはいけない**(1-3 の 2)。
- Render の `healthCheckPath` は、1 つしか指定できない。デプロイの失敗の判定と、再起動の判定に使われる。**`/health/live` を指す**(DB が一時的に落ちても、api を再起動して、状況を悪くしない)。
- `/health/ready` は、外から定期的に呼ぶ監視(5c)や、手で確かめるときに使う。

### 2-2. 503 の意味

HTTP の 503(Service Unavailable)は、「今は、受け付けられない。あとで、もう一度」の意味。`/health/ready` が依存に届かないときの、慣習の応答。500(想定外のエラー)とは、使い分ける。

### 2-3. timeout の書き方(Python 3.11 以降)

```python
async with asyncio.timeout(2.0):
    ...
```

ブロックの中が、2 秒を超えると、中の `await` を取り消して、`TimeoutError` を送出する。接続の確立が固まっても、確実に戻る。

## 3. 設計

### 3-1. 方針

| 経路 | 応答 |
| --- | --- |
| `GET /health/live` | 200 `{"status": "ok"}`。何も確認しない |
| `GET /health/ready`(DB が応答) | 200 `{"status": "ok", "checks": {"database": "ok"}}` |
| `GET /health/ready`(DB が応答しない、または timeout) | 503 `{"status": "unavailable", "checks": {"database": "unavailable"}}` |

- **置き場所:** `apps/api/src/misura/api/health.py`(新しいファイル)。`APIRouter` と、`check_database()`、定数 `DATABASE_CHECK_TIMEOUT_SECONDS` を置く。`main.py` の `create_app` で `include_router` する(`/api/v1` の接頭辞は、付けない)。
- **`check_database()`:** `get_engine().connect()` で接続して、`select 1` を流す。全体を `asyncio.timeout(DATABASE_CHECK_TIMEOUT_SECONDS)` で包む。失敗は、例外のまま送出する(握りつぶさない)。**`session_scope` は、使わない。** 利用者が居ない経路で、RLS の設定は要らず、`select 1` は表に触れない。
- **ready の経路:** `check_database()` を呼び、**どんな `Exception` も**、503 にする。例外の文面は、**応答に出さない**(認証が無い経路で、ホスト名やユーザー名が漏れる)。ログには、`logger.warning` で、理由を残す。
- **応答は、普通の JSON。** 成功の包み(`{"data": ...}`)にも、`problem+json` にもしない。監視の道具は、ステータスコードを見る。既存の `/api/v1/health` とは、目的が別。
- **OpenAPI に出さない。** `include_in_schema=False`。監視の道具が呼ぶ経路で、画面の API ではない。出すと、`just openapi` で、生成する client が変わる。
- **timeout は、2 秒**(`DATABASE_CHECK_TIMEOUT_SECONDS = 2.0`)。監視の道具の待ち時間より、短くする(待ち時間は、Render の文書で確かめる。未確認。9 の実験)。
- **`/api/v1/health` は、残す。** 今の CI の smoke test と、`render.yaml` が使う。`render.yaml` は、6 で `/health/live` に替える。

### 3-2. 検討した案

| 案 | 内容 | 採用しない理由 |
| --- | --- | --- |
| A(採用) | live は何も確認せず、ready は DB だけ確認する。`/health/*` の経路で、OpenAPI に出さない | |
| B | `/api/v1/health` に、DB の確認を足す | 1-3 の 2。再起動の連鎖。既存の smoke test と契約が壊れる |
| C | ready で、Supabase Auth(JWKS)も確認する | 認証の鍵の取得は、キャッシュする。落ちていても、すでに取った鍵で、検証できる。**DB と違い、受付を止める理由に、ならない**。外部サービスの障害で、api を外すと、かえって悪い |
| D | ready で、Redis も確認する | api は Redis を使わない(1-2)。worker の滞留は、5c の `/health/pipeline` が見る |
| E | ready の結果を、数秒キャッシュする | 監視が頻繁に呼んでも、DB への負荷は、`select 1` 1 回。接続は、プールから出る。複雑さに見合わない。**負荷が問題になったら、検討する** |
| F | `/health/live` に認証を付ける | 監視の道具が、認証を持てない。応答に、秘密を出さないので、不要 |

### 3-3. 振る舞いの変化

- **利用者に見える変化はない。**
- **DB への接続が、少し増える。** ready を呼ぶたびに、プールから接続を借りて、`select 1` を流す。プールの上限は、1 プロセス 5 本(`engine_options`)。監視が 10 秒おきに呼んでも、すぐに返すので、問題にならない。
- **認証が無い経路が、増える。** 負荷をかけられる入口になる。応答は小さく、`select 1` だけ。rate limit(4)が入ったら、health の経路を、対象に含めるか、除外するかを決める(未確認)。
- **live が 200 でも、利用者の機能が動くとは限らない。** それは ready と、5c の `/health/pipeline` の役割。
- Render の health check が、ここで決めた経路で、期待どおりに振る舞うかは、**デプロイを見送っているので、未確認**。

## 4. 作業

### 4-1. 手順

1. **ブランチ:** `feat/health-endpoints`(作成済み)。
2. **RED のテスト(私が書いた):** 4-2 のとおり。
3. **実装(あなた):** `apps/api/src/misura/api/health.py`。3-1 のとおり。`include_router` を、`main.py` の `create_app` に足す。確かめ: `uv run --project . pytest tests/test_health.py`(`apps/api` で)。
4. **CI の smoke test を足す(あなた):** `.github/workflows/ci.yml` の `Smoke test API health` の中に、起動したコンテナ(DB のダミー URL)へ、次を足す。`/health/live` が 200。`/health/ready` が **503**(ダミーの DB に届かないので。失敗の経路を、本物のプロセスで確かめられる)。`curl --silent --output /dev/null --write-out '%{http_code}'` で、コードを取る。
5. **ローカルで、動かして確かめる(あなたと私):** `just dev-api` を起動して、`curl -i localhost:8000/health/live`(200)と `/health/ready`(200)。DB を止めて(`docker stop supabase_db_misura`)、`/health/live` が 200、`/health/ready` が 503 になる。戻して、200 に戻る。
6. **文書:** 38 の 2 の行を、実装済みに直す。38 の 37 行目と 4-5 の「Week 11 で実装する」の記述を、直す。11 の表を直す。

### 4-2. テスト(書いた。2026-12-25)

| テスト | 確かめること |
| --- | --- |
| `test_live_answers_without_looking_at_any_dependency` | live は、DB の確認も、engine の取得もしない。200 と `{"status": "ok"}`。`X-Request-ID` が付く |
| `test_ready_is_200_when_the_database_answers` | 200 と、`{"status": "ok", "checks": {"database": "ok"}}` |
| `test_ready_is_503_when_the_database_does_not_answer`(3 通り) | `RuntimeError`、`OSError`、`TimeoutError` のどれでも、503 と `unavailable`。`application/json` |
| `test_ready_does_not_leak_the_reason_of_the_failure` | 例外の文面(ホスト名、ユーザー名)が、応答に無い |
| `test_health_checks_need_no_authentication`(2 通り) | トークン無しで、200 |
| `test_health_checks_are_not_part_of_the_api_contract` | OpenAPI に、`/health/*` が無い。`/api/v1/health` は、ある |
| `test_check_database_runs_select_one` | `select 1` を流す |
| `test_check_database_propagates_a_connection_failure` | 接続の失敗を、握りつぶさない |
| `test_check_database_gives_up_after_the_timeout` | 接続が返らないとき、timeout で `TimeoutError`(2 秒以内) |
| `test_the_database_check_timeout_is_short` | `DATABASE_CHECK_TIMEOUT_SECONDS` が、0 より大きく、5 以下 |
| `tests/integration/test_health_ready.py` | 本物の DB で、`check_database()` が成功する |

流し方(RED の確認。実装が無いので、12 件が `ModuleNotFoundError` で落ちる):

```bash
cd apps/api
uv run --project . pytest tests/test_health.py
uv run --project . pytest tests/integration/test_health_ready.py -m integration   # 実装のあと
```

テストは、`misura.api.health` を、フィクスチャの中で import する。module の先頭で import すると、収集の段階で、全体の実行が止まる。

### 4-3. 影響を受ける既存のテスト

なし。`tests/test_api.py` の `/api/v1/health` の試験は、そのまま通る。

## 5. 完了の条件

- [x] `tests/test_health.py` が通る(2026-12-25)
- [x] 統合テスト(`-m integration`)が通る。`test_health_ready.py` を含む(`test_health_ready.py` を実行して確認。全体の再実行は未)
- [x] CI と同じコマンドが通る(2026-12-25): `uv run --project apps/api ruff check --no-cache apps/api/src apps/api/tests scripts`、`ruff format --no-cache --check`、`uv run --project . ty check --project . src`(`apps/api` で)、`uv run --project . pytest --ignore=tests/integration`
- [x] CI の smoke test が、live の 200 と、ready の 503 を確かめる(`ci.yml` に追加。同じ確認を、ダミーの DB URL の `uvicorn` で、手元で確かめた。**コンテナでの CI の結果は、PR で確かめる**)
- [x] ローカルで、DB を止めたとき、live は 200、ready は 503。戻すと、200 に戻る(4-1 の 5。2026-12-25。戻したあとは、プーラーの再起動が要った。6 の表)
- [x] `just openapi` を流しても、差分が出ない(`scripts/export_openapi.py` で、`contracts/openapi.json` に差分なし)(`/health/*` が、OpenAPI に出ていない)
- [x] 38 の 2 の行と、4-5 などの「Week 11 で実装する」を直した。11 の表も直した
- [ ] Render の health check の振る舞い: **デプロイの時期に確かめる**(未確認のまま、記録する)

## 6. つまずいたときの症状

| 症状 | 考えられる原因 | 対処 |
| --- | --- | --- |
| `/health/ready` が、DB が動いているのに、503 | `MISURA_DATABASE_URL` の誤り。または、timeout が短すぎる | ログの理由を見る。`MISURA_DATABASE_URL` を、`psql` で試す |
| `/health/live` が、DB を止めると、503 になる | live が、`check_database()` や、engine を呼んでいる | live は、何も呼ばない(2-1) |
| `just openapi` で、client に差分が出る | `include_in_schema=False` を、付け忘れた | router か、各経路に付ける |
| 503 の応答に、ホスト名が出る | 例外の文面を、応答に入れた | 固定の文字列だけを返す。理由は、ログに出す |
| ready が、DB が固まったとき、戻らない | `asyncio.timeout` で、包んでいない | 3-1。`engine.connect()` と `execute` の両方を、包む |
| ローカルで、DB を戻しても、ready が 503 のまま(ログに `nxdomain`) | プーラー(`supabase_pooler_misura`)が、再起動した DB のホスト名を引けなくなる | `docker restart supabase_pooler_misura`。api のコードの問題ではない |
| テストが、`ModuleNotFoundError` で落ちる | `misura/api/health.py` が、まだ無い | 4-1 の 3 |

## 7. 用語集

- **live(liveness):** プロセスが生きていて、応答できるか。失敗すると、再起動される。
- **ready(readiness):** トラフィックを受けてよい状態か。失敗すると、対象から外れる(再起動はしない)。
- **503:** 今は受け付けられない、の応答。
- **`healthCheckPath`:** Render が、定期的に呼ぶ経路。失敗が続くと、再起動する。
- **`asyncio.timeout`:** ブロックの実行時間に、上限を付ける。超えると、`TimeoutError`。

## 8. 参考

- このリポジトリ: [09](./09-operations.md)(health の分け方)、[38](./38-production-infrastructure.md) の 4-5 と 4-10、[41](./41-guide-db-connection-for-pooler.md)(engine と接続数)。
- Python の文書: `asyncio.timeout`(3.11 以降)。
- Render の文書: 「Health Checks」(`healthCheckPath` の振る舞い。**このガイドの時点では、未確認**)。

## 9. 実験の記録(2026-12-25)

ローカルで、`check_database()` と同じ処理(`get_engine().connect()`、`select 1`、`asyncio.timeout(2.0)`)を、2 つの異常に当てた。

| 状況 | 結果 |
| --- | --- |
| 接続を拒否する先(`127.0.0.1:5432` に、何も居ない) | `ConnectionRefusedError`(`OSError` の一種)。**0.05 秒**で戻る |
| 接続は受けるが、何も返さない先(`127.0.0.1:54999` に、受け付けるだけのソケット) | `TimeoutError`。**2.00 秒**で戻る(timeout が効く) |

- 例外の型は、状況で変わる(`OSError`、`TimeoutError`、SQLAlchemy の `OperationalError` など)。**ready は、型で分けず、`Exception` をまとめて 503 にする**(3-1)。
- 接続が固まる場合は、timeout が無いと、戻らない。**timeout は、必須**。
