from collections.abc import AsyncGenerator
from decimal import Decimal
from uuid import UUID, uuid4, uuid7

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from misura.ai.classification import CAPTURE_QUESTION_VERSION
from misura.core.config import get_settings
from misura.db.engine import dispose_engine, get_engine
from misura.modules.captures.constants import (
    CAPTURE_MESSAGE_ROLE_ASSISTANT,
    CAPTURE_MESSAGE_ROLE_USER,
    CAPTURE_STATUS_COMPLETED,
    CAPTURE_STATUS_PENDING,
    CAPTURE_STATUS_PROCESSING,
)
from misura.modules.captures.models import CaptureMessageModel, CaptureModel
from misura.modules.captures.policies import CAPTURE_ROUTE_POLICY_VERSION
from misura.modules.captures.repository import CaptureRepository
from misura.modules.captures.types import Capture
from misura.modules.outbox.models import OutboxModel

_HASH = "a" * 64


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


async def _create_capture(repo: CaptureRepository, user_id: UUID) -> Capture:
    return await repo.create_capture(
        user_id,
        capture_id=uuid7(),
        raw_text="牛乳",
        idempotency_key=str(uuid4()),
        request_hash=_HASH,
        outbox_id=uuid7(),
    )


async def _complete(
    session: AsyncSession,
    repo: CaptureRepository,
    capture: Capture,
    *,
    route: str = "clarify",
    clarification_text: str | None = "買いますか。",
) -> Capture:
    """pending の記録を processing にして、分類の完了まで進める。"""

    generation = (
        await session.execute(
            update(CaptureModel)
            .where(CaptureModel.id == capture.id)
            .values(status=CAPTURE_STATUS_PROCESSING)
            .returning(CaptureModel.processing_generation)
        )
    ).scalar_one()
    completed = await repo.complete_capture_classification(
        capture_id=capture.id,
        processing_generation=generation,
        category="note" if route == "clarify" else route,
        route=route,
        urgency="normal",
        urgency_score=None,
        confidence=Decimal("0.5") if route == "clarify" else Decimal("0.9"),
        policy_version=CAPTURE_ROUTE_POLICY_VERSION,
        question_version=CAPTURE_QUESTION_VERSION,
        clarification_text=clarification_text,
    )
    assert completed is not None
    return completed


async def _messages(session: AsyncSession, capture_id: UUID) -> list[tuple[int, str, str]]:
    rows = await session.scalars(
        select(CaptureMessageModel)
        .where(CaptureMessageModel.capture_id == capture_id)
        .order_by(CaptureMessageModel.position)
    )
    return [(row.position, row.role, row.body) for row in rows]


@pytest.mark.integration
async def test_completing_with_a_question_writes_the_first_assistant_message(
    session: AsyncSession,
) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = CaptureRepository(session)
    capture = await _create_capture(repo, user_id)

    await _complete(session, repo, capture, clarification_text="買いますか。")

    assert await _messages(session, capture.id) == [
        (1, CAPTURE_MESSAGE_ROLE_ASSISTANT, "買いますか。")
    ]


@pytest.mark.integration
async def test_completing_without_a_question_writes_no_message(session: AsyncSession) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = CaptureRepository(session)
    capture = await _create_capture(repo, user_id)

    await _complete(session, repo, capture, route="shopping", clarification_text=None)

    assert await _messages(session, capture.id) == []


@pytest.mark.integration
async def test_reply_puts_the_capture_back_to_the_next_generation(session: AsyncSession) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = CaptureRepository(session)
    capture = await _create_capture(repo, user_id)
    await _complete(session, repo, capture)
    outbox_id = uuid7()

    replied = await repo.reply_to_clarification(
        user_id, capture_id=capture.id, body="買い物に入れて", outbox_id=outbox_id
    )

    assert replied is not None
    assert replied.status == CAPTURE_STATUS_PENDING
    assert replied.processing_generation == 2
    assert replied.raw_text == "牛乳"
    assert (replied.category, replied.route, replied.confidence) == (None, None, None)
    assert (replied.policy_version, replied.question_version, replied.processed_at) == (
        None,
        None,
        None,
    )
    assert replied.clarification_text is None
    assert await _messages(session, capture.id) == [
        (1, CAPTURE_MESSAGE_ROLE_ASSISTANT, "買いますか。"),
        (2, CAPTURE_MESSAGE_ROLE_USER, "買い物に入れて"),
    ]
    outbox = await session.get(OutboxModel, outbox_id)
    assert outbox is not None
    assert (outbox.aggregate_id, outbox.processing_generation) == (capture.id, 2)


@pytest.mark.integration
async def test_a_second_round_continues_the_positions(session: AsyncSession) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = CaptureRepository(session)
    capture = await _create_capture(repo, user_id)
    await _complete(session, repo, capture, clarification_text="1つ目。")
    await repo.reply_to_clarification(
        user_id, capture_id=capture.id, body="答え1", outbox_id=uuid7()
    )

    await _complete(session, repo, capture, clarification_text="2つ目。")

    assert [position for position, _, _ in await _messages(session, capture.id)] == [1, 2, 3]
    assert (await _messages(session, capture.id))[-1] == (
        3,
        CAPTURE_MESSAGE_ROLE_ASSISTANT,
        "2つ目。",
    )


@pytest.mark.integration
async def test_a_second_reply_before_the_reprocessing_is_refused(session: AsyncSession) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = CaptureRepository(session)
    capture = await _create_capture(repo, user_id)
    await _complete(session, repo, capture)
    await repo.reply_to_clarification(
        user_id, capture_id=capture.id, body="答え", outbox_id=uuid7()
    )

    again = await repo.reply_to_clarification(
        user_id, capture_id=capture.id, body="連打", outbox_id=uuid7()
    )

    assert again is None
    assert len(await _messages(session, capture.id)) == 2


@pytest.mark.integration
@pytest.mark.parametrize(
    ("route", "clarification_text"),
    [("shopping", None), ("clarify", None)],
    ids=["confident route", "limit reached, no open question"],
)
async def test_reply_is_refused_when_no_question_is_waiting(
    session: AsyncSession, route: str, clarification_text: str | None
) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = CaptureRepository(session)
    capture = await _create_capture(repo, user_id)
    await _complete(session, repo, capture, route=route, clarification_text=clarification_text)

    replied = await repo.reply_to_clarification(
        user_id, capture_id=capture.id, body="答え", outbox_id=uuid7()
    )

    assert replied is None
    assert await _messages(session, capture.id) == []
    current = await repo.get_by_id(user_id, capture_id=capture.id)
    assert current is not None
    assert (current.status, current.processing_generation) == (CAPTURE_STATUS_COMPLETED, 1)


@pytest.mark.integration
async def test_reply_is_refused_while_the_capture_is_still_being_processed(
    session: AsyncSession,
) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = CaptureRepository(session)
    capture = await _create_capture(repo, user_id)

    replied = await repo.reply_to_clarification(
        user_id, capture_id=capture.id, body="答え", outbox_id=uuid7()
    )

    assert replied is None


@pytest.mark.integration
async def test_another_user_cannot_reply_or_read(session: AsyncSession) -> None:
    owner, other = uuid4(), uuid4()
    await _insert_auth_user(session, owner)
    await _insert_auth_user(session, other)
    repo = CaptureRepository(session)
    capture = await _create_capture(repo, owner)
    await _complete(session, repo, capture)

    replied = await repo.reply_to_clarification(
        other, capture_id=capture.id, body="横取り", outbox_id=uuid7()
    )
    seen = await repo.list_messages(other, capture_id=capture.id)

    assert replied is None
    assert seen == []
    assert len(await _messages(session, capture.id)) == 1


@pytest.mark.integration
async def test_messages_are_listed_by_position_with_the_fields_of_the_api(
    session: AsyncSession,
) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = CaptureRepository(session)
    capture = await _create_capture(repo, user_id)
    await _complete(session, repo, capture)
    await repo.reply_to_clarification(
        user_id, capture_id=capture.id, body="答え", outbox_id=uuid7()
    )

    messages = await repo.list_messages(user_id, capture_id=capture.id)

    assert [(m.position, m.role, m.body) for m in messages] == [
        (1, "assistant", "買いますか。"),
        (2, "user", "答え"),
    ]
    assert all(m.capture_id == capture.id and m.created_at is not None for m in messages)


@pytest.mark.integration
async def test_the_conversation_for_the_worker_is_the_turns_in_order(
    session: AsyncSession,
) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = CaptureRepository(session)
    capture = await _create_capture(repo, user_id)
    await _complete(session, repo, capture)
    await repo.reply_to_clarification(
        user_id, capture_id=capture.id, body="答え", outbox_id=uuid7()
    )

    turns = await repo.list_conversation(capture.id)

    assert [(turn.role, turn.body) for turn in turns] == [
        ("assistant", "買いますか。"),
        ("user", "答え"),
    ]
    messages = await repo.list_messages(user_id, capture_id=capture.id)
    assert [turn.created_at for turn in turns] == [m.created_at for m in messages]


@pytest.mark.integration
async def test_deleting_the_capture_deletes_its_messages(session: AsyncSession) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = CaptureRepository(session)
    capture = await _create_capture(repo, user_id)
    await _complete(session, repo, capture)

    await repo.delete_capture(user_id, capture_id=capture.id)

    assert await _messages(session, capture.id) == []


@pytest.mark.integration
@pytest.mark.parametrize(
    ("role", "body", "position"),
    [("system", "本文", 2), ("user", "", 2), ("user", "あ" * 501, 2), ("user", "本文", 0)],
    ids=["unknown role", "empty body", "body over 500", "position below 1"],
)
async def test_the_table_rejects_a_bad_row(
    session: AsyncSession, role: str, body: str, position: int
) -> None:
    user_id = uuid4()
    await _insert_auth_user(session, user_id)
    repo = CaptureRepository(session)
    capture = await _create_capture(repo, user_id)
    session.add(
        CaptureMessageModel(
            capture_id=capture.id, user_id=user_id, position=position, role=role, body=body
        )
    )

    with pytest.raises(IntegrityError):
        await session.flush()
