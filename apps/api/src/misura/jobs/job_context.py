from collections.abc import Iterator
from contextlib import contextmanager

from structlog.contextvars import bind_contextvars, clear_contextvars

from misura.core.correlation import bind_correlation, new_trace_id
from misura.core.error_reporting import tag_errors


@contextmanager
def job_context(job_name: str, *, request_id: str | None, trace_id: str | None) -> Iterator[None]:
    """job の実行中のログ、outbox の行、Sentry のエラーに、job の名前と ID を付ける。

    始めに文脈を空にする。同じ worker で前に動いた job の ID が、混ざらないようにするため。
    終わりにも、例外が起きた場合を含めて、空にする。例外は、そのまま外へ流す。

    Args:
        job_name: job の名前。
        request_id: 元になったリクエストの ID。定期の job では None。
        trace_id: 元の処理から引き継ぐ ID。None なら、新しく作る。
    """

    clear_contextvars()

    try:
        trace_id = trace_id if trace_id is not None else new_trace_id()
        bind_contextvars(job_name=job_name)
        bind_correlation(request_id=request_id, trace_id=trace_id)
        tag_errors(request_id=request_id, trace_id=trace_id, job_name=job_name)
        yield
    finally:
        clear_contextvars()
