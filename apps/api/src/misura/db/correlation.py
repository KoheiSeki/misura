from sqlalchemy.orm import Mapped, mapped_column

from misura.core.correlation import current_correlation, new_trace_id


class CorrelationMixin:
    """行に、保存した処理の request id と trace id を付ける mixin。

    値は、保存のときに、ログと同じ文脈(contextvars)から読む。呼び出し側は渡さない。`None` を
    明示して渡すと、文脈の値が使われず、空で保存される。
    """

    request_id: Mapped[str | None] = mapped_column(default=lambda: current_correlation().request_id)
    trace_id: Mapped[str] = mapped_column(
        default=lambda: current_correlation().trace_id or new_trace_id()
    )
