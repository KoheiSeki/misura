from uuid import UUID

from starlette.status import (
    HTTP_400_BAD_REQUEST,
    HTTP_404_NOT_FOUND,
    HTTP_409_CONFLICT,
    HTTP_422_UNPROCESSABLE_CONTENT,
)

from misura.core.errors import ApplicationError


class IdempotencyKeyRequiredError(ApplicationError):
    problem_type = "idempotency-key-required"
    title = "Idempotency-Key required"
    status = HTTP_400_BAD_REQUEST
    detail = "Idempotency-Key header is required."


class IdempotencyKeyInvalidError(ApplicationError):
    problem_type = "idempotency-key-invalid"
    title = "Idempotency-Key invalid"
    status = HTTP_400_BAD_REQUEST
    detail = "Idempotency-Key is invalid."


class MalformedCursorError(ApplicationError):
    problem_type = "malformed-cursor"
    title = "Malformed cursor"
    status = HTTP_400_BAD_REQUEST
    detail = "The pagination cursor is invalid."


class IdempotencyKeyConflictError(ApplicationError):
    problem_type = "idempotency-key-conflict"
    title = "Idempotency-Key conflict"
    status = HTTP_409_CONFLICT
    detail = "Idempotency-Key was reused with a different payload."


class CaptureNotFoundError(ApplicationError):
    problem_type = "capture-not-found"
    title = "Capture not found"
    status = HTTP_404_NOT_FOUND
    detail = "The requested capture does not exist."

    def __init__(self, capture_id: UUID) -> None:
        self.capture_id = capture_id
        super().__init__()


class CaptureTextInvalidError(ApplicationError):
    problem_type = "validation-error"
    title = "Request validation failed"
    status = HTTP_422_UNPROCESSABLE_CONTENT
    detail = "One or more fields are invalid."
    pointer = "/rawText"
    error_code = "invalid"


class CaptureNotEditableError(ApplicationError):
    problem_type = "capture-not-editable"
    title = "Capture cannot be edited"
    status = HTTP_409_CONFLICT
    detail = "The capture cannot be edited in its current state."


class CaptureNotRetryableError(ApplicationError):
    problem_type = "capture-not-retryable"
    title = "Capture cannot be retried"
    status = HTTP_409_CONFLICT
    detail = "Only failed captures can be retried."


class CaptureReplyInvalidError(ApplicationError):
    problem_type = "validation-error"
    title = "Request validation failed"
    status = HTTP_422_UNPROCESSABLE_CONTENT
    detail = "One or more fields are invalid."
    pointer = "/body"
    error_code = "invalid"


class CaptureNotRepliableError(ApplicationError):
    problem_type = "capture-not-repliable"
    title = "Capture cannot be replied to"
    status = HTTP_409_CONFLICT
    detail = "Only a capture waiting for an answer to its clarification can be replied to."


class ScenarioNotAcceptableError(ApplicationError):
    problem_type = "scenario-not-acceptable"
    title = "Scenario cannot be accepted"
    status = HTTP_409_CONFLICT
    detail = "Only a proposed scenario can be accepted."
