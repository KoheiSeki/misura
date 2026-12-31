from sqlalchemy.ext.asyncio import AsyncSession

from misura.core.config import get_settings
from misura.modules.profiles.repository import ProfileRepository
from misura.modules.usage.repository import UsageRepository
from misura.modules.usage.service import UsageService


def build_usage_service(session: AsyncSession) -> UsageService:
    """設定の上限を渡した UsageService を組み立てる。

    api の router と、capture と digest の job が使う。上限の読み方を 1 か所にまとめ、
    画面に出す上限と、処理を止める上限がずれるのを防ぐ。

    Args:
        session: 使用量と profile を読むセッション。

    Returns:
        session に結び付いた UsageService。
    """

    return UsageService(
        usage=UsageRepository(session=session),
        profiles=ProfileRepository(session=session),
        monthly_limit=get_settings().ai_monthly_call_limit,
    )
