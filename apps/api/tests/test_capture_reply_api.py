from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from misura.api.dependencies import get_principal
from misura.api.main import create_app
from misura.auth.principal import Principal
from misura.modules.captures.errors import (
    CaptureNotFoundError,
    CaptureNotRepliableError,
    CaptureReplyInvalidError,
)
from misura.modules.captures.router import _get_capture_service
from misura.modules.captures.types import Capture, CaptureMessage, ReplyToCaptureCommand

OWNER_ID = UUID("11111111-1111-4111-8111-111111111111")
CAPTURE_ID = UUID("0198f0c2-7c1a-7000-8000-000000000001")
MISSING_ID = UUID("0198f0c2-7c1a-7000-8000-000000000099")
_NOW = datetime(2026, 12, 28, 0, 23, tzinfo=UTC)


def _capture(**overrides: object) -> Capture:
    values: dict[str, object] = {
        "id": CAPTURE_ID,
        "user_id": OWNER_ID,
        "raw_text": "牛乳",
        "status": "pending",
        "idempotency_key": "key-0001",
        "request_hash": "a" * 64,
        "processing_generation": 2,
        "category": None,
        "route": None,
        "urgency": None,
        "confidence": None,
        "policy_version": None,
        "question_version": None,
        "processed_at": None,
        "clarification_text": None,
        "created_at": _NOW,
        "updated_at": _NOW,
    }
    values.update(overrides)
    return Capture(**values)  # type: ignore[arg-type]


class FakeCaptureService:
    def __init__(self) -> None:
        self.error: Exception | None = None
        self.replies: list[tuple[UUID, UUID, str]] = []
        self.messages = [
            CaptureMessage(
                capture_id=CAPTURE_ID,
                position=1,
                role="assistant",
                body="買いますか。",
                created_at=_NOW,
            ),
            CaptureMessage(
                capture_id=CAPTURE_ID, position=2, role="user", body="買う", created_at=_NOW
            ),
        ]

    async def reply_to_capture(self, command: ReplyToCaptureCommand) -> Capture:
        self.replies.append((command.user_id, command.capture_id, command.body))
        if self.error is not None:
            raise self.error
        return _capture()

    async def list_capture_messages(self, user_id: UUID, capture_id: UUID) -> list[CaptureMessage]:
        del user_id
        if self.error is not None:
            raise self.error
        return self.messages


def _client(fake: FakeCaptureService, *, authenticated: bool = True) -> TestClient:
    app = create_app()
    app.dependency_overrides[_get_capture_service] = lambda: fake
    if authenticated:
        app.dependency_overrides[get_principal] = lambda: Principal(
            user_id=OWNER_ID, permissions=frozenset()
        )
    return TestClient(app)


def test_reply_endpoints_reject_a_missing_token() -> None:
    client = _client(FakeCaptureService(), authenticated=False)

    post = client.post(f"/api/v1/captures/{CAPTURE_ID}/replies", json={"body": "返信"})
    get = client.get(f"/api/v1/captures/{CAPTURE_ID}/messages")

    assert post.status_code == 401
    assert get.status_code == 401


def test_reply_returns_202_with_the_capture_back_in_pending() -> None:
    fake = FakeCaptureService()

    response = _client(fake).post(f"/api/v1/captures/{CAPTURE_ID}/replies", json={"body": "返信"})

    assert response.status_code == 202
    assert response.headers["location"] == f"/api/v1/captures/{CAPTURE_ID}"
    data = response.json()["data"]
    assert data["status"] == "pending"
    assert data["id"] == str(CAPTURE_ID)
    assert fake.replies == [(OWNER_ID, CAPTURE_ID, "返信")]


@pytest.mark.parametrize("payload", [{}, {"body": 1}, {"text": "返信"}])
def test_reply_rejects_a_malformed_payload_with_422(payload: dict[str, object]) -> None:
    fake = FakeCaptureService()

    response = _client(fake).post(f"/api/v1/captures/{CAPTURE_ID}/replies", json=payload)

    assert response.status_code == 422
    assert fake.replies == []


def test_reply_reports_an_invalid_body_at_the_body_pointer() -> None:
    fake = FakeCaptureService()
    fake.error = CaptureReplyInvalidError()

    response = _client(fake).post(f"/api/v1/captures/{CAPTURE_ID}/replies", json={"body": " "})

    assert response.status_code == 422
    assert response.json()["errors"][0]["pointer"] == "/body"


def test_reply_to_a_capture_that_is_not_waiting_is_409() -> None:
    fake = FakeCaptureService()
    fake.error = CaptureNotRepliableError()

    response = _client(fake).post(f"/api/v1/captures/{CAPTURE_ID}/replies", json={"body": "返信"})

    assert response.status_code == 409
    assert response.json()["type"].endswith("/capture-not-repliable")


def test_reply_to_a_missing_capture_is_404() -> None:
    fake = FakeCaptureService()
    fake.error = CaptureNotFoundError(MISSING_ID)

    response = _client(fake).post(f"/api/v1/captures/{MISSING_ID}/replies", json={"body": "返信"})

    assert response.status_code == 404


def test_messages_are_listed_in_order_with_camel_case_fields() -> None:
    response = _client(FakeCaptureService()).get(f"/api/v1/captures/{CAPTURE_ID}/messages")

    assert response.status_code == 200
    assert response.json()["data"] == [
        {
            "position": 1,
            "role": "assistant",
            "body": "買いますか。",
            "createdAt": "2026-12-28T00:23:00Z",
        },
        {"position": 2, "role": "user", "body": "買う", "createdAt": "2026-12-28T00:23:00Z"},
    ]


def test_messages_of_a_missing_capture_is_404() -> None:
    fake = FakeCaptureService()
    fake.error = CaptureNotFoundError(MISSING_ID)

    response = _client(fake).get(f"/api/v1/captures/{MISSING_ID}/messages")

    assert response.status_code == 404


def test_the_openapi_names_the_two_operations() -> None:
    schema = create_app().openapi()

    reply = schema["paths"]["/api/v1/captures/{capture_id}/replies"]["post"]
    messages = schema["paths"]["/api/v1/captures/{capture_id}/messages"]["get"]
    assert reply["operationId"] == "createCaptureReply"
    assert messages["operationId"] == "listCaptureMessages"
    assert {"202", "401", "404", "409", "422", "429"} <= set(reply["responses"])
