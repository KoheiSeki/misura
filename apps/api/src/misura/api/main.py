from collections.abc import Callable
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.status import (
    HTTP_401_UNAUTHORIZED,
    HTTP_404_NOT_FOUND,
    HTTP_422_UNPROCESSABLE_CONTENT,
    HTTP_500_INTERNAL_SERVER_ERROR,
)

from misura.ai.tokens import tokenize_sudachi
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
from misura.core.logging import configure_logging
from misura.db.engine import dispose_engine, get_engine
from misura.modules.captures.constants import CAPTURE_KEYWORD_BACKEND_STORED_TERMS
from misura.modules.captures.router import router as captures_router
from misura.modules.digests.router import router as digests_router
from misura.modules.profiles.service import get_owned_resource

ResourceLookup = Callable[[UUID], str]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """api の起動と終了の処理。

    起動で、keyword 検索の辞書を先に読み、DB の engine を作る。engine は作るだけで、DB には
    接続しない。`MISURA_DATABASE_URL` の誤りを、最初のリクエストではなく、起動時に見つけるため。
    DB やプーラーが一時的に落ちていても起動できる(生死は `pool_pre_ping` と health check が見る)。
    終了で、engine を閉じ、プールの接続を解放する。

    Raises:
        RuntimeError: `MISURA_DATABASE_URL` が空のとき。api は起動しない。
    """
    if get_settings().keyword_search_backend == CAPTURE_KEYWORD_BACKEND_STORED_TERMS:
        tokenize_sudachi("init")
    get_engine()
    yield
    await dispose_engine()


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
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        request.state.request_id = request.headers.get("x-request-id") or str(uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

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
    return app


configure_logging()
app = create_app()
