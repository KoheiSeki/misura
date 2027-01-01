import logging
from typing import Any, ClassVar

from arq import cron
from arq.connections import RedisSettings
from arq.cron import CronJob
from arq.worker import Function, func

from misura.ai.tracing import close_ai_tracing, configure_ai_tracing
from misura.core.config import get_settings
from misura.core.error_reporting import configure_error_reporting
from misura.core.logging import configure_logging
from misura.db.engine import dispose_engine, get_engine
from misura.jobs.generate_digest_report_job import generate_digest_report_job
from misura.jobs.names import (
    GENERATE_DIGEST_REPORT_JOB_NAME,
    PROCESS_CAPTURE_JOB_NAME,
    RECOVER_STALLED_WORK_JOB_NAME,
    RELAY_OUTBOX_EVENTS_JOB_NAME,
    RUN_DAILY_DIGEST_JOB_NAME,
)
from misura.jobs.process_capture_job import process_capture_job
from misura.jobs.recover_stalled_work import recover_stalled_work
from misura.jobs.relay_outbox_events import relay_outbox_events
from misura.jobs.run_daily_digest import run_daily_digest
from misura.modules.captures.constants import (
    CAPTURE_PROCESSING_MAX_ATTEMPTS,
)
from misura.modules.digests.constants import (
    DIGEST_GENERATION_MAX_ATTEMPTS,
)

configure_error_reporting(
    service="worker",
    excluded_jobs={RELAY_OUTBOX_EVENTS_JOB_NAME},
    exclude_cron_jobs={RUN_DAILY_DIGEST_JOB_NAME},
)


async def startup(_ctx: dict[str, Any]) -> None:
    """worker の起動時に、DB の engine と、LangSmith に送る client を作る。

    engine は作るだけで、DB には接続しない。`MISURA_DATABASE_URL` の誤りを、最初の job ではなく、
    起動時に見つけるため。DB やプーラーが一時的に落ちていても起動できる(生死は
    `pool_pre_ping` が見る)。engine は、モジュールのグローバルに持つので、`ctx` は使わない。

    Args:
        _ctx: arq が渡す、worker 共有の辞書。使わない。

    Raises:
        RuntimeError: `MISURA_DATABASE_URL` が空のとき。arq は、worker を起動しない。
    """

    configure_logging(service="worker")
    # arq の CLI は、`arq` の logger に、平文の handler を付ける。root の JSON の handler にも
    # 伝わるので、外さないと、同じ行が、平文と JSON で 2 回出る。
    logging.getLogger("arq").handlers.clear()
    get_engine()
    configure_ai_tracing()


async def shutdown(_ctx: dict[str, Any]) -> None:
    """worker の終了時に、DB の engine を閉じ、LangSmith に残りを送る。

    Args:
        _ctx: arq が渡す、worker 共有の辞書。使わない。
    """
    await dispose_engine()
    await close_ai_tracing()


class WorkerSettings:
    on_startup = startup
    on_shutdown = shutdown

    functions: ClassVar[list[Function]] = [
        func(
            process_capture_job,
            name=PROCESS_CAPTURE_JOB_NAME,
            max_tries=CAPTURE_PROCESSING_MAX_ATTEMPTS,
        ),
        func(
            generate_digest_report_job,
            name=GENERATE_DIGEST_REPORT_JOB_NAME,
            max_tries=DIGEST_GENERATION_MAX_ATTEMPTS,
        ),
    ]

    cron_jobs: ClassVar[list[CronJob]] = [
        cron(
            relay_outbox_events,
            second=set(range(0, 60, 5)),
            microsecond=0,
            run_at_startup=True,
            unique=True,
            max_tries=1,
        ),
        cron(
            run_daily_digest,
            name=RUN_DAILY_DIGEST_JOB_NAME,
            minute={0, 15, 30, 45},
            second=0,
            unique=True,
            max_tries=1,
        ),
        cron(
            recover_stalled_work,
            name=RECOVER_STALLED_WORK_JOB_NAME,
            minute=set(range(0, 60, 5)),
            second=0,
            unique=True,
            max_tries=1,
        ),
    ]

    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
