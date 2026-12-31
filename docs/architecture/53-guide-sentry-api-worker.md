# 53. 実装ガイド: Sentry(api と worker)

作成: 2026-12-31。ブランチ: `feat/sentry`

## 1. 何を作るか

想定外のエラーを Sentry に集め、メールで気づけるようにする。api と worker が対象で、web は次の PR。

### 送るもの、送らないもの

| 起きたこと | 送るか |
|---|---|
| api の想定外の例外(500) | 送る |
| api の 4xx(429 を含む) | 送らない |
| job の、最後の試行の失敗 | 送る |
| job の、再試行する失敗(`Retry`) | 送らない |
| `recover_stalled_work` と `run_daily_digest` の失敗 | 送る |
| `relay_outbox_events` の失敗 | **送らない** |
| 例外にせず、ログの error に残す失敗(`job_release_failed`、`outbox_enqueue_failed` など) | 送らない |

- **relay を送らない理由:** 5 秒ごとに動くので、DB が止まると 1 日に約 17,000 件になり、無料の枠(月 5,000 件)を使い切る。DB の停止は、5 分ごとの `recover_stalled_work` の失敗で分かる。relay だけが壊れた場合は、5c の `/health/pipeline`(outbox の滞留)で見つける。**5c ができるまでは、relay だけの故障は、Sentry では分からない**
- **ログだけの失敗を送らない理由:** どれも、次の実行や `recover_stalled_work` が拾い直す

### 記録の本文を送らない

SDK 3 は、既定で、変数の値、job の引数、リクエストの本文なども送る。次のように止める。

| 本文が入り得る場所 | 止め方 |
|---|---|
| エラーが起きた関数の、変数の値 | `stack_frame_variables: False` |
| 例外の文 | `before_send` で空にする。種類と場所だけを送る |
| URL(検索語の `q`)、ヘッダー、リクエストの本文 | `before_send` で `request` ごと消す |
| job の引数 | `queues: False` |
| 直前のログや通信(breadcrumb) | `max_breadcrumbs=0` |

くわしい内容は、Sentry の `requestId` か `traceId` で、ログを引いて調べる。

### ログにも、記録の本文を残さない

調べると、今のログにも、エラーのときに本文が出ていた。Sentry とは別に必要な修正だが、目的が同じなので、一緒に直す。

| 今、ログに出るもの | 止め方 |
|---|---|
| DB のエラーの文に入る、SQL に渡した値(`[parameters: (...)]`) | engine の `hide_parameters=True` |
| traceback の各行の、変数の値(`locals`) | structlog の `show_locals=False` |

`hide_parameters` を付けても、SQL の文(`insert into ... values ($1)`)と、エラーの種類は残る。

**残る場所:** 例外の文そのものは、ログに残す。原因を調べるのに要るため。自分で書く例外の文に、本文を入れないことで守る。

## 2. 設計で気をつけること

- **worker の初期化は、`startup` ではなく、`jobs/main.py` を読み込むときに行う。** SDK は、worker を作る関数(`create_worker`)に手を入れて、job を包む。`startup` が動くのは worker を作った後なので、間に合わない
- **ID は、タグとして先に付けておく。** SDK が job の例外を受け取るのは、`job_context` を抜けて contextvars が空になった後。送るときに contextvars を読んでも、ID は無い
- **使う integration を、自分で並べる。** 自動に任せると、OpenAI の integration も入り、再試行で直る AI の失敗まで送られ得る
- **ログの連携(`LoggingIntegration`)は入れない。** 同じ失敗を、ログと例外で 2 回送らないため

## 3. 直す場所(`apps/api`)

docstring は、実装のあとにまとめて足す。

### 3-1. 依存

```bash
cd apps/api
uv add 'sentry-sdk>=3.1,<4'
```

### 3-2. `core/config.py`

`release` の下に足す。

```python
    sentry_dsn: str = ""
```

環境変数は `MISURA_SENTRY_DSN`。空なら、Sentry を使わない。

### 3-3. `db/engine.py`

```python
    return {
        "echo": False,
        "hide_parameters": True,
        "pool_size": 2,
        "max_overflow": 3,
        "pool_pre_ping": True,
    }
```

### 3-4. `core/logging.py`

`_shared_processors` の `structlog.processors.dict_tracebacks` を、次に置き換える。

```python
        structlog.processors.ExceptionRenderer(
            structlog.tracebacks.ExceptionDictTransformer(show_locals=False)
        ),
```

### 3-5. `core/error_reporting.py`(新規)

```python
from collections.abc import Collection
from functools import partial
from typing import TYPE_CHECKING

import sentry_sdk
from sentry_sdk.integrations.arq import ArqIntegration
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration

from misura.core.config import get_settings

if TYPE_CHECKING:
    from sentry_sdk.types import Event, Hint


def configure_error_reporting(*, service: str, excluded_jobs: Collection[str] = ()) -> None:
    settings = get_settings()
    if not settings.sentry_dsn:
        return

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.environment,
        release=settings.release,
        integrations=[StarletteIntegration(), FastApiIntegration(), ArqIntegration()],
        auto_enabling_integrations=False,
        auto_session_tracking=False,
        max_breadcrumbs=0,
        trace_propagation_targets=[],
        data_collection={
            "user_info": False,
            "http_bodies": [],
            "queues": False,
            "stack_frame_variables": False,
        },
        before_send=partial(_prepare_event, excluded_jobs=excluded_jobs),
    )
    sentry_sdk.get_global_scope().set_tag("service", service)


def tag_errors(*, request_id: str | None, trace_id: str, job_name: str | None = None) -> None:
    tags = {"requestId": request_id, "traceId": trace_id, "jobName": job_name}
    sentry_sdk.set_tags({key: value for key, value in tags.items() if value is not None})


def _prepare_event(event: Event, _hint: Hint, *, excluded_jobs: Collection[str]) -> Event | None:
    if event.get("tags", {}).get("jobName") in excluded_jobs:
        return None
    event.pop("request", None)
    for exception in event.get("exception", {}).get("values", []):
        exception["value"] = ""
    return event
```

- `_prepare_event` は、SDK が event を送る直前に呼ぶ。**`None` を返すと、その event は送られない。** event を返すと、その中身が送られる
- `excluded_jobs` は、失敗しても Sentry に送らないと決めた job の名前。実行ごとに変わる job の ID ではなく、種類を表す名前で比べる

### 3-6. `api/main.py`

```python
from misura.core.error_reporting import configure_error_reporting, tag_errors

        # request_context の中。bind_contextvars の次の行
        bind_contextvars(request_id=request_id, trace_id=trace_id)
        tag_errors(request_id=request_id, trace_id=trace_id)

# ファイルの最後。configure_logging の次の行
configure_logging(service="api")
configure_error_reporting(service="api")
app = create_app()
```

### 3-7. `jobs/job_context.py`(新規)

`job_context` を、`jobs/job_logging.py` から移す。ログだけでなく、outbox の行に入れる ID と、Sentry のタグも決めるので、「ログを書く関数」のファイルには合わないため。`job_logging.py` には、失敗をログに書く `log_*` の関数だけが残る。

```python
from collections.abc import Iterator
from contextlib import contextmanager

from structlog.contextvars import bind_contextvars, clear_contextvars

from misura.core.correlation import bind_correlation, new_trace_id
from misura.core.error_reporting import tag_errors


@contextmanager
def job_context(job_name: str, *, request_id: str | None, trace_id: str | None) -> Iterator[None]:
    clear_contextvars()

    try:
        trace_id = trace_id if trace_id is not None else new_trace_id()
        bind_contextvars(job_name=job_name)
        bind_correlation(request_id=request_id, trace_id=trace_id)
        tag_errors(request_id=request_id, trace_id=trace_id, job_name=job_name)
        yield
    finally:
        clear_contextvars()
```

`job_logging.py` から、`job_context` と、使わなくなった import(`Iterator`、`contextmanager`、`bind_contextvars`、`clear_contextvars`、`bind_correlation`、`new_trace_id`)を消す。

次の 5 つの job は、`job_context` の import 元を `misura.jobs.job_context` に変える: `process_capture_job.py`、`generate_digest_report_job.py`、`relay_outbox_events.py`、`run_daily_digest.py`、`recover_stalled_work.py`。

### 3-8. `jobs/main.py`

import の下、`startup` の上に置く。`RELAY_OUTBOX_EVENTS_JOB_NAME` も import する。

```python
from misura.core.error_reporting import configure_error_reporting

configure_error_reporting(service="worker", excluded_jobs={RELAY_OUTBOX_EVENTS_JOB_NAME})
```

## 4. Sentry の準備

2026-12-31 に済ませた。組織は `koheiseki`(保存場所は米国)、project は `misura-api`。月のエラーの枠は、組織の中のほかの project と共用。

1. アカウントと組織を作る。データの保存場所(米国か EU)は、後から変えられない
2. project `misura-api` を作る(FastAPI)。api と worker で共用し、`service` のタグで分ける
3. DSN を `apps/api/.env.local` に書く

```bash
MISURA_SENTRY_DSN=...
```

ふだんの開発では、空にしておく。

`release` は、既にある `MISURA_RELEASE` を使う。ログと同じ値になる。commit SHA を入れるのは、デプロイのとき。

## 5. 確認

2026-12-31 に、3 節のコードを別の作業フォルダで試した。`src/` には残していない。

- 単体 1,006 件と integration 160 件が通った(5 件は skip。本物の AI を呼ぶテストは除いた)
- 本文を止める設定を 1 つずつ外すと、テストが失敗した(変数、例外の文、`request`、job の引数)
- **本物の Sentry に、api と worker のエラーを 1 件ずつ送った**(2026-12-31)。`api/main.py` と `jobs/main.py` を読み込む一時的なスクリプトで起こした。`service`、`requestId`、`traceId`、worker は `jobName` が付き、例外の文、変数、URL の検索語、job の引数は入っていなかった
- 本文とは別に、送られるもの: エラーの周りのソースコードの行、サーバーの名前(手元では Mac の名前)、IP アドレスから Sentry が推定した都市
- 通知のメールが届くことも確かめた

SDK を初期化すると、端末に、trace やログも送るように勧める文が出ることがある。今回は、エラーだけを送ると決めているので、そのままでよい。

### 完了の条件

- [x] 単体テスト、integration テスト、`ruff check`、`ruff format --check`、`ty check` が通る
- [x] 本物の Sentry に、api と worker のエラーが 1 件ずつ届き、`service`、`requestId`、`traceId` で引け、本文が入っていない
