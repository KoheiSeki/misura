import asyncio
from dataclasses import dataclass
from datetime import timedelta

import structlog
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.status import HTTP_503_SERVICE_UNAVAILABLE

from misura.db.engine import get_engine

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/health", tags=["health"], include_in_schema=False)

DATABASE_CHECK_TIMEOUT_SECONDS = 2.0

OUTBOX_DELAY_LIMIT = timedelta(minutes=5)
CAPTURE_STALLED_AFTER = timedelta(minutes=20)


@dataclass(frozen=True)
class PipelineBacklog:
    """全利用者の処理の滞り。

    Attributes:
        oldest_pending_seconds: 配送の予定を過ぎた outbox のうち、最も古いものの遅れ(秒)。
            無ければ 0。来月まで待つ予約は、予定の前なので含まない。
        stalled_captures: `CAPTURE_STALLED_AFTER` より長く、整理が終わらない Capture の件数。
            月の上限で止めた `on_hold` は含まない。
    """

    oldest_pending_seconds: float
    stalled_captures: int

    @property
    def is_stalled(self) -> bool:
        """自動の再試行や回復に任せられる範囲を超えて、滞っているか。"""
        return (
            self.oldest_pending_seconds > OUTBOX_DELAY_LIMIT.total_seconds()
            or self.stalled_captures > 0
        )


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
        return _database_unavailable()
    return JSONResponse({"status": "ok", "checks": {"database": "ok"}})


@router.get("/pipeline")
async def get_health_pipeline() -> JSONResponse:
    """記録の整理が進んでいるかを返す。進んでいれば 200、滞っているか、DB に届かなければ 503。

    外からの監視が読む。デプロイ先の health check には使わない。worker の障害で、api まで
    再起動されるのを避けるため。認証の無い経路なので、返すのは秒数と件数だけにする。
    """
    try:
        backlog = await read_pipeline_backlog()
    except Exception:
        return _database_unavailable()
    numbers = {
        "oldestPendingSeconds": round(backlog.oldest_pending_seconds),
        "stalledCaptures": backlog.stalled_captures,
    }
    if backlog.is_stalled:
        logger.warning(
            "pipeline_stalled",
            oldest_pending_seconds=numbers["oldestPendingSeconds"],
            stalled_captures=numbers["stalledCaptures"],
        )
        return JSONResponse(
            status_code=HTTP_503_SERVICE_UNAVAILABLE, content={"status": "stalled", **numbers}
        )
    return JSONResponse({"status": "ok", **numbers})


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


async def read_pipeline_backlog() -> PipelineBacklog:
    """全利用者の滞りを、DB の関数 `app.pipeline_backlog` で集計する。

    api のロールは、RLS で他の利用者の行が見えず、表を直接数えると常に 0 になるため。

    Returns:
        集計した滞り。

    Raises:
        TimeoutError: `DATABASE_CHECK_TIMEOUT_SECONDS` 以内に応答が無かったとき。
        Exception: 接続や実行に失敗したとき。握りつぶさず、呼び出し元が 503 にする。
    """
    async with asyncio.timeout(DATABASE_CHECK_TIMEOUT_SECONDS):
        async with get_engine().connect() as conn:
            result = await conn.execute(
                text(
                    "select oldest_pending_seconds, stalled_captures "
                    "from app.pipeline_backlog(:stalled_after)"
                ),
                {"stalled_after": CAPTURE_STALLED_AFTER},
            )
            row = result.one()
    return PipelineBacklog(
        oldest_pending_seconds=row.oldest_pending_seconds, stalled_captures=row.stalled_captures
    )


def _database_unavailable() -> JSONResponse:
    """DB に届かないときの 503 を作る。

    認証の無い経路なので、理由は本文に出さず、ログにだけ残す。処理中の例外をログに付けるので、
    `except` の中で呼ぶ。

    Returns:
        理由を含まない 503 の応答。
    """
    logger.warning("database_check_failed", exc_info=True)
    return JSONResponse(
        status_code=HTTP_503_SERVICE_UNAVAILABLE,
        content={"status": "unavailable", "checks": {"database": "unavailable"}},
    )
