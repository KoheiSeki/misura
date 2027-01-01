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


def configure_error_reporting(
    *,
    service: str,
    excluded_jobs: Collection[str] = (),
    exclude_cron_jobs: Collection[str] = (),
) -> None:
    """想定外のエラーを Sentry に送るように、SDK を初期化する。DSN が空なら、何もしない。

    送るのは、api の想定外の例外と、job の最後の失敗だけ。4xx と、再試行する失敗(`Retry`)は、
    SDK が送らない。使う integration は、自動に任せず、ここに並べる。自動だと、OpenAI なども入り、
    再試行で直る失敗まで送られ得る。

    記録の本文を、外に出さない。SDK の既定は、変数の値、job の引数、リクエストの本文も送るので、
    止める。直前のログや通信(breadcrumb)も残さない。例外の文と URL は、`_prepare_event` で消す。

    worker の定期実行(cron)は、始まりと終わりも Sentry に知らせる。エラーを出さずに worker が
    止まっても、連絡が途切れたことで気づける。手元(`local`)では、止めるたびに通知が来るので
    知らせない。

    worker では、`startup` ではなく、`jobs/main.py` を読み込むときに呼ぶ。SDK は、arq が worker を
    作る関数に手を入れて job を包むので、worker を作った後では間に合わない。

    Args:
        service: エラーに付ける `service` のタグ。`api` か `worker`。1 つの project を共用するため、
            これで見分ける。
        excluded_jobs: 失敗しても送らない job の名前。短い間隔で動く job が失敗し続けて、
            月の送信の枠を使い切るのを防ぐ。
        exclude_cron_jobs: 動いたことを知らせない定期実行の名前。無料の枠で監視できるのは 1 つ
            なので、残りをここに並べる。失敗したときのエラーは、これに関係なく送る。秒単位の
            予定の job は、SDK がもともと知らせないので、並べなくてよい。
    """

    settings = get_settings()
    if not settings.sentry_dsn:
        return

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.environment,
        release=settings.release,
        integrations=[
            StarletteIntegration(),
            FastApiIntegration(),
            ArqIntegration(
                monitor_cron_jobs=settings.environment != "local",
                exclude_cron_jobs=list(exclude_cron_jobs),
            ),
        ],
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
    """この後に送るエラーに、ログを引くための ID を、タグとして付ける。

    処理の始めに呼ぶ。SDK が例外を受け取るのは、contextvars を空にした後なので、送るときに
    contextvars を読んでも、ID は無い。名前は、ログの項目と同じ camelCase にする。
    SDK を初期化していなければ、付けても何も送られない。

    Args:
        request_id: リクエストの ID。None なら付けない。
        trace_id: 処理をまたいでつなぐ ID。
        job_name: job の名前。api では None で、付けない。
    """

    tags = {"requestId": request_id, "traceId": trace_id, "jobName": job_name}
    sentry_sdk.set_tags({key: value for key, value in tags.items() if value is not None})


def _prepare_event(event: Event, _hint: Hint, *, excluded_jobs: Collection[str]) -> Event | None:
    """送る直前のエラーから、記録の本文が入り得るものを消す。

    例外の文は空にし、種類と場所だけを残す。`request` は、URL に検索語が入るので、丸ごと消す。
    くわしい内容は、タグの ID で、ログを引いて調べる。

    Args:
        event: SDK が組み立てたエラー。この場で書き換える。
        _hint: 元の例外など。使わない。
        excluded_jobs: 送らない job の名前。

    Returns:
        送る内容。None なら、SDK は、このエラーを送らない。
    """

    if event.get("tags", {}).get("jobName") in excluded_jobs:
        return None
    event.pop("request", None)
    for exception in event.get("exception", {}).get("values", []):
        exception["value"] = ""
    return event
