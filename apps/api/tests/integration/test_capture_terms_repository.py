import hashlib
from collections.abc import AsyncGenerator
from decimal import Decimal
from uuid import UUID, uuid4, uuid7

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from misura.ai.classification import CAPTURE_QUESTION_VERSION
from misura.core.config import get_settings
from misura.db.engine import dispose_engine, get_engine
from misura.modules.captures.constants import (
    CAPTURE_STATUS_COMPLETED,
    CAPTURE_STATUS_FAILED,
    CAPTURE_STATUS_PENDING,
    CAPTURE_STATUS_PROCESSING,
)
from misura.modules.captures.models import CaptureModel, CaptureTermModel, CaptureTermSetModel
from misura.modules.captures.policies import CAPTURE_ROUTE_POLICY_VERSION
from misura.modules.captures.repository import CaptureRepository
from misura.modules.captures.types import Capture

pytestmark = pytest.mark.integration

_VERSION = "sudachi-a-test-1"
_OTHER_VERSION = "sudachi-a-test-2"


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


async def _user(session: AsyncSession) -> UUID:
    user_id = uuid4()
    await session.execute(text("INSERT INTO auth.users (id) VALUES (:id)"), {"id": user_id})
    return user_id


async def _capture(repo: CaptureRepository, user_id: UUID, raw_text: str = "牛乳を買う") -> Capture:
    return await repo.create_capture(
        user_id,
        capture_id=uuid7(),
        raw_text=raw_text,
        idempotency_key=str(uuid4()),
        request_hash="a" * 64,
        outbox_id=uuid7(),
    )


async def test_saved_terms_are_found_with_their_counts(session: AsyncSession) -> None:
    user_id = await _user(session)
    repo = CaptureRepository(session)
    first = await _capture(repo, user_id)
    second = await _capture(repo, user_id, "牛乳と卵")

    assert await repo.save_capture_terms(
        user_id, capture_id=first.id, tokenizer_version=_VERSION, term_counts={"牛乳": 2, "買う": 1}
    )
    assert await repo.save_capture_terms(
        user_id, capture_id=second.id, tokenizer_version=_VERSION, term_counts={"牛乳": 1, "卵": 1}
    )

    postings = await repo.find_term_postings(user_id, terms=["牛乳", "卵", "見つからない"])

    assert postings == {"牛乳": {first.id: 2, second.id: 1}, "卵": {second.id: 1}}


async def test_only_the_asked_terms_are_returned(session: AsyncSession) -> None:
    user_id = await _user(session)
    repo = CaptureRepository(session)
    capture = await _capture(repo, user_id)
    await repo.save_capture_terms(
        user_id,
        capture_id=capture.id,
        tokenizer_version=_VERSION,
        term_counts={"牛乳": 1, "買う": 1},
    )

    assert await repo.find_term_postings(user_id, terms=["買う"]) == {"買う": {capture.id: 1}}
    assert await repo.find_term_postings(user_id, terms=[]) == {}


async def test_a_capture_without_terms_still_counts_in_the_corpus_size(
    session: AsyncSession,
) -> None:
    # idf の分母 N は、語が無い記録(記号だけ)も数える。語の表に行が無いと、数えられない
    user_id = await _user(session)
    repo = CaptureRepository(session)
    with_terms = await _capture(repo, user_id)
    without_terms = await _capture(repo, user_id, "!!!")
    await repo.save_capture_terms(
        user_id, capture_id=with_terms.id, tokenizer_version=_VERSION, term_counts={"牛乳": 1}
    )
    await repo.save_capture_terms(
        user_id, capture_id=without_terms.id, tokenizer_version=_VERSION, term_counts={}
    )

    assert await repo.count_term_documents(user_id) == 2
    assert await repo.find_term_postings(user_id, terms=["牛乳"]) == {"牛乳": {with_terms.id: 1}}


async def test_other_users_terms_are_neither_found_nor_counted(session: AsyncSession) -> None:
    owner = await _user(session)
    other = await _user(session)
    repo = CaptureRepository(session)
    mine = await _capture(repo, owner)
    theirs = await _capture(repo, other)
    await repo.save_capture_terms(
        owner, capture_id=mine.id, tokenizer_version=_VERSION, term_counts={"牛乳": 1}
    )
    await repo.save_capture_terms(
        other, capture_id=theirs.id, tokenizer_version=_VERSION, term_counts={"牛乳": 3}
    )

    assert await repo.find_term_postings(owner, terms=["牛乳"]) == {"牛乳": {mine.id: 1}}
    assert await repo.count_term_documents(owner) == 1


async def test_terms_of_someone_elses_capture_are_not_saved(session: AsyncSession) -> None:
    owner = await _user(session)
    stranger = await _user(session)
    repo = CaptureRepository(session)
    capture = await _capture(repo, owner)

    saved = await repo.save_capture_terms(
        stranger, capture_id=capture.id, tokenizer_version=_VERSION, term_counts={"牛乳": 1}
    )
    missing = await repo.save_capture_terms(
        owner, capture_id=uuid7(), tokenizer_version=_VERSION, term_counts={"牛乳": 1}
    )

    assert saved is False
    assert missing is False
    assert await repo.count_term_documents(owner) == 0
    assert await repo.count_term_documents(stranger) == 0


async def test_saving_the_same_terms_twice_changes_nothing(session: AsyncSession) -> None:
    user_id = await _user(session)
    repo = CaptureRepository(session)
    capture = await _capture(repo, user_id)

    for _ in range(2):
        assert await repo.save_capture_terms(
            user_id, capture_id=capture.id, tokenizer_version=_VERSION, term_counts={"牛乳": 2}
        )

    assert await repo.find_term_postings(user_id, terms=["牛乳"]) == {"牛乳": {capture.id: 2}}
    stored = await session.scalar(
        select(func.count())
        .select_from(CaptureTermModel)
        .where(CaptureTermModel.capture_id == capture.id)
    )
    assert stored == 1


async def test_a_new_tokenizer_version_replaces_the_old_terms(session: AsyncSession) -> None:
    user_id = await _user(session)
    repo = CaptureRepository(session)
    capture = await _capture(repo, user_id)
    await repo.save_capture_terms(
        user_id, capture_id=capture.id, tokenizer_version=_VERSION, term_counts={"牛": 1, "乳": 1}
    )

    await repo.save_capture_terms(
        user_id, capture_id=capture.id, tokenizer_version=_OTHER_VERSION, term_counts={"牛乳": 1}
    )

    assert await repo.find_term_postings(user_id, terms=["牛", "乳", "牛乳"]) == {
        "牛乳": {capture.id: 1}
    }
    term_set = await session.get(CaptureTermSetModel, capture.id)
    assert term_set is not None
    assert term_set.tokenizer_version == _OTHER_VERSION


async def test_a_changed_text_replaces_the_old_terms(session: AsyncSession) -> None:
    user_id = await _user(session)
    repo = CaptureRepository(session)
    capture = await _capture(repo, user_id, "牛乳を買う")
    await repo.save_capture_terms(
        user_id, capture_id=capture.id, tokenizer_version=_VERSION, term_counts={"牛乳": 1}
    )
    await session.execute(
        update(CaptureModel).where(CaptureModel.id == capture.id).values(raw_text="卵を買う")
    )

    await repo.save_capture_terms(
        user_id, capture_id=capture.id, tokenizer_version=_VERSION, term_counts={"卵": 1}
    )

    assert await repo.find_term_postings(user_id, terms=["牛乳", "卵"]) == {"卵": {capture.id: 1}}
    term_set = await session.get(CaptureTermSetModel, capture.id)
    assert term_set is not None
    assert term_set.content_hash == hashlib.sha256("卵を買う".encode()).hexdigest()


async def test_deleting_a_capture_deletes_its_terms(session: AsyncSession) -> None:
    user_id = await _user(session)
    repo = CaptureRepository(session)
    capture = await _capture(repo, user_id)
    await repo.save_capture_terms(
        user_id, capture_id=capture.id, tokenizer_version=_VERSION, term_counts={"牛乳": 1}
    )

    assert await repo.delete_capture(user_id, capture_id=capture.id)

    assert await repo.count_term_documents(user_id) == 0
    assert await repo.find_term_postings(user_id, terms=["牛乳"]) == {}


async def test_replacing_the_terms_of_one_capture_leaves_every_other_capture_alone(
    session: AsyncSession,
) -> None:
    owner = await _user(session)
    other = await _user(session)
    repo = CaptureRepository(session)
    target = await _capture(repo, owner)
    sibling = await _capture(repo, owner, "卵を買う")
    stranger = await _capture(repo, other)
    for user_id, capture in ((owner, target), (owner, sibling), (other, stranger)):
        await repo.save_capture_terms(
            user_id, capture_id=capture.id, tokenizer_version=_VERSION, term_counts={"買う": 1}
        )

    # 版が変わり、target だけが作り直される。同じ利用者の別の記録と、他の利用者の記録の語は残る
    await repo.save_capture_terms(
        owner, capture_id=target.id, tokenizer_version=_OTHER_VERSION, term_counts={"牛乳": 1}
    )

    assert await repo.find_term_postings(owner, terms=["買う", "牛乳"]) == {
        "買う": {sibling.id: 1},
        "牛乳": {target.id: 1},
    }
    assert await repo.find_term_postings(other, terms=["買う"]) == {"買う": {stranger.id: 1}}


async def test_two_captures_with_the_same_text_both_get_their_terms(session: AsyncSession) -> None:
    # 同じ利用者が、同じ本文を 2 回記録することは、ありうる。本文の hash と版が同じでも、
    # capture ごとに保存する(別の記録の語の表を、保存済みと見なさない)
    user_id = await _user(session)
    repo = CaptureRepository(session)
    first = await _capture(repo, user_id, "牛乳を買う")
    second = await _capture(repo, user_id, "牛乳を買う")

    for capture in (first, second):
        assert await repo.save_capture_terms(
            user_id, capture_id=capture.id, tokenizer_version=_VERSION, term_counts={"牛乳": 1}
        )

    assert await repo.find_term_postings(user_id, terms=["牛乳"]) == {
        "牛乳": {first.id: 1, second.id: 1}
    }
    assert await repo.count_term_documents(user_id) == 2


async def _completed(
    repo: CaptureRepository, user_id: UUID, raw_text: str = "牛乳を買う"
) -> Capture:
    capture = await _capture(repo, user_id, raw_text)
    assert await repo.update_processing_status(
        capture_id=capture.id,
        processing_generation=capture.processing_generation,
        expected_statuses=(CAPTURE_STATUS_PENDING,),
        status=CAPTURE_STATUS_PROCESSING,
    )
    completed = await repo.complete_capture_classification(
        capture_id=capture.id,
        processing_generation=capture.processing_generation,
        category="shopping",
        route="reminder",
        urgency="normal",
        urgency_score=None,
        confidence=Decimal("0.9"),
        policy_version=CAPTURE_ROUTE_POLICY_VERSION,
        question_version=CAPTURE_QUESTION_VERSION,
        clarification_text=None,
    )
    assert completed is not None
    assert completed.status == CAPTURE_STATUS_COMPLETED
    return completed


# 以降の件数は、全利用者が対象。開発用のデータベースに、他の行が残っていても動くよう、
# 絶対値ではなく、操作の前後の差で確かめる


async def test_a_completed_capture_without_terms_is_stale_until_its_terms_are_saved(
    session: AsyncSession,
) -> None:
    user_id = await _user(session)
    repo = CaptureRepository(session)
    baseline = await repo.count_captures_without_current_terms(tokenizer_version=_VERSION)

    capture = await _completed(repo, user_id)
    assert await repo.count_captures_without_current_terms(tokenizer_version=_VERSION) == (
        baseline + 1
    )

    await repo.save_capture_terms(
        user_id, capture_id=capture.id, tokenizer_version=_VERSION, term_counts={"牛乳": 1}
    )
    assert await repo.count_captures_without_current_terms(tokenizer_version=_VERSION) == baseline


async def test_terms_saved_with_another_version_are_stale(session: AsyncSession) -> None:
    # 辞書を上げて、版を上げたとき。古い版で保存した行は、最新でない
    user_id = await _user(session)
    repo = CaptureRepository(session)
    capture = await _completed(repo, user_id)
    await repo.save_capture_terms(
        user_id, capture_id=capture.id, tokenizer_version=_OTHER_VERSION, term_counts={"牛乳": 1}
    )
    baseline = await repo.count_captures_without_current_terms(tokenizer_version=_OTHER_VERSION)

    assert await repo.count_captures_without_current_terms(tokenizer_version=_VERSION) == (
        baseline + 1
    )


async def test_a_completed_capture_without_any_term_is_current_once_saved(
    session: AsyncSession,
) -> None:
    # 記号だけの記録は、語が 0 件。それでも、語の表に行があれば、最新。行が無いままだと、
    # 何度作り直しても、最新にならない
    user_id = await _user(session)
    repo = CaptureRepository(session)
    baseline = await repo.count_captures_without_current_terms(tokenizer_version=_VERSION)
    capture = await _completed(repo, user_id, "!!!")

    await repo.save_capture_terms(
        user_id, capture_id=capture.id, tokenizer_version=_VERSION, term_counts={}
    )

    assert await repo.count_captures_without_current_terms(tokenizer_version=_VERSION) == baseline


async def test_captures_that_are_not_completed_are_not_counted(session: AsyncSession) -> None:
    # 語は、完了のときに書く。完了していない行は、語が無くて当たり前
    user_id = await _user(session)
    repo = CaptureRepository(session)
    baseline = await repo.count_captures_without_current_terms(tokenizer_version=_VERSION)

    await _capture(repo, user_id)
    processing = await _capture(repo, user_id)
    failed = await _capture(repo, user_id)
    await repo.update_processing_status(
        capture_id=processing.id,
        processing_generation=processing.processing_generation,
        expected_statuses=(CAPTURE_STATUS_PENDING,),
        status=CAPTURE_STATUS_PROCESSING,
    )
    await repo.update_processing_status(
        capture_id=failed.id,
        processing_generation=failed.processing_generation,
        expected_statuses=(CAPTURE_STATUS_PENDING,),
        status=CAPTURE_STATUS_FAILED,
    )

    assert await repo.count_captures_without_current_terms(tokenizer_version=_VERSION) == baseline


async def test_the_stale_count_covers_every_user(session: AsyncSession) -> None:
    # 準備の判定は、システム全体で見る。1 人でも欠けていれば、検索が欠ける
    first = await _user(session)
    second = await _user(session)
    repo = CaptureRepository(session)
    baseline = await repo.count_captures_without_current_terms(tokenizer_version=_VERSION)

    await _completed(repo, first)
    await _completed(repo, second)

    assert await repo.count_captures_without_current_terms(tokenizer_version=_VERSION) == (
        baseline + 2
    )
