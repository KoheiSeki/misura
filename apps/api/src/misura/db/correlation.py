from sqlalchemy.orm import Mapped, mapped_column

from misura.core.correlation import current_correlation, new_trace_id


class CorrelationMixin:
    request_id: Mapped[str | None] = mapped_column(default=lambda: current_correlation().request_id)
    trace_id: Mapped[str] = mapped_column(
        default=lambda: current_correlation().trace_id or new_trace_id()
    )
