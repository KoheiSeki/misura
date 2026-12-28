from dataclasses import replace
from datetime import UTC, datetime
from typing import cast
from uuid import UUID, uuid4, uuid7

import pytest
from profile_helpers import FakeProfileRepository, as_profile_repository
from sqlalchemy.ext.asyncio import AsyncSession

from misura.ai.fake_embedder import FakeTextEmbedder
from misura.modules.captures.constants import (
    CAPTURE_MESSAGE_ROLE_ASSISTANT,
    CAPTURE_STATUS_COMPLETED,
)
from misura.modules.captures.errors import (
    CaptureNotFoundError,
    CaptureNotRepliableError,
    CaptureReplyInvalidError,
)
from misura.modules.captures.repository import CaptureRepository
from misura.modules.captures.service import CaptureService
from misura.modules.captures.types import Capture, CaptureMessage, ReplyToCaptureCommand

_NOW = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
_OWNER = uuid4()


def _reply(user_id: UUID, capture_id: UUID, body: str) -> ReplyToCaptureCommand:
    return ReplyToCaptureCommand(user_id=user_id, capture_id=capture_id, body=body)


def _capture(**overrides: object) -> Capture:
    values: dict[str, object] = {
        "id": uuid7(),
        "user_id": _OWNER,
        "raw_text": "牛乳",
        "status": CAPTURE_STATUS_COMPLETED,
        "idempotency_key": "key-0001",
        "request_hash": "a" * 64,
        "processing_generation": 1,
        "category": "note",
        "route": "clarify",
        "urgency": "normal",
        "confidence": None,
        "policy_version": "p",
        "question_version": "q",
        "processed_at": _NOW,
        "clarification_text": "買いますか。",
        "created_at": _NOW,
        "updated_at": _NOW,
    }
    values.update(overrides)
    return Capture(**values)  # type: ignore[arg-type]


class _Repository:
    def __init__(self, capture: Capture | None, *, repliable: bool = True) -> None:
        self.capture = capture
        self.repliable = repliable
        self.replies: list[tuple[UUID, UUID, str, UUID]] = []
        self.messages: list[CaptureMessage] = []

    async def reply_to_clarification(
        self, user_id: UUID, *, capture_id: UUID, body: str, outbox_id: UUID
    ) -> Capture | None:
        self.replies.append((user_id, capture_id, body, outbox_id))
        if not self.repliable or self.capture is None:
            return None
        return replace(self.capture, status="pending", processing_generation=2)

    async def get_by_id(self, user_id: UUID, *, capture_id: UUID) -> Capture | None:
        if self.capture is None or self.capture.id != capture_id or self.capture.user_id != user_id:
            return None
        return self.capture

    async def list_messages(self, user_id: UUID, *, capture_id: UUID) -> list[CaptureMessage]:
        if await self.get_by_id(user_id, capture_id=capture_id) is None:
            return []
        return self.messages


def _service(repository: _Repository) -> CaptureService:
    return CaptureService(
        cast(AsyncSession, None),
        cast(CaptureRepository, repository),
        FakeTextEmbedder(),
        as_profile_repository(FakeProfileRepository()),
    )


@pytest.mark.asyncio
async def test_reply_strips_the_body_and_books_the_reprocessing() -> None:
    capture = _capture()
    repository = _Repository(capture)

    result = await _service(repository).reply_to_capture(
        _reply(_OWNER, capture.id, "  買い物に入れて \n")
    )

    assert result.status == "pending"
    assert result.processing_generation == 2
    [(user_id, capture_id, body, outbox_id)] = repository.replies
    assert (user_id, capture_id, body) == (_OWNER, capture.id, "買い物に入れて")
    assert outbox_id.version == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("body", ["", "   ", "\n\t"])
async def test_reply_rejects_an_empty_body_without_touching_the_repository(body: str) -> None:
    capture = _capture()
    repository = _Repository(capture)

    with pytest.raises(CaptureReplyInvalidError):
        await _service(repository).reply_to_capture(_reply(_OWNER, capture.id, body))

    assert repository.replies == []


@pytest.mark.asyncio
async def test_reply_accepts_five_hundred_characters_and_rejects_more() -> None:
    capture = _capture()
    repository = _Repository(capture)
    service = _service(repository)

    await service.reply_to_capture(_reply(_OWNER, capture.id, "あ" * 500))
    with pytest.raises(CaptureReplyInvalidError):
        await service.reply_to_capture(_reply(_OWNER, capture.id, "あ" * 501))

    assert len(repository.replies) == 1


@pytest.mark.asyncio
async def test_reply_to_a_capture_that_is_not_waiting_is_a_conflict() -> None:
    capture = _capture(status="processing")
    repository = _Repository(capture, repliable=False)

    with pytest.raises(CaptureNotRepliableError):
        await _service(repository).reply_to_capture(_reply(_OWNER, capture.id, "返信"))


@pytest.mark.asyncio
async def test_reply_to_a_missing_or_foreign_capture_is_not_found() -> None:
    capture = _capture()
    repository = _Repository(capture, repliable=False)

    with pytest.raises(CaptureNotFoundError):
        await _service(repository).reply_to_capture(_reply(uuid4(), capture.id, "返信"))
    with pytest.raises(CaptureNotFoundError):
        await _service(repository).reply_to_capture(_reply(_OWNER, uuid7(), "返信"))


@pytest.mark.asyncio
async def test_list_messages_returns_the_thread_of_an_own_capture() -> None:
    capture = _capture()
    repository = _Repository(capture)
    repository.messages = [
        CaptureMessage(
            capture_id=capture.id,
            position=1,
            role=CAPTURE_MESSAGE_ROLE_ASSISTANT,
            body="買いますか。",
            created_at=_NOW,
        )
    ]

    messages = await _service(repository).list_capture_messages(_OWNER, capture.id)

    assert messages == repository.messages


@pytest.mark.asyncio
async def test_list_messages_of_an_own_capture_without_questions_is_empty() -> None:
    capture = _capture(route="shopping", clarification_text=None)

    messages = await _service(_Repository(capture)).list_capture_messages(_OWNER, capture.id)

    assert messages == []


@pytest.mark.asyncio
async def test_list_messages_hides_a_foreign_capture_as_not_found() -> None:
    capture = _capture()
    repository = _Repository(capture)
    repository.messages = [
        CaptureMessage(
            capture_id=capture.id,
            position=1,
            role=CAPTURE_MESSAGE_ROLE_ASSISTANT,
            body="買いますか。",
            created_at=_NOW,
        )
    ]

    with pytest.raises(CaptureNotFoundError):
        await _service(repository).list_capture_messages(uuid4(), capture.id)
    with pytest.raises(CaptureNotFoundError):
        await _service(repository).list_capture_messages(_OWNER, uuid7())
