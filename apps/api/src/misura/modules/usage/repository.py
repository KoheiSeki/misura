from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from misura.modules.usage.models import AiUsageEventModel


class UsageRepository:
    """AI の使用量(`app.ai_usage_events`)の読み取り。書き込みは `DbAiCallRecorder` が行う。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def count_by_operation(self, user_id: UUID, *, since: datetime) -> dict[str, int]:
        """利用者が AI を呼んだ回数を、処理の種類ごとに数える。

        失敗した呼び出しも数える。終わりの時刻は受け取らない。未来の行は無いので、始まり
        だけで今までの回数になる。

        Args:
            user_id: 数える利用者。
            since: 数え始めの時刻。この時刻ちょうどの行を含む。

        Returns:
            処理の種類(`AI_OPERATION_*`)から回数への辞書。1 回も呼んでいない種類は入らない。
        """

        stmt = (
            select(AiUsageEventModel.operation, func.count())
            .where(AiUsageEventModel.user_id == user_id, AiUsageEventModel.created_at >= since)
            .group_by(AiUsageEventModel.operation)
        )
        rows = (await self._session.execute(stmt)).all()
        return {operation: count for operation, count in rows}
