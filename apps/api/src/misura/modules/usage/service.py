from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from misura.ai.usage import (
    AI_OPERATION_CLARIFY,
    AI_OPERATION_CLASSIFY,
    AI_OPERATION_EMBED_DOCUMENT,
    AI_OPERATION_EMBED_QUERY,
    AI_OPERATION_EXTRACT_DETAILS,
    AI_OPERATION_REVIEW_SUMMARY,
)
from misura.core.timezone import local_day_start, local_month_start, next_month_start, utc_now
from misura.modules.profiles.repository import ProfileRepository
from misura.modules.usage.repository import UsageRepository
from misura.modules.usage.types import MonthlyUsage

# 記録の整理に入る処理。AiOperation を足したら、内訳のどれに入れるかを決める
_CAPTURE_OPERATIONS = (
    AI_OPERATION_CLASSIFY,
    AI_OPERATION_CLARIFY,
    AI_OPERATION_EXTRACT_DETAILS,
    AI_OPERATION_EMBED_DOCUMENT,
)


class UsageService:
    """AI の使用量を、画面に出す形にまとめる。"""

    def __init__(
        self,
        *,
        usage: UsageRepository,
        profiles: ProfileRepository,
        monthly_limit: int,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        """使用量を数えるのに要るものを受け取る。

        Args:
            usage: 使用量の読み取り。
            profiles: 利用者の timezone の読み取り。
            monthly_limit: 1 か月の上限の回数。設定は、組み立てる側が読んで渡す。
            clock: 現在時刻を返す関数。
        """

        self._usage = usage
        self._profiles = profiles
        self._monthly_limit = monthly_limit
        self._clock = clock

    async def get_monthly_usage(self, user_id: UUID) -> MonthlyUsage:
        """今月 AI を呼んだ回数を、画面の内訳に分けて返す。

        今月は、利用者の timezone の 1 日 0 時から数える。

        Args:
            user_id: 対象の利用者。

        Returns:
            今月の内訳と上限、回数が 0 に戻る時刻。1 回も呼んでいなければ、回数はすべて 0。
        """

        timezone = await self._profiles.get_timezone(user_id)
        period_start = local_month_start(self._clock(), timezone=timezone)
        counts = await self._usage.count_by_operation(
            user_id, since=local_day_start(period_start, timezone=timezone)
        )
        return MonthlyUsage(
            period_start=period_start,
            limit=self._monthly_limit,
            capture_count=sum(counts.get(operation, 0) for operation in _CAPTURE_OPERATIONS),
            digest_count=counts.get(AI_OPERATION_REVIEW_SUMMARY, 0),
            search_count=counts.get(AI_OPERATION_EMBED_QUERY, 0),
            resets_at=local_day_start(next_month_start(period_start), timezone=timezone),
        )
