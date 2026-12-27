from typing import Any

from fastapi import FastAPI
from starlette.status import (
    HTTP_400_BAD_REQUEST,
    HTTP_401_UNAUTHORIZED,
    HTTP_404_NOT_FOUND,
    HTTP_409_CONFLICT,
    HTTP_422_UNPROCESSABLE_CONTENT,
    HTTP_429_TOO_MANY_REQUESTS,
    HTTP_500_INTERNAL_SERVER_ERROR,
)

from misura.api.problem_details import ProblemDetails

_DESCRIPTIONS = {
    HTTP_400_BAD_REQUEST: "Bad request.",
    HTTP_401_UNAUTHORIZED: "Authentication failed.",
    HTTP_404_NOT_FOUND: "The requested resource was not found.",
    HTTP_409_CONFLICT: "Conflict.",
    HTTP_422_UNPROCESSABLE_CONTENT: "Request validation failed.",
    HTTP_429_TOO_MANY_REQUESTS: "Too many requests.",
    HTTP_500_INTERNAL_SERVER_ERROR: "An unexpected server error occurred.",
}


def problem_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    return {
        status: {
            "description": _DESCRIPTIONS[status],
            "model": ProblemDetails,
        }
        for status in statuses
    }


class ProblemDetailsFastAPI(FastAPI):
    def openapi(self) -> dict[str, Any]:
        schema = super().openapi()
        for path_item in schema.get("paths", {}).values():
            for operation in path_item.values():
                if not isinstance(operation, dict):
                    continue
                for status, response in operation.get("responses", {}).items():
                    if int(status) < HTTP_400_BAD_REQUEST:
                        continue
                    content = response.get("content", {})
                    json_schema = content.get("application/json")
                    if json_schema == {"schema": {"$ref": "#/components/schemas/ProblemDetails"}}:
                        response["content"] = {"application/problem+json": json_schema}
        return schema
