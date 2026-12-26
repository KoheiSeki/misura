# ガイド: JSON 構造化ログと、request ID と trace ID(着手順序 3)

2026-12-25 に書き、**2026-12-26 に実装した**(状態は、10 の「実装の結果」)。ブランチは `feat/structured-logs`。[38](./38-production-infrastructure.md) の着手順序の 3 にあたる。このガイドは、**背景、技術の説明、設計、作業の手順、確認すること**をまとめる。`src/` は、これまでどおり、あなたが書く。私は、RED のテストと、計画、レビューを出す。ガイドの形は、[テンプレート](../templates/guide-template.md)に従う。

## 0. このガイドの読み方

- **1 と 2 は、背景と技術の説明。** 2-3(pytest の中で、ログの設定が効かない理由)は、テストの形を決めた理由なので、先に読む。
- **3 が、設計。** 出力の項目、リクエストの扱い、検討した案。
- **4 が、作業の手順とテスト。** 5 は、完了のチェックリスト。6 は、つまずいたときの症状。7 は、用語集。9 は、実験の記録。10 は、実装の結果。
- **範囲:** この作業は、**api と worker の、ログの形と、リクエストごとの項目**まで。worker の job への伝播(outbox の `request_id`、`runId`)は **3b**。Sentry は 5。**web から `traceparent` を送る部分は、まだ無い**(web に `x-request-id` も `traceparent` も出てこない)。api が受け取る準備だけ、ここで作る。
- 確かめていないことは、「未確認」と書く。**このガイドのテストは、使い捨ての試作の実装で、すべて通ることを確かめた**(9)。試作は、リポジトリに入れていない。

## 1. 背景

### 1-1. なぜ、この作業をするのか

- 運用の文書([09](./09-operations.md))は、「JSON を標準出力へ出す。最低限の項目は、`timestamp`、`level`、`event`、`service`、`environment`、`release`、`requestId`、`traceId`、`route` または `jobName`、`statusCode`、`durationMs`」と決めている。今のコードは、その一部しか満たさない。
- 障害のとき、**1 つのリクエストのログを、`requestId` で引けなければ**、原因を探せない。応答の problem+json には `requestId` が入るので、利用者の報告から、ログへ辿れる形にしたい。
- デプロイは見送っている(2026-12-21)。ログの形は、ローカルでも作って、テストして、学べる。デプロイした後で、形を変えると、集めたログの検索や、通知の条件が壊れる。
- 後の作業が、これを前提にする。3b(job への伝播)、5(Sentry の `release`)、5c(外形の監視)。

### 1-2. 実装の前の状態(2026-12-25 に、コードで確認した)

| 場所 | 役割 |
| --- | --- |
| `apps/api/src/misura/core/logging.py` の `configure_logging()` | `logging.basicConfig(format="%(message)s", stream=sys.stdout, level=INFO)` と、structlog の設定(`merge_contextvars`、`add_log_level`、`TimeStamper`、`dict_tracebacks`、`JSONRenderer`)。`cache_logger_on_first_use=True` |
| `apps/api/src/misura/api/main.py` の末尾 | `configure_logging()` を、**モジュールの import 時に**呼ぶ。呼ぶのは、ここだけ |
| `apps/api/src/misura/api/main.py` の `request_context` | `x-request-id` を、そのまま(検証なしで)`request.state.request_id` に入れる。無ければ UUID。応答に `X-Request-ID` を付ける。**ログには、何も出さない**。structlog の context にも、入れない |
| `apps/api/src/misura/api/exception_handlers.py` | 標準の `logging.getLogger` で、`logger.exception("unexpected request failure", extra={"requestId": ...})`。**書式が `%(message)s` なので、`extra` の `requestId` は、出力されない** |
| `apps/api/src/misura/jobs/*.py`、`modules/captures/search_readiness.py`、`api/health.py` | `structlog.get_logger` で、`job_name=`、`error_type=`、`stale_capture_count=` のように、**snake_case** の項目を出す |
| `apps/api/src/misura/jobs/main.py`(worker) | `startup` は、engine を作るだけ。**`configure_logging` を、呼ばない** |
| `apps/api/Dockerfile` の `CMD`、`justfile` の `dev-api` | `uvicorn` を、標準の設定で起動する。`uvicorn.access` が、1 リクエストごとに、**文字列の行**を出す |
| `apps/api/src/misura/core/config.py` の `Settings` | `environment` も `release` も、無い |

### 1-3. 問題の整理

1. **worker のログが、JSON にならない。** worker は、api と別のプロセスで、`configure_logging` を呼ばない。structlog の初期設定のままなので、人が読む形(色付きの 1 行)で出る。api のログと、同じ検索ができない。確かめ方: `configure_logging` を呼ぶ場所を探すと、`api/main.py` だけ。
2. **標準の logging の行が、JSON でない。** `uvicorn`、SQLAlchemy、arq は、標準の `logging` に出す。書式は `%(message)s` なので、JSON の行と、文字列の行が、混ざる。
3. **`requestId` が、ログに出ない。** `request_context` は、`request.state` にだけ入れる。ハンドラの中で出すログに、`requestId` が付かない。例外のログは、`extra` で渡しているが、書式が `%(message)s` で、捨てられる。**500 が起きても、利用者が報告する `requestId` で、ログを引けない。**
4. **リクエストごとの記録が無い。** 09 が求める `route`、`statusCode`、`durationMs` を出す行が、無い(`uvicorn.access` は、path の実際の値を出す)。
5. **`traceId`、`service`、`environment`、`release` が、無い。** `Settings` に、`environment` と `release` も無い。
6. **`x-request-id` を、検証しない。** どんな文字列も、応答の header と、ログに入る。長さの制限が無く、改行や制御文字を入れれば、**偽のログの行を作れる**(log injection)。38 の 4-10 で、「長さと文字種を制限する」と決めてある。
7. **項目の名前が、そろっていない。** 09 は camelCase(`requestId`、`jobName`)。コードは snake_case(`job_name`)。
8. **秘密を守る、安全網が無い。** 09 は「token、Cookie、authorization header、本文を、通常のログへ出さない」と決めている。今は、書く人の注意だけが頼り。
9. **ログを、テストで確かめにくい。** 2-3 のとおり。pytest の中では、`basicConfig` が何もしない。`cache_logger_on_first_use=True` だと、設定を替えても、すでに使った logger に、効かない。

## 2. 技術の説明

### 2-1. 構造化ログと、標準の logging の合流

- **構造化ログ:** 1 行が 1 つの JSON。人ではなく、検索の道具が読む。項目名で、絞り込める(`requestId = "..."`)。
- structlog は、Python の標準の `logging` の上に、載せられる。方法は 2 つ。
  - structlog の logger の出力を、標準の logger へ渡す(`LoggerFactory`、`wrap_for_formatter`)。
  - 標準の logger の出力(`uvicorn` など)を、structlog の処理で整形する。**`structlog.stdlib.ProcessorFormatter`** を、標準の handler の formatter にする。`foreign_pre_chain` に、標準の記録へ足す処理(`timestamp` や `level`)を並べる。
- 両方を、**1 つの handler と、1 つの formatter** で受けると、どちらから来た行も、同じ形の JSON になる。これが、この作業の設計の中心(3-1)。

### 2-2. contextvars で、リクエストごとの項目を付ける

- `structlog.contextvars.bind_contextvars(request_id=...)` で、その後に出す、すべてのログに、`request_id` が付く(`merge_contextvars` の処理を、並べておく)。
- 値は、**非同期のタスクごと**に持たれる。リクエストの始めに `clear_contextvars()` して、`bind` する。終わりにも、`clear` する。**しないと、次のリクエストに、前の値が残る**(テストで確かめる)。
- FastAPI の `@app.middleware("http")` は、`call_next` の後ろのコードを、ハンドラが終わってから実行する。**`bind` は、`call_next` の前に行う**。ハンドラが、その値を見られる(9 の実験)。

### 2-3. pytest の中で、ログの設定が効かない理由(テストの形を決めた)

実験で確かめた(9)。

- **`logging.basicConfig` は、root logger に handler がある間は、何もしない。** pytest は、テストの間、root に自分の handler(`LogCaptureHandler`)を付ける。今の `configure_logging` を、テストの中で呼んでも、出力先を替えられない。
- **`cache_logger_on_first_use=True` の logger は、設定を替えても、前の設定のまま。** 実験では、2 回目の設定の出力先に、何も届かなかった。

だから、テストが読めるように、次の設計にした。

- `configure_logging(*, service, stream=None)`: **出力先を、引数で受ける**(省略すると標準出力)。
- **`basicConfig(handlers=[handler], force=True)` で、handler を付け替える**(2 回呼んでも、行が重ならない)。`force=True` は、root の既存の handler を外してから付ける。pytest の handler も外れるが、テストは `StringIO` から読むので、影響しない。root の `caplog` を使うテストを書くときは、注意する。
- **handler を自分で作る理由は、機能の要件**。`basicConfig` が受け取る書式は文字列だけで、`ProcessorFormatter` は渡せない。標準の logging のログ(SQLAlchemy など)も JSON にするには、Formatter を設定した handler を、`handlers=` で渡す。付け替えの目印や、自前の外し方は、要らない(テストのための仕組みを、本体に足さない)。
- `cache_logger_on_first_use=False`。logger を使うたびの、わずかな処理の増えは、このプロジェクトの規模では、問題にならない。

### 2-4. W3C Trace Context(`traceparent`)

- 形: `00-<trace-id: 小文字の 16 進 32 桁>-<parent-id: 16 桁>-<flags: 2 桁>`。例: `00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01`。
- **trace id** は、1 つの操作が、web、api、worker、外部 API をまたぐときに、同じにする。すべてゼロは、無効。
- 今回は、**trace id をログに入れるだけ**。送り先の仕組み(OpenTelemetry、Sentry)は、まだ入れない。`traceparent` が来なければ、api が、32 桁の ID を作る。
- **version は `00` だけを受ける。** 仕様では `01` から `fe` が将来用だが、形を知らない version は、読まない(後ろに未知の項目が付きうるので、読んだつもりで、間違える)。`ff` は、仕様で無効。
- 無効な値(形が違う、大文字、ゼロ、桁が違う、`00` 以外の version)は、**無視して、新しく作る**。エラーにはしない(外から来る値で、リクエストを失敗させない)。

### 2-5. log injection

- 外から来た文字列を、そのままログに入れると、改行を使って、偽の行を作れる。JSON の行では、`json.dumps` が改行を `\n` に直すので、行の偽造は、起きにくい。それでも、**巨大な値**、**制御文字**、**他の system が解釈する文字**(`<script>`)は、入れない。
- 対策は、入れる前の検証。`x-request-id` は、`[A-Za-z0-9._-]{1,64}` に合うものだけ使う。合わなければ、UUID を作る。

## 3. 設計

### 3-1. 方針

**出力の形(1 行 1 JSON)。** 09 の最低限の項目に合わせる。

| 項目 | 内容 | どこで付けるか |
| --- | --- | --- |
| `timestamp` | ISO 8601、UTC、`Z` で終わる | 共通の処理 |
| `level` | `info`、`warning`、`error` | 共通 |
| `event` | 出来事の名前(snake_case の短い名前。標準の logging の行は、メッセージ) | 呼び出し側 |
| `service` | `api` か `worker` | `configure_logging(service=...)` |
| `environment` | `MISURA_ENVIRONMENT`(既定 `local`) | 共通。`Settings` に足す |
| `release` | `MISURA_RELEASE`(既定 `unknown`)。デプロイのときに、commit SHA を入れる(5) | 共通。`Settings` に足す |
| `requestId`、`traceId` | リクエストごと | contextvars |
| `method`、`route`、`statusCode`、`durationMs` | リクエストの終わりの 1 行(`request_completed`) | middleware |
| `exception` | 構造化した traceback(`dict_tracebacks`) | `logger.exception` |

**処理の並び(`configure_logging`)。**

1. structlog と標準の logging に共通の前処理: `merge_contextvars`、`add_log_level`、`TimeStamper(iso, utc)`、`dict_tracebacks`、`service` `environment` `release` を足す処理。**`dict_tracebacks` は、ここ(前処理の側)に置く**。formatter の側に置くと、`exception` が出ない(9 の試作、6 の表)。
2. 出力の処理(formatter): **秘密の伏せ字**、**snake_case を camelCase にする**、**共通の項目を先頭に並べる**(`_order_keys`。読みやすさだけで、意味は無い)、`JSONRenderer`。
3. handler は 1 つ。formatter は `ProcessorFormatter`。`basicConfig(handlers=[handler], level=INFO, force=True)` で付ける。root のレベルは INFO。

**秘密の伏せ字(安全網)。** 項目名に、`authorization`、`cookie`、`token`、`password`、`secret`、`api_key` のどれかを含む(大文字小文字、`-` と `_` の違いを無視)ものは、値を `"[redacted]"` にする。dict の中も、同じ。**書く人の注意の代わりではなく、間違いを止める最後の網**。値の中身(文字列の一部)は、見ない。

**camelCase への変換。** 今の呼び出し(`job_name=`、`error_type=`)は、変えない。**出力の段階で、キーを直す**(`job_name` が `jobName`)。呼び出し側の snake_case と、09 の camelCase の、両方が守れる。

**リクエストの扱い(`request_context`)。**

1. 始めに、`clear_contextvars()`。
2. `x-request-id` が、`[A-Za-z0-9._-]{1,64}` に合えば使い、合わなければ UUID を作る。
3. `traceparent` が、2-4 の形に合い、trace id がゼロでなければ、その trace id を使う。合わなければ、`uuid4().hex`(32 桁)を作る。
4. `request.state` に `request_id` と `trace_id` を入れ、`bind_contextvars(request_id=..., trace_id=...)`。
5. `call_next`。終わったら(例外でも、`finally` で)、`request_completed` を 1 行出す。**5xx は `error`、それ以外は `info`**。例外は、再び投げる(500 の応答は、既存の handler が作る)。
6. `/health/` で始まる経路は、`request_completed` を出さない(監視の道具が、数秒おきに呼ぶので、本物のリクエストが埋もれる)。
7. 最後に、`clear_contextvars()`。

**`route` は、path の実際の値ではなく、テンプレート。** `/api/v1/captures/{capture_id}/retry`。実際の値(`not-a-uuid`、user の ID)をそのまま出すと、**集計できず**、値が、ログに残る。**FastAPI 0.141 は、`include_router` した経路を、入れ子にする**。`request.scope["route"].path` は、`/captures/{capture_id}/retry` のように、prefix が欠ける(9)。そのため、**実際の path の中の、path parameter の値の部分を、`{名前}` に置き換える**(`scope["path_params"]` を使う)。経路に合わない(404)ときは、`route` を `None` にする。

**例外の handler は、`request_id` と `trace_id` を、明示して渡す。** 500 の handler は、`request_context` の外側で動く。**`request_context` は、例外を通して `finally` で、`clear` するので、handler が動く時点では、context が空になる**(試作で、`requestId` の無い行が出て、分かった。9)。`request.state` から取って、`logger.exception("unexpected_request_failure", request_id=..., trace_id=...)` に渡す。あわせて、**標準の `logging.getLogger` を、structlog に替える**。

**worker。** `startup` の先頭で、`configure_logging(service="worker")`。続けて、`logging.getLogger("arq").handlers.clear()`(arq の CLI が付ける平文の handler を外す。外さないと、同じ行が、平文と JSON で 2 回出る。10)。job ごとの context(`jobName`、`requestId`)は、3b。

**uvicorn。** `uvicorn.access` は、`request_completed` と重複するうえに、path の実際の値を出す。**`--no-access-log` を付ける**(`apps/api/Dockerfile` の `CMD` と、`justfile` の `dev-api`)。uvicorn の起動と終了の行(`Started server process` など)は、**uvicorn 自身の handler(`propagate=False`)で出るので、平文のまま**(10)。`ProcessorFormatter` に届くのは、root に流れるログ(SQLAlchemy など)。

### 3-2. 検討した案

| 案 | 内容 | 採用しない理由 |
| --- | --- | --- |
| A(採用) | structlog + `ProcessorFormatter` の 1 つの handler。自前の middleware。出力でキーを camelCase にする | |
| B | `python-json-logger` などを足す | 依存が増える。structlog が、すでにある |
| C | 呼び出し側の項目を、すべて camelCase に書き換える | 変更が広い。09 に合わせる目的は、出力の段階で足りる |
| D | `asgi-correlation-id` などの、ライブラリを使う | 数十行で書ける。検証の規則(2-5)を、自分で決めたいので、学びにもなる |
| E | `uvicorn.access` を使い続ける | path の実際の値が出る。`statusCode` と `durationMs` が、09 の形でない。`requestId` が付かない |
| F | OpenTelemetry を、今入れる | 5(Sentry)と一緒に決める道具。**今回は、`traceId` をログに入れるだけ**(2-4) |
| G | `/health/*` も、毎回記録する | 数秒おきの行が、本物のリクエストを埋める |

### 3-3. 振る舞いの変化

- **利用者に見える変化は、ほぼ無い。** 不正な `x-request-id`(長すぎる、記号を含む)を送った人には、応答の `X-Request-ID` に、api が作った UUID が返る。`x-request-id` の値を指定して、**そのまま返ることに頼っている**呼び出しは、今のところ、無い(web は、送っていない)。
- **ログの量が増える。** 1 リクエストにつき、1 行(`request_completed`)。ヘルスチェックを除く。
- **標準出力の形が変わる。** アプリのログは、JSON になる(uvicorn の起動の行は、平文のまま)。ローカルで `just dev-api` を動かすと、読みにくくなる。人が読むための表示(`ConsoleRenderer`)を、環境で切り替えるかは、**検討していない**。必要になったら、足す。
- JSON の日本語は、`\uXXXX` に、エスケープされる(`JSONRenderer` の既定)。検索の道具は、読める。人が読むときだけ、読みにくい。`JSONRenderer(ensure_ascii=False)` で、変えられる(今は、変えていない)。
- `cache_logger_on_first_use=False` の、性能への影響は、**測った**。1 行あたり 2 から 3 マイクロ秒の差で、問題にならない(10)。
- **デプロイ先(Render、Vercel)のログの検索や保存期間は、未確認**(38 の 4-6)。

## 4. 作業

### 4-1. 手順

1. **ブランチ:** `feat/structured-logs`(作成済み)。
2. **RED のテスト(私が書いた):** 4-2 のとおり。
3. **設定(あなた):** `core/config.py` の `Settings` に、`environment: str = "local"` と `release: str = "unknown"` を足す。確かめ: `test_environment_and_release_have_defaults_for_local_runs` と `test_settings_are_read_from_the_environment`。
4. **ログの設定(あなた):** `core/logging.py` の `configure_logging(*, service: str, stream: TextIO | None = None)`。3-1 の「処理の並び」のとおり。`api/main.py` の末尾は、`configure_logging(service="api")`。確かめ: `uv run --project . pytest tests/test_logging.py`(`apps/api` で)。**つまずきやすい点:** 6 の表。
5. **リクエストの middleware(あなた):** `api/main.py` の `request_context`。検証の関数(request id、traceparent)と、route のテンプレートを作る関数は、**別の関数にして、docstring を付ける**(置き場所は、`api/` の中の、1 つの module がよい。名前は任せる)。確かめ: `tests/test_request_logging.py`。
6. **例外の handler(あなた):** `exception_handlers.py` の標準の logger を、structlog に替える。`request_id` と `trace_id` を、明示して渡す(3-1)。
7. **worker(あなた):** `jobs/main.py` の `startup` の先頭で、`configure_logging(service="worker")`。確かめ: `tests/test_worker_logging.py`。
8. **uvicorn(あなた):** `apps/api/Dockerfile` の `CMD` と、`justfile` の `dev-api` に、`--no-access-log` を足す。
9. **ローカルで確かめる(あなたと私):** `just dev-api` を動かして、`curl -i -H 'x-request-id: abc' -H 'traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01' localhost:8000/api/v1/health` を流す。標準出力に、`request_completed` が 1 行。`requestId` は `abc`、`traceId` は `4bf9...`。`just dev-worker` を起動して、起動のログが、JSON で `service` が `worker`。
10. **文書:** 38 の 3 の行と、11 の表を直す。09 の項目名と、ずれていないか見る。

### 4-2. テスト(書いた。2026-12-25)

`apps/api/tests/test_logging.py`(17 件)、`test_request_logging.py`(20 件)、`test_worker_logging.py`(1 件)。共有の準備は、`conftest.py` の `log_lines`(ログをメモリに取る。`MISURA_ENVIRONMENT` と `MISURA_RELEASE` を、テスト用の値にする)と、`log_helpers.py`。

| テスト | 確かめること |
| --- | --- |
| `test_every_line_is_one_json_object_with_the_common_fields` | 1 行 1 JSON。`event`、`level`、`timestamp`(UTC の `Z`)、`service`、`environment`、`release` |
| `test_the_service_name_follows_the_argument` | `service="worker"` を渡すと、`worker` が出る |
| `test_environment_and_release_have_defaults_for_local_runs`、`test_settings_are_read_from_the_environment` | 設定の既定値(`local`、`unknown`)と、環境変数からの読み込み |
| `test_field_names_are_camel_case` | `job_name` が `jobName`。`job_name` は出ない |
| `test_bound_context_is_added_to_every_line` | `bind_contextvars` の値が、`requestId` と `traceId` で出る |
| `test_standard_library_logs_are_json_too` | 標準の logger(`uvicorn.error`)の行も、JSON。`event` はメッセージ、`service` が付く |
| `test_debug_lines_are_not_written_by_default` | 既定は INFO |
| `test_exception_is_written_as_structured_data` | `exception` に、構造化した traceback |
| `test_configuring_twice_does_not_duplicate_lines` | 2 回設定しても、行が重ならない |
| `test_secret_values_are_redacted`(6 通り) | `authorization`、`cookie`、`access_token`、`password`、`api_key`、`open_ai_api_key` の値が、出力に無い |
| `test_secret_values_in_a_nested_dict_are_redacted` | dict の中の `Authorization` も伏せる。ほかの項目は、残る |
| `test_one_line_is_written_for_each_request` | `request_completed` が 1 行。`method`、`route`、`statusCode`、`durationMs`、`level`、`requestId`(応答の header と同じ)、`traceId`(32 桁) |
| `test_route_is_the_template_and_not_the_path` | `/api/v1/captures/{capture_id}/retry`。実際の値は出ない |
| `test_unmatched_path_has_no_route` | 404 で、`route` が無い。path の値も、出ない |
| `test_a_valid_request_id_from_the_client_is_kept` | 合う `x-request-id` は、そのまま使う |
| `test_an_unsafe_request_id_is_replaced`(6 通り) | 65 文字、空白、`<script>`、`/`、`;`、`\` は、UUID に替わる |
| `test_trace_id_is_taken_from_a_valid_traceparent` | 有効な `traceparent` の trace id を使う |
| `test_an_invalid_traceparent_is_replaced_with_a_new_trace_id`(4 通り) | 形が違う、ゼロ、31 桁、大文字は、無視して作り直す |
| `test_the_context_does_not_leak_into_the_next_request` | 2 つ目のリクエストに、1 つ目の値が残らない |
| `test_lines_written_while_handling_carry_the_request_id` | ハンドラの中のログ(`database_check_failed`)に、`requestId` が付く |
| `test_health_checks_are_not_logged_as_requests` | `/health/live` は、`request_completed` を出さない |
| `test_a_server_error_is_logged_with_the_request_id` | 500 で、`request_completed` が `error`、`statusCode` 500。例外のログに `requestId`。応答に例外の文面が無い |
| `test_the_authorization_header_never_reaches_the_log` | `Authorization` の値が、どの行にも無い |
| `test_worker_startup_configures_logging_for_the_worker` | worker の `startup` が、`service="worker"` で設定を呼ぶ |

流し方(`apps/api` で): `uv run --project . pytest tests/test_logging.py tests/test_request_logging.py tests/test_worker_logging.py`。実装が無いうちは、**失敗と error になる**(RED)。今の `configure_logging()` は、引数を受けないので、`log_lines` を使うテストは、すべて error。

### 4-3. 影響を受ける既存のテスト

- `tests/test_api.py` の `test_unexpected_error_preserves_request_id_in_header_and_problem` は、`X-Request-ID: request-500` を使う。`request-500` は、`[A-Za-z0-9._-]{1,64}` に合うので、そのまま通る。
- 設定の `lru_cache` を、他のテストが使っている(`get_settings.cache_clear()`)。`log_lines` は、前後で、`cache_clear` する。

## 5. 完了の条件

- [x] 新しい 3 つのテストファイルが通る
- [x] 既存のテストが、すべて通る(`uv run --project . pytest --ignore=tests/integration`)
- [x] CI と同じコマンドが通る: `uv run --project apps/api ruff check --no-cache apps/api/src apps/api/tests scripts`、`ruff format --no-cache --check`、`uv run --project . ty check --project . src`(`apps/api` で)
- [x] 統合テスト(`-m integration`)が、変わらず通る
- [x] `just openapi` を流しても、差分が出ない
- [x] ローカルで、`request_completed` の 1 行が出る。`requestId` と `traceId` が、送った値と一致する(4-1 の 9)
- [x] worker の起動のログが、JSON で `service` が `worker`(4-1 の 9)。2026-12-26 に実機で確認。**arq の CLI が付ける `arq` logger の handler で、同じ行が 2 回出た**ので、`startup` で外した。起動の前の 2 行(`Starting worker`、`redis_version`)は、arq の平文のまま(`configure_logging` の前に出る)。cron の `relay_outbox_events` は、worker のロールで成功した
- [x] `--no-access-log` が、`Dockerfile` と `justfile` に入っている。`uvicorn.access` の行が、出ない
- [x] 38 の 3 の行と、11 の表を直した
- [x] `cache_logger_on_first_use=False` の性能への影響。1 行あたり 37 から 38 マイクロ秒(`True` は 35 マイクロ秒)。差は 2 から 3 マイクロ秒で、問題にならない(2026-12-26、StringIO への出力、2 万行の平均)
- [ ] **未確認のまま、記録する:** Render と Vercel でのログの検索(デプロイの時期に)。web から `traceparent` を送る部分(5 で決める)

## 6. つまずいたときの症状

| 症状 | 考えられる原因 | 対処 |
| --- | --- | --- |
| テストの中で、出力が空 | `basicConfig` を使っている。pytest の handler があるので、何もしない | 2-3。自分の handler を付ける。出力先を、引数で受ける |
| 設定を替えても、前の設定の出力先に出る | `cache_logger_on_first_use=True` | `False` にする |
| 行が 2 回出る | 設定を呼ぶたびに、handler を足している | 自分が付けた handler(印を付ける)を、外してから付ける |
| 標準の logging の行が、JSON でない | root に、別の handler が残っている。または `ProcessorFormatter` を使っていない | 2-1。handler は 1 つ |
| 標準の logging の行に、`service` が無い | `foreign_pre_chain` に、足す処理を入れていない | 前処理の並びを、両方で共有する |
| `exception` の項目が無い | `dict_tracebacks` が、formatter の処理に入っていない。`exc_info` が、先に捨てられている | 前処理の側で、`dict_tracebacks` を並べる。9 の試作では、これで出た |
| 500 の例外のログに、`requestId` が無い | handler が動く時点で、context が空 | `request.state` から取って、明示して渡す(3-1) |
| `route` に、`/api/v1` が付かない | `scope["route"].path` は、入れ子にした経路の、相対の path | 実際の path の、path parameter の値を置き換える(3-1) |
| `route` が、`captures/xxxx` のように、実際の値になる | 置き換えの比較に、型の違い(UUID と文字列)がある | `str(value)` で、比べる |
| `/health/live` の行が、大量に出る | 除外が無い | 3-1 の 6 |
| `ProcessorFormatter` の引数で、型のエラー(関数 1 つの型 `Processor` に、リストを渡せない) | `processor=`(関数 1 つ)と `processors=`(リスト)を、取り違えた | `processors=` を使う |
| 不正な `x-request-id` が、通ってしまう | `re.compile` の結果に、`.match()` を使った。`.match()` は、先頭から合う所までしか、調べない | `.fullmatch()` を使う(`^` と `$` ではなく。`$` は、末尾の改行の手前でも合う) |
| `traceparent` が、無視される | ヘッダ名を `x-traceparent` にした。標準の名前は `traceparent`(`x-` は付かない) | `request.headers.get("traceparent")` |
| `request.state` に代入できない(setter が無い) | `request.state = ...` と、`state` ごと入れ替えた | `request.state.request_id = ...` と、属性を足す |
| `request_completed` が、`'BoundLogger' object has no attribute 'INFO'` で落ちる | メソッド名を、大文字で書いた | `logger.info`、`logger.error`(小文字) |
| worker で、同じ行が、平文と JSON で 2 回出る | arq の CLI が、`arq` logger に、自分の handler を付けている | `startup` で `logging.getLogger("arq").handlers.clear()`(3-1) |
| 値が `[redacted]` になりすぎる | 項目名の一部(`token`)が、`input_tokens` などに合う | 名前の規則を、見直す。トークン数の項目は、出す必要があるなら、除外の名前を決める |

## 7. 用語集

- **構造化ログ:** 1 行が 1 つの JSON で、項目名で検索できるログ。
- **contextvars:** タスクごとに持つ変数。非同期でも、リクエストごとの値を、混ぜずに持てる。
- **`ProcessorFormatter`:** structlog の処理を、標準の logging の formatter として動かす仕組み。
- **`traceparent`:** W3C Trace Context の header。trace id を、system をまたいで伝える。
- **log injection:** 外から来た値で、偽のログの行を作る攻撃。
- **安全網(redaction):** 秘密を含みそうな項目の値を、出力の段階で伏せる処理。
- **correlation ID:** 1 つの操作に関わるログを、まとめて引くための ID(`requestId`)。

## 8. 参考

- [09](./09-operations.md)(構造化ログ、trace)、[38](./38-production-infrastructure.md)(4-6 の監視、4-10 の correlation ID)、[44](./44-guide-health-endpoints.md)(health のログ)。
- structlog の標準 logging との連携(`ProcessorFormatter`)、contextvars の説明。
- W3C Trace Context(`traceparent` の形)。

## 9. 実験の記録(2026-12-25)

環境: Python 3.14、structlog 26.1、FastAPI 0.141.1、pytest(このリポジトリの設定)。

**実験 1(3 つ、使い捨てのテスト)。**

| 確かめたこと | 結果 |
| --- | --- |
| pytest の中で、テストの間の root logger の handler | `_LiveLoggingNullHandler`、`_FileHandler`、`LogCaptureHandler` が 2 つ。`logging.basicConfig(stream=...)` を呼んでも、**何も出力されない**(空の文字列) |
| `cache_logger_on_first_use=True` の logger が、設定の替えに従うか | **従わない。** 出力先を替えた後の 2 行目も、最初の出力先に出た |
| `@app.middleware("http")` の中の `bind_contextvars` が、ハンドラと、500 の例外 handler から見えるか | どちらからも見えた(この実験では、`clear` はしていない) |

**実験 2(使い捨ての試作の実装)。** 別の作業ツリーに、`configure_logging`、`request_context`、例外の handler、`startup` の試作を書いて、4-2 のテスト(38 件)と、既存のテストを流した。**試作は、リポジトリに入れていない。作業ツリーは、消した。**

- 最初の結果: 3 件が、失敗した。
  1. `exception` が出ない。`dict_tracebacks` を、formatter の処理の側に置いたのが原因。前処理の側に置くと出た(6 の表)。
  2. `route` に `/api/v1` が付かない。`scope["route"].path` も `path_format` も、`/captures/{capture_id}/retry`(FastAPI 0.141 が、`include_router` を `_IncludedRouter` で入れ子にする)。path parameter の値の置き換えで、解決した(3-1)。
  3. 500 の例外のログに、`requestId` が無い。`finally` の `clear` が、handler より先に動く。`request.state` の値を、明示して渡して、解決した(3-1)。
- 3 つを直した後の結果: **新しいテストと、既存のテストが、すべて通った。**
- この試作は、**テストが満たせることの確認**で、設計の良し悪しの確認ではない。実装は、あなたが書く。

**未確認:**

- (2026-12-26 に確認済み。10 を見る)uvicorn の `--no-access-log` の出力、worker(arq)のログの形、ログの処理の時間。

## 10. 実装の結果(2026-12-26)

あなたが `src/` を実装し、私が確かめた。結果は、次のとおり。

**テストと検査。** 新しい 38 件と、既存のテストが、すべて通った。ruff、ty、統合テスト(`-m integration`)も通った。`just openapi` は、差分が出なかった。

**ローカルで、実際に起動して確かめた(`uvicorn --no-access-log`)。**

- `x-request-id: abc` と `traceparent` を送ると、`request_completed` に、`requestId: abc` と、`traceId: 4bf92f35...4736` が出た。
- 経路に合わない path(404)は、`route: null`。`/health/ready` の行は、出ない。uvicorn のアクセスログは、出ない。
- uvicorn の起動と終了の行(`Started server process` など)は、**平文のまま**。uvicorn 自身の handler で出て、`propagate=False` なので、root の handler に届かない。

**worker(arq)を、実機で起動して確かめた。**

- 起動後のログは、JSON で、`service` は `worker`。cron の `relay_outbox_events` が、worker のロールで成功した。
- **設計に無かった問題が、出た。** arq の CLI が、`arq` logger に、平文の handler を付ける。root の JSON の handler にも伝わるので、同じ行が 2 回出た。`startup` で、`arq` logger の handler を外して、解決した(3-1)。
- 起動の前の 2 行(`Starting worker for 5 functions`、`redis_version`)は、`configure_logging` の前に出るので、平文のまま。
- `process_capture_job` の、実際の実行は、見ていない。

**性能。** `cache_logger_on_first_use=False` は、1 行あたり 37 から 38 マイクロ秒。`True` は、35 マイクロ秒。差は 2 から 3 マイクロ秒(`StringIO` への出力、2 万行の平均)。

**設計から変わった点、足した点。**

- `dict_tracebacks` は、formatter ではなく、前処理の側(3-1)。
- `basicConfig(handlers=[handler], force=True)` で付け替える。目印の仕組みは、持たない(テストの都合を、本体に足さない。2-3)。
- `_order_keys` を足した。`timestamp`、`level`、`event` などを、先頭に並べる。意味は無く、人が読みやすいだけ。
- `traceparent` は、version `00` だけを受ける(2-4)。
- 500 の handler の event 名は、`unexpected_request_failure`(snake_case)。

**ミドルウェアの `status_code` は、一律に 500 にならない。** 想定内の例外(`ApplicationError`、`HTTPException`、`RequestValidationError`)の handler は、自作のミドルウェアの**内側**(`ExceptionMiddleware`)で動き、応答に変えるので、ミドルウェアは、本当の `status_code`(401、404、422 など)を受け取る(実測した)。`Exception` の handler だけが、**外側**(`ServerErrorMiddleware`)にあり、ミドルウェアの `finally` の後に動く。Starlette は、キーが `Exception` か `500` の handler を、外側に付ける。そのため、`request_id` と `trace_id` を、明示して渡すのは、この handler だけ。

**3b への引き継ぎ(2026-12-26、3b で実装済み。[46](./46-guide-correlation-id.md)。ただし、`traceparent` を web から送る部分と、CORS の `allow_headers` は、まだ)。**

- web から `traceparent` を送るときは、CORS の `allow_headers`(`api/main.py`)に、`traceparent` を足す。今は、`X-Request-ID` と `Idempotency-Key` だけ。足さないと、ブラウザの preflight で弾かれる。
- 定期バッチは、開始のときに、`traceId` を作る。outbox の `request_id` と `trace_id` を、job に引き継ぐ。
