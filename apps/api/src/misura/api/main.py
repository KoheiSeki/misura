import re
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID, uuid4

import structlog
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.status import (
    HTTP_401_UNAUTHORIZED,
    HTTP_404_NOT_FOUND,
    HTTP_422_UNPROCESSABLE_CONTENT,
    HTTP_500_INTERNAL_SERVER_ERROR,
)
from structlog.contextvars import bind_contextvars, clear_contextvars

from misura.ai.tokens import tokenize_sudachi
from misura.ai.tracing import close_ai_tracing, configure_ai_tracing
from misura.api.dependencies import get_principal
from misura.api.exception_handlers import register_exception_handlers
from misura.api.health import router as health_router
from misura.api.openapi import ProblemDetailsFastAPI, problem_responses
from misura.api.schemas import (
    ApiResponse,
    EchoRequest,
    EchoResponse,
    HealthResponse,
    ProtectedResourceResponse,
    UserResponse,
)
from misura.auth.principal import Principal
from misura.core.config import get_settings
from misura.core.correlation import new_trace_id
from misura.core.error_reporting import configure_error_reporting, tag_errors
from misura.core.logging import configure_logging
from misura.db.engine import dispose_engine, get_engine
from misura.modules.captures.constants import CAPTURE_KEYWORD_BACKEND_STORED_TERMS
from misura.modules.captures.router import router as captures_router
from misura.modules.digests.router import router as digests_router
from misura.modules.profiles.service import get_owned_resource
from misura.modules.usage.router import router as usage_router

logger = structlog.get_logger(__name__)

ResourceLookup = Callable[[UUID], str]

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_TRACEPARENT_PATTERN = re.compile(r"00-(?P<trace_id>[0-9a-f]{32})-[0-9a-f]{16}-[0-9a-f]{2}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """api の起動と終了の処理。

    起動で、keyword 検索の辞書を先に読み、DB の engine を作る。engine は作るだけで、DB には
    接続しない。`MISURA_DATABASE_URL` の誤りを、最初のリクエストではなく、起動時に見つけるため。
    DB やプーラーが一時的に落ちていても起動できる(生死は `pool_pre_ping` と health check が見る)。
    LangSmith に送る client も作る。終了で、engine を閉じ、プールの接続を解放し、LangSmith に
    残りを送る。

    Raises:
        RuntimeError: `MISURA_DATABASE_URL` が空のとき。api は起動しない。
    """
    if get_settings().keyword_search_backend == CAPTURE_KEYWORD_BACKEND_STORED_TERMS:
        tokenize_sudachi("init")
    get_engine()
    configure_ai_tracing()
    yield
    await dispose_engine()
    await close_ai_tracing()


def _default_resource_lookup(user_id: UUID) -> str:
    return f"resource-for-{user_id}"


def create_app(resource_lookup: ResourceLookup = _default_resource_lookup) -> FastAPI:
    app = ProblemDetailsFastAPI(title="Misura API", version="0.1.0", lifespan=lifespan)
    settings = get_settings()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[origin.strip() for origin in settings.cors_origins.split(",")],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Request-ID",
            "Idempotency-Key",
        ],
        expose_headers=["Retry-After"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        """リクエストごとの ID を決めて、ログに付け、終わりに 1 行のログを出す。

        `x-request-id` と `traceparent` は、外から来る値なので、形を検証し、合わなければ捨てて
        新しく作る(外の値で、リクエストを失敗させず、ログにも、不正な値を入れない)。決めた値は、
        contextvars に入れて、リクエストの中の全てのログに付ける。`request.state` にも入れるのは、
        未処理の例外の handler が、このミドルウェアの `finally` の後に動き、contextvars が
        空になっているため。

        ログは、`finally` で出す。例外が起きても、出るようにするため。例外は、そのまま外へ流す
        (500 の応答は、例外の handler が作る)。応答を受け取れないときは、500 として記録する。
        `/health/` は、probe が頻繁に呼ぶので、ログに出さない。
        """

        clear_contextvars()
        request_id = request.headers.get("x-request-id")
        if request_id is None or not _REQUEST_ID_PATTERN.fullmatch(request_id):
            request_id = str(uuid4())

        traceparent = request.headers.get("traceparent")
        matched_traceparent = traceparent is not None and _TRACEPARENT_PATTERN.fullmatch(
            traceparent
        )
        if matched_traceparent and matched_traceparent["trace_id"] != "0" * 32:
            trace_id = matched_traceparent["trace_id"]
        else:
            trace_id = new_trace_id()
        request.state.request_id = request_id
        request.state.trace_id = trace_id
        bind_contextvars(request_id=request_id, trace_id=trace_id)
        tag_errors(request_id=request_id, trace_id=trace_id)
        started = time.perf_counter()
        status_code = HTTP_500_INTERNAL_SERVER_ERROR

        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request.state.request_id
            return response
        finally:
            if not request.url.path.startswith("/health/"):
                log = logger.info if status_code < HTTP_500_INTERNAL_SERVER_ERROR else logger.error
                log(
                    "request_completed",
                    method=request.method,
                    route=_route_template(request),
                    status_code=status_code,
                    duration_ms=(time.perf_counter() - started) * 1000,
                )
            clear_contextvars()

    @app.post(
        "/api/v1/echo",
        response_model=ApiResponse[EchoResponse],
        operation_id="echoMessage",
        responses=problem_responses(HTTP_422_UNPROCESSABLE_CONTENT, HTTP_500_INTERNAL_SERVER_ERROR),
    )
    async def echo_message(request: EchoRequest) -> ApiResponse[EchoResponse]:
        return ApiResponse(data=EchoResponse(message=request.message))

    @app.get(
        "/api/v1/health",
        response_model=ApiResponse[HealthResponse],
        operation_id="getHealth",
        responses=problem_responses(HTTP_500_INTERNAL_SERVER_ERROR),
    )
    async def get_health() -> ApiResponse[HealthResponse]:
        return ApiResponse(data=HealthResponse(status="ok"))

    @app.get(
        "/api/v1/me",
        response_model=ApiResponse[UserResponse],
        operation_id="getCurrentUser",
        responses=problem_responses(HTTP_401_UNAUTHORIZED, HTTP_500_INTERNAL_SERVER_ERROR),
    )
    async def get_current_user(
        principal: Principal = Depends(get_principal),
    ) -> ApiResponse[UserResponse]:
        return ApiResponse(data=UserResponse(user_id=str(principal.user_id)))

    @app.get(
        "/api/v1/protected-resource",
        response_model=ApiResponse[ProtectedResourceResponse],
        operation_id="getProtectedResource",
        responses=problem_responses(
            HTTP_401_UNAUTHORIZED, HTTP_404_NOT_FOUND, HTTP_500_INTERNAL_SERVER_ERROR
        ),
    )
    async def get_protected_resource(
        principal: Principal = Depends(get_principal),
    ) -> ApiResponse[ProtectedResourceResponse]:
        value = get_owned_resource(principal=principal, repository_lookup=resource_lookup)
        return ApiResponse(data=ProtectedResourceResponse(value=value))

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(captures_router, prefix="/api/v1")
    app.include_router(digests_router, prefix="/api/v1")
    app.include_router(usage_router, prefix="/api/v1")
    return app


def _route_template(request: Request) -> str | None:
    """実際の path の、パスパラメータの値を `{名前}` に置き換えた、経路のテンプレートを返す。

    値の違う path が、別の経路として数えられず、ID などの値も、ログに残らない。
    `scope["route"].path` は、`include_router` の prefix が欠けるので使わない。区切りごとに、
    値と完全に一致するときだけ置き換える(値が、他の区切りの一部と同じでも、壊さないため)。

    Args:
        request: ルーティングが終わった後の、リクエスト。

    Returns:
        経路のテンプレート。どの経路にも合わなかった(404)ときは None。
    """
    if request.scope.get("route") is None:
        return None

    path_params: dict[str, Any] = request.scope.get("path_params", {})
    segments = []
    for segment in request.url.path.split("/"):
        for name, value in path_params.items():
            if segment == str(value):
                segment = "{" + name + "}"
                break
        segments.append(segment)
    return "/".join(segments)


configure_logging(service="api")
configure_error_reporting(service="api")
app = create_app()
