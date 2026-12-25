import asyncio

import structlog
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.status import HTTP_503_SERVICE_UNAVAILABLE

from misura.db.engine import get_engine

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/health", tags=["health"], include_in_schema=False)

DATABASE_CHECK_TIMEOUT_SECONDS = 2.0


@router.get("/live")
async def get_health_live() -> JSONResponse:
    """プロセスが応答できるかだけを返す。

    DB などの依存は確認しない。依存の障害で、プロセスごと再起動されるのを避けるため。
    """
    return JSONResponse({"status": "ok"})


@router.get("/ready")
async def get_health_ready() -> JSONResponse:
    """リクエストを受けられる状態かを返す。DB に届けば 200、届かなければ 503。

    認証の無い経路なので、失敗の理由は本文に出さない。
    """
    try:
        await check_database()
    except Exception:
        # 認証の無い経路なので、理由は本文に出さず、ログにだけ残す
        logger.warning("database_check_failed", exc_info=True)
        return JSONResponse(
            status_code=HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unavailable", "checks": {"database": "unavailable"}},
        )
    return JSONResponse({"status": "ok", "checks": {"database": "ok"}})


async def check_database() -> None:
    """DB に接続して `select 1` を実行する。

    接続が返らないときに health check が一緒に固まらないよう、
    `DATABASE_CHECK_TIMEOUT_SECONDS` で打ち切る。

    Raises:
        TimeoutError: 制限時間内に応答が無かったとき。
        Exception: 接続や実行に失敗したとき。握りつぶさず、呼び出し元が 503 にする。
    """
    async with asyncio.timeout(DATABASE_CHECK_TIMEOUT_SECONDS):
        async with get_engine().connect() as conn:
            await conn.execute(text("select 1"))
