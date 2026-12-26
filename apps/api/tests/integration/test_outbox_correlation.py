"""outbox の行に、その時点の request id と trace id が、列の既定値として入ることの確認。

repository の 6 つの経路は、ID を引数で受け取らない。`CorrelationMixin` の既定値が、INSERT の
ときに、contextvars から読む(ガイド 46 の 3-1)。
"""

import re
from collections.abc import AsyncGenerator, Iterator
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4, uuid7

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from structlog.contextvars import clear_contextvars

from misura.core.config import get_settings
from misura.core.correlation import bind_correlation
from misura.db.engine import dispose_engine, get_engine
from misura.modules.captures.constants import (
    CAPTURE_AGGREGATE_TYPE,
    CAPTURE_PROCESSING_REQUESTED,
    CAPTURE_STATUS_FAILED,
    CAPTURE_STATUS_PROCESSING,
)
from misura.modules.captures.models import CaptureModel
from misura.modules.captures.repository import CaptureRepository
from misura.modules.digests.constants import (
    DIGEST_KIND_DAILY,
    DIGEST_STATUS_PENDING,
)
from misura.modules.digests.models import DigestReportModel
from misura.modules.digests.repository import DigestRepository
from misura.modules.outbox.constants import OUTBOX_STATUS_PUBLISHED
from misura.modules.outbox.models import OutboxModel

_REQUEST_ID = "request-correlation-1"
_TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"

# 回復のテストは、開発用の DB に残っている実際の行を数えないよう、遠い過去の時刻を使う
_RECOVERY_NOW = datetime(2000, 1, 1, 0, 10, tzinfo=UTC)
_STALLED_BEFORE = _RECOVERY_NOW - timedelta(minutes=10)
_ELEVEN_MINUTES_AGO = _RECOVERY_NOW - timedelta(minutes=11)


@pytest.fixture(autouse=True)
def _clean_context() -> Iterator[None]:
    clear_contextvars()
    yield
    clear_contextvars()


@pytest.fixture
async def session() -> AsyncGenerator[AsyncSession]:
    if not get_settings().database_url:
        pytest.skip("MISURA_DATABASE_URL is not configured")
    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    try:
        async with factory() as session:
            try:
                yield session
            finally:
                await session.rollback()
    except OperationalError:
        pytest.skip("PostgreSQL is not reachable at MISURA_DATABASE_URL")
    finally:
        await dispose_engine()


async def _insert_auth_user(session: AsyncSession, user_id: UUID) -> None:
    await session.execute(text("INSERT INTO auth.users (id) VALUES (:id)"), {"id": user_id})


async def _create_capture(repo: CaptureRepository, user_id: UUID, *, outbox_id: UUID) -> UUID:
    capture_id = uuid7()
    await repo.create_capture(
        user_id,
        capture_id=capture_id,
        raw_text="牛乳を買う",
        idempotency_key=str(uuid4()),
        request_hash="a" * 64,
        outbox_id=outbox_id,
    )
    return capture_id


async def _claim_report(repo: DigestRepository, user_id: UUID, *, outbox_id: UUID) -> UUID:
    report_id = uuid7()
    await repo.claim_report(
        report_id=report_id,
        user_id=user_id,
        kind=DIGEST_KIND_DAILY,
        period_start=date(2026, 11, 10),
        timezone="Asia/Tokyo",
        content_version="daily-digest-v1",
        outbox_id=outbox_id,
    )
    return report_id


async def _outbox(session: AsyncSession, outbox_id: UUID) -> OutboxModel:
    row = await session.get(OutboxModel, outbox_id, populate_existing=True)
    assert row is not None
    return row


async def _events_of(session: AsyncSession, aggregate_id: UUID) -> list[OutboxModel]:
    return list(
        (
            await session.scalars(
                select(OutboxModel)
                .where(OutboxModel.aggregate_id == aggregate_id)
                .order_by(OutboxModel.created_at, OutboxModel.id)
            )
        ).all()
    )


class _OutboxIds:
    """回復が発行した outbox の id を、順に記録する。"""

    def __init__(self) -> None:
        self.issued: list[UUID] = []

    def __call__(self) -> UUID:
        outbox_id = uuid7()
        self.issued.append(outbox_id)
        return outbox_id


@pytest.mark.integration
async def test_creating_a_capture_stores_the_current_ids_in_its_outbox_row(
    session: AsyncSession,
) -> None:
    user_id = uuid4()
    outbox_id = uuid7()
    await _insert_auth_user(session, user_id)
    bind_correlation(request_id=_REQUEST_ID, trace_id=_TRACE_ID)

    await _create_capture(CaptureRepository(session), user_id, outbox_id=outbox_id)

    row = await _outbox(session, outbox_id)
    assert row.request_id == _REQUEST_ID
    assert row.trace_id == _TRACE_ID


@pytest.mark.integration
async def test_a_new_trace_id_is_made_when_nothing_is_bound(session: AsyncSession) -> None:
    # trace id は、必ずある。文脈が無い書き込みは、その行が、新しい trace の始まりになる
    user_id = uuid4()
    outbox_id = uuid7()
    await _insert_auth_user(session, user_id)

    await _create_capture(CaptureRepository(session), user_id, outbox_id=outbox_id)

    row = await _outbox(session, outbox_id)
    assert row.request_id is None
    assert re.fullmatch(r"[0-9a-f]{32}", row.trace_id)


@pytest.mark.integration
async def test_only_the_trace_id_is_stored_for_a_scheduled_run(session: AsyncSession) -> None:
    # 定期バッチ起因は、request id を持たない
    user_id = uuid4()
    outbox_id = uuid7()
    await _insert_auth_user(session, user_id)
    bind_correlation(request_id=None, trace_id=_TRACE_ID)

    await _claim_report(DigestRepository(session), user_id, outbox_id=outbox_id)

    row = await _outbox(session, outbox_id)
    assert row.request_id is None
    assert row.trace_id == _TRACE_ID


@pytest.mark.integration
async def test_a_value_given_explicitly_wins_over_the_bound_one(session: AsyncSession) -> None:
    user_id = uuid4()
    outbox_id = uuid7()
    await _insert_auth_user(session, user_id)
    capture_id = await _create_capture(CaptureRepository(session), user_id, outbox_id=uuid7())
    bind_correlation(request_id=_REQUEST_ID, trace_id=_TRACE_ID)

    session.add(
        OutboxModel(
            id=outbox_id,
            user_id=user_id,
            aggregate_type=CAPTURE_AGGREGATE_TYPE,
            aggregate_id=capture_id,
            event_type=CAPTURE_PROCESSING_REQUESTED,
            request_id="explicit-request",
        )
    )
    await session.flush()

    row = await _outbox(session, outbox_id)
    assert row.request_id == "explicit-request"
    assert row.trace_id == _TRACE_ID


@pytest.mark.integration
async def test_retrying_a_failed_capture_stores_the_ids_of_the_retry(
    session: AsyncSession,
) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = CaptureRepository(session)
    capture_id = await _create_capture(repo, user_id, outbox_id=uuid7())
    await session.execute(
        update(CaptureModel)
        .where(CaptureModel.id == capture_id)
        .values(status=CAPTURE_STATUS_FAILED)
    )
    retry_outbox_id = uuid7()
    bind_correlation(request_id=_REQUEST_ID, trace_id=_TRACE_ID)

    await repo.retry_failed_capture(user_id, capture_id=capture_id, outbox_id=retry_outbox_id)

    row = await _outbox(session, retry_outbox_id)
    assert row.request_id == _REQUEST_ID
    assert row.trace_id == _TRACE_ID


@pytest.mark.integration
async def test_recovering_a_stalled_capture_stores_the_ids_of_the_run(
    session: AsyncSession,
) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = CaptureRepository(session)
    capture_id = await _create_capture(repo, user_id, outbox_id=uuid7())
    await session.execute(
        update(CaptureModel)
        .where(CaptureModel.id == capture_id)
        .values(status=CAPTURE_STATUS_PROCESSING, updated_at=_ELEVEN_MINUTES_AGO)
    )
    outbox_ids = _OutboxIds()
    # 回復は cron の実行。request id は無く、実行の trace id だけ
    bind_correlation(request_id=None, trace_id=_TRACE_ID)

    recovered = await repo.recover_stalled_captures(
        stalled_before=_STALLED_BEFORE, outbox_id_factory=outbox_ids
    )

    assert recovered == 1
    row = await _outbox(session, outbox_ids.issued[0])
    assert row.request_id is None
    assert row.trace_id == _TRACE_ID


@pytest.mark.integration
async def test_requeueing_a_failed_digest_stores_the_ids_of_the_retry(
    session: AsyncSession,
) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = DigestRepository(session)
    report_id = await _claim_report(repo, user_id, outbox_id=uuid7())
    await repo.fail_report(report_id, error_code="generation_failed")
    retry_outbox_id = uuid7()
    bind_correlation(request_id=_REQUEST_ID, trace_id=_TRACE_ID)

    await repo.requeue_failed_report(user_id, report_id=report_id, outbox_id=retry_outbox_id)

    row = await _outbox(session, retry_outbox_id)
    assert row.request_id == _REQUEST_ID
    assert row.trace_id == _TRACE_ID


@pytest.mark.integration
async def test_requeueing_a_stalled_digest_stores_the_ids_of_the_run(
    session: AsyncSession,
) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = DigestRepository(session)
    report_id = await _claim_report(repo, user_id, outbox_id=uuid7())
    await session.execute(
        update(DigestReportModel)
        .where(DigestReportModel.id == report_id)
        .values(status=DIGEST_STATUS_PENDING, updated_at=_ELEVEN_MINUTES_AGO)
    )
    # 最初の outbox は、配送済みにする(未配送の行が残っていると、再予約の対象にならない)
    await session.execute(
        update(OutboxModel)
        .where(OutboxModel.aggregate_id == report_id)
        .values(status=OUTBOX_STATUS_PUBLISHED, published_at=func.now())
    )
    outbox_ids = _OutboxIds()
    bind_correlation(request_id=None, trace_id=_TRACE_ID)

    requeued = await repo.requeue_stalled_reports(
        stalled_before=_STALLED_BEFORE, outbox_id_factory=outbox_ids
    )

    assert requeued == 1
    row = await _outbox(session, outbox_ids.issued[0])
    assert row.request_id is None
    assert row.trace_id == _TRACE_ID


@pytest.mark.integration
@pytest.mark.parametrize(
    ("request_id", "trace_id"),
    [("x" * 65, None), ("", None), (None, "4BF92F3577B34DA6A3CE929D0E0E4736"), (None, "abc")],
)
async def test_the_database_rejects_ids_of_the_wrong_shape(
    session: AsyncSession, request_id: str | None, trace_id: str | None
) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    capture_id = await _create_capture(CaptureRepository(session), user_id, outbox_id=uuid7())

    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            session.add(
                OutboxModel(
                    id=uuid7(),
                    user_id=user_id,
                    aggregate_type=CAPTURE_AGGREGATE_TYPE,
                    aggregate_id=capture_id,
                    event_type=CAPTURE_PROCESSING_REQUESTED,
                    request_id=request_id,
                    trace_id=trace_id,
                )
            )
            await session.flush()


@pytest.mark.integration
async def test_the_database_fills_a_missing_trace_id_and_rejects_null(
    session: AsyncSession,
) -> None:
    # アプリを通さない書き込み(SQL を直接流す)でも、trace id は、必ずある
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    capture_id = await _create_capture(CaptureRepository(session), user_id, outbox_id=uuid7())
    outbox_id = uuid7()
    insert = (
        "INSERT INTO app.outbox_events "
        "(id, user_id, aggregate_type, aggregate_id, event_type, processing_generation{columns}) "
        "VALUES (:id, :user_id, 'capture', :aggregate_id, "
        "'capture.processing_requested', 2{values})"
    )
    params = {"id": outbox_id, "user_id": user_id, "aggregate_id": capture_id}

    await session.execute(text(insert.format(columns="", values="")), params)

    row = await _outbox(session, outbox_id)
    assert row.request_id is None
    assert re.fullmatch(r"[0-9a-f]{32}", row.trace_id)
    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            await session.execute(
                text(insert.format(columns=", trace_id", values=", NULL")),
                {**params, "id": uuid7()},
            )
