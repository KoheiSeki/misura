from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from misura.api.dependencies import RateLimited, get_principal, get_user_session
from misura.api.openapi import problem_responses
from misura.api.rate_limits import DEFAULT
from misura.api.schemas import ApiResponse
from misura.auth.principal import Principal
from misura.core.config import get_settings
from misura.modules.profiles.repository import ProfileRepository
from misura.modules.usage.repository import UsageRepository
from misura.modules.usage.schemas import MonthlyUsageResponse
from misura.modules.usage.service import UsageService

router = APIRouter(prefix="/usage", tags=["usage"])


def _get_usage_service(session: AsyncSession = Depends(get_user_session)) -> UsageService:
    """リクエストごとに、UsageService を組み立てる。

    Args:
        session: リクエストの DB セッション。2 つの repository が共有する。

    Returns:
        設定の上限を渡した UsageService。
    """

    return UsageService(
        usage=UsageRepository(session=session),
        profiles=ProfileRepository(session=session),
        monthly_limit=get_settings().ai_monthly_call_limit,
    )


@router.get(
    "",
    operation_id="getMonthlyUsage",
    response_model=ApiResponse[MonthlyUsageResponse],
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    dependencies=[Depends(RateLimited(rule=DEFAULT))],
)
async def get_monthly_usage(
    principal: Principal = Depends(get_principal),
    service: UsageService = Depends(_get_usage_service),
):
    """自分が今月 AI を呼んだ回数を、内訳と上限を付けて返す。

    今月は、利用者の timezone の 1 日 0 時から数える。1 回も呼んでいなければ、回数は
    すべて 0 で、404 にはしない。
    """

    usage = await service.get_monthly_usage(principal.user_id)
    return ApiResponse(
        data=MonthlyUsageResponse(
            period_start=usage.period_start,
            limit=usage.limit,
            total_count=usage.total_count,
            capture_count=usage.capture_count,
            digest_count=usage.digest_count,
            search_count=usage.search_count,
        )
    )
