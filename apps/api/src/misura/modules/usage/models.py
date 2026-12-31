from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, func
from sqlalchemy.orm import Mapped, mapped_column

from misura.db.base import Base
from misura.db.correlation import CorrelationMixin


class AiUsageEventModel(CorrelationMixin, Base):
    """`app.ai_usage_events` の 1 行。AI の API を 1 回呼んだ記録。

    足すだけで、更新も削除もしない。使った量の記録なので、api と worker には、その権限も無い。
    `capture_id` は、記録に結び付かない処理(検索、振り返り)と、記録を消したあとは None。
    記録を消しても、AI を使った事実は残す。`request_id` と `trace_id` は、保存のときに
    `CorrelationMixin` が、今の文脈から入れる。
    """

    __tablename__ = "ai_usage_events"
    __table_args__ = {"schema": "app"}  # noqa: RUF012

    id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column()
    capture_id: Mapped[UUID | None] = mapped_column(nullable=True)
    processing_generation: Mapped[int | None] = mapped_column(nullable=True)
    operation: Mapped[str] = mapped_column()
    model: Mapped[str] = mapped_column()
    outcome: Mapped[str] = mapped_column()
    input_tokens: Mapped[int | None] = mapped_column(nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
