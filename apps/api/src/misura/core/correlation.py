from dataclasses import dataclass
from uuid import uuid4

from structlog.contextvars import bind_contextvars, get_contextvars


@dataclass(frozen=True, slots=True)
class Correlation:
    """1 つの処理(リクエストか job の実行)を、ログと outbox の行でつなぐ ID の組。

    Attributes:
        request_id: リクエストの ID。定期バッチなど、リクエストに由来しない処理では None。
        trace_id: 処理をまたいでつなぐ ID。32 桁の小文字の 16 進数。bind されていなければ None。
    """

    request_id: str | None
    trace_id: str | None


def bind_correlation(*, request_id: str | None, trace_id: str) -> None:
    """request id と trace id を、現在の文脈に bind する。

    bind した値は、以降の全てのログの行に、`requestId` と `traceId` として付く
    (`merge_contextvars`)。None の項目は bind しない。値が無いのに `null` を出すと、
    「値が無い」と「ID が壊れた」の区別がつかなくなる。同じ名前を、すでに bind していれば、
    上書きする。

    Args:
        request_id: リクエストの ID。None なら bind しない。
        trace_id: 処理をまたいでつなぐ ID。None なら bind しない。
    """

    if request_id is not None:
        bind_contextvars(request_id=request_id)
    bind_contextvars(trace_id=trace_id)


def current_correlation() -> Correlation:
    """現在の文脈に bind されている、request id と trace id を読む。

    読むだけで、bind も補完もしない。trace id が無いときに新しく作るかは、呼び出し側が決める
    (outbox の行は、INSERT のときに作る)。読むたびに文脈を書き換えると、ログの内容が、
    読んだかどうかで変わってしまう。

    Returns:
        bind されている ID。bind されていない項目は None。
    """

    ctx = get_contextvars()
    request_id: str | None = ctx.get("request_id", None)
    trace_id: str | None = ctx.get("trace_id", None)
    return Correlation(request_id=request_id, trace_id=trace_id)


def new_trace_id() -> str:
    """新しい trace id を作る。

    W3C の `traceparent` の trace id と同じ、32 桁の小文字の 16 進数(`-` なしの UUID v4)。
    DB の制約 `ck_outbox_events__trace_id` が受け付ける形と同じ。

    Returns:
        新しい trace id。
    """

    return uuid4().hex
