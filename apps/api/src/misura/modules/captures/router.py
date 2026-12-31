from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from misura.ai.factory import build_text_embedder
from misura.ai.usage import AI_OPERATION_EMBED_QUERY
from misura.api.dependencies import RateLimited, get_principal, get_user_session
from misura.api.openapi import problem_responses
from misura.api.rate_limits import AI_RETRY, CAPTURE_CREATE, DEFAULT, SEARCH
from misura.api.schemas import ApiResponse, ApiResponseWithMeta, CursorMeta
from misura.auth.principal import Principal
from misura.core.config import get_settings
from misura.modules.captures.constants import (
    CAPTURE_SEARCH_MODE_DEFAULT,
    STORED_TERMS_READINESS_TTL,
    TODAY_DEFAULT_LIMIT,
    TODAY_MAX_LIMIT,
    CaptureSearchMode,
)
from misura.modules.captures.repository import CaptureRepository
from misura.modules.captures.schemas import (
    CaptureMessageResponse,
    CaptureResponse,
    CreateCaptureReplyRequest,
    CreateCaptureRequest,
    ScenarioResponse,
    UpdateCaptureRequest,
)
from misura.modules.captures.search_readiness import StoredTermsReadiness
from misura.modules.captures.searcher import CaptureSearcher
from misura.modules.captures.service import CaptureService
from misura.modules.captures.types import (
    Capture,
    CaptureMessage,
    CaptureScenario,
    CreateCaptureCommand,
    CreateCaptureResult,
    ListCapturesQuery,
    ReplyToCaptureCommand,
    SearchCapturesQuery,
    TodayCapturesQuery,
    UpdateCaptureCommand,
)
from misura.modules.profiles.repository import ProfileRepository
from misura.modules.usage.recorder import DbAiCallRecorder

router = APIRouter(prefix="/captures", tags=["captures"])

_stored_terms_readiness = StoredTermsReadiness(ttl=STORED_TERMS_READINESS_TTL)


def _get_capture_service(
    session: AsyncSession = Depends(get_user_session),
) -> CaptureService:
    """リクエストごとに、CaptureService を組み立てる。

    Args:
        session: リクエストの DB セッション。repository と profiles が共有する。

    Returns:
        リクエストの session に結び付いた CaptureService。
    """

    return _build_capture_service(session)


def _get_capture_searcher(principal: Principal = Depends(get_principal)) -> CaptureSearcher:
    """検索のための CaptureSearcher を組み立てる。

    リクエストの session(`get_user_session`)には依存させない。依存させると、AI を呼ぶ前に接続を
    取ってしまうため。session は、`CaptureSearcher` が AI の後に開く。

    Args:
        principal: 認証済みの利用者。検索語の embedding の使用量を、この利用者の分として残す。

    Returns:
        設定に合わせて選んだ embedder を持つ CaptureSearcher。
    """

    recorder = DbAiCallRecorder(principal.user_id)
    embedder = build_text_embedder(recorder, operation=AI_OPERATION_EMBED_QUERY)
    return CaptureSearcher(embedder, _build_capture_service)


def _build_capture_service(session: AsyncSession) -> CaptureService:
    """session に結び付いた CaptureService を作る。

    リクエストの session を使う経路と、自分で session を開く検索とで、同じ構成にするため、
    関数に分けている。

    Args:
        session: DB セッション。repository と profiles が共有する。

    Returns:
        キーワード検索の方式を、設定に合わせて選んだ CaptureService。
    """

    repository = CaptureRepository(session=session)
    profile = ProfileRepository(session=session)
    return CaptureService(
        session=session,
        repository=repository,
        profiles=profile,
        keyword_backend=get_settings().keyword_search_backend,
        terms_readiness=_stored_terms_readiness,
    )


@router.post(
    "",
    operation_id="createCapture",
    response_model=ApiResponse[CaptureResponse],
    responses={
        status.HTTP_200_OK: {"model": ApiResponse[CaptureResponse]},
        **problem_responses(
            status.HTTP_400_BAD_REQUEST,
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_409_CONFLICT,
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            status.HTTP_429_TOO_MANY_REQUESTS,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        ),
    },
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(RateLimited(rule=CAPTURE_CREATE))],
)
async def create_capture(
    body: CreateCaptureRequest,
    response: Response,
    principal: Principal = Depends(get_principal),
    service: CaptureService = Depends(_get_capture_service),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    """記録を作り、AI による処理を予約する。

    処理は非同期で、作成直後の status は pending。処理が終わるまで、単体取得で
    status を確かめる。Idempotency-Key ヘッダーが必須で、同じキーと本文の再送は
    新しく作らず、既存の記録を 200 で返す。新規は 202。キーが無い、または形式が
    不正なら 400。同じキーで本文が違えば 409。本文は前後の空白を除いて 1 文字以上
    2000 文字以下で、違反は 422。
    """

    command = CreateCaptureCommand(
        user_id=principal.user_id,
        raw_text=body.raw_text,
        idempotency_key=idempotency_key,
    )
    result: CreateCaptureResult = await service.create_capture(command)

    response.status_code = status.HTTP_202_ACCEPTED if result.created else status.HTTP_200_OK
    response.headers["Location"] = f"/api/v1/captures/{result.capture.id}"
    return ApiResponse(data=_to_capture_response(result.capture))


@router.post(
    "/{capture_id}/retry",
    operation_id="retryCapture",
    response_model=ApiResponse[CaptureResponse],
    status_code=status.HTTP_202_ACCEPTED,
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_409_CONFLICT,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    dependencies=[Depends(RateLimited(rule=AI_RETRY))],
)
async def retry_capture(
    capture_id: UUID,
    response: Response,
    principal: Principal = Depends(get_principal),
    service: CaptureService = Depends(_get_capture_service),
):
    """failed の記録を、もう一度処理に回す。

    処理の世代が 1 つ進み、status は pending に戻る。成功は 202。failed 以外の
    記録は 409。自分の記録でない、または無ければ 404。
    """

    capture = await service.retry_capture(principal.user_id, capture_id)
    response.headers["Location"] = f"/api/v1/captures/{capture.id}"
    return ApiResponse(data=_to_capture_response(capture))


@router.post(
    "/{capture_id}/replies",
    operation_id="createCaptureReply",
    response_model=ApiResponse[CaptureResponse],
    status_code=status.HTTP_202_ACCEPTED,
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_409_CONFLICT,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    dependencies=[Depends(RateLimited(rule=AI_RETRY))],
)
async def create_capture_reply(
    capture_id: UUID,
    body: CreateCaptureReplyRequest,
    response: Response,
    principal: Principal = Depends(get_principal),
    service: CaptureService = Depends(_get_capture_service),
):
    """聞き返しへの返信を送り、記録を、もう一度処理に回す。

    返信は、記録のやり取りに足される。記録の本文は変わらない。処理の世代が 1 つ進み、
    status は pending に戻り、clarificationText は null になる。処理が終わると、分類が
    決まるか、次の聞き返しが clarificationText に入る。聞き返しは 3 回まで。成功は 202 で、
    Location に記録の URL を返す。

    body が空白だけ、または 500 文字を超えるときは 422。答えを待つ聞き返しが無い記録
    (処理中、聞き返しの無い完了、返信済みで再処理を待つ記録)は 409。自分の記録でない、
    または無ければ 404。
    """

    command = ReplyToCaptureCommand(
        user_id=principal.user_id, capture_id=capture_id, body=body.body
    )
    capture = await service.reply_to_capture(command)
    response.headers["Location"] = f"/api/v1/captures/{capture.id}"
    return ApiResponse(data=_to_capture_response(capture))


@router.post(
    "/{capture_id}/scenario/accept",
    operation_id="acceptCaptureScenario",
    response_model=ApiResponse[CaptureResponse],
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_409_CONFLICT,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    dependencies=[Depends(RateLimited(rule=DEFAULT))],
)
async def accept_capture_scenario(
    capture_id: UUID,
    response: Response,
    principal: Principal = Depends(get_principal),
    service: CaptureService = Depends(_get_capture_service),
):
    """提案されたシナリオを、確認して accepted にする。

    確認できるのは所有者だけで、proposed のシナリオに限る。成功は 200 で、更新後の
    記録を返す。自分の記録でない、またはシナリオが無ければ 404。確認済みなど、
    proposed でないシナリオは 409。
    """

    capture = await service.accept_capture_scenario(principal.user_id, capture_id)
    response.headers["Location"] = f"/api/v1/captures/{capture.id}"
    return ApiResponse(data=_to_capture_response(capture))


@router.post(
    "/{capture_id}/scenario/done",
    operation_id="markCaptureScenarioDone",
    response_model=ApiResponse[CaptureResponse],
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    dependencies=[Depends(RateLimited(rule=DEFAULT))],
)
async def mark_capture_scenario_done(
    capture_id: UUID,
    principal: Principal = Depends(get_principal),
    service: CaptureService = Depends(_get_capture_service),
):
    """記録のシナリオを、完了にする。

    今日やることから外れる。繰り返し呼んでも結果は同じで、200 を返す。完了にした
    時刻は、最初に呼んだときのものが残る。シナリオを確認済み(accepted)にして
    いなくても、完了にできる。成功は 200 で、更新後の記録を返す。自分の記録でない、
    記録が無い、またはシナリオが無ければ、理由を区別せず 404。
    """

    capture = await service.set_capture_scenario_done(principal.user_id, capture_id, done=True)
    return ApiResponse(data=_to_capture_response(capture))


@router.get(
    "/today",
    operation_id="listTodayCaptures",
    response_model=ApiResponse[list[CaptureResponse]],
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    dependencies=[Depends(RateLimited(rule=DEFAULT))],
)
async def list_today_captures(
    limit: Annotated[int, Query(ge=1, le=TODAY_MAX_LIMIT)] = TODAY_DEFAULT_LIMIT,
    principal: Principal = Depends(get_principal),
    service: CaptureService = Depends(_get_capture_service),
):
    """今日やることを、優先度の高い順に返す。

    自分の未完了のシナリオのうち、期限が今日までのものが対象。期限を過ぎたものも
    含む。今日の終わりは、プロフィールの timezone の暦日で決まる。緊急度が高い
    ものと、期限が近いものが上に来る。同じ優先度のときの順序は、毎回同じになる。

    limit は 1 以上 20 以下で、未指定は 5。範囲外は 422。対象が無ければ空の配列を
    返し、404 にはしない。
    """

    query = TodayCapturesQuery(user_id=principal.user_id, limit=limit)
    captures = await service.list_today_captures(query)
    return ApiResponse(data=[_to_capture_response(capture) for capture in captures])


@router.get(
    "/search",
    operation_id="searchCaptures",
    response_model=ApiResponse[list[CaptureResponse]],
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    dependencies=[Depends(RateLimited(rule=SEARCH))],
)
async def search_captures(
    q: str = Query(min_length=1, max_length=200),
    mode: Annotated[CaptureSearchMode, Query()] = CAPTURE_SEARCH_MODE_DEFAULT,
    principal: Principal = Depends(get_principal),
    searcher: CaptureSearcher = Depends(_get_capture_searcher),
):
    """完了した記録を、自分の分だけ検索する。

    mode を省くと hybrid で検索する。mode=hybrid は、本文の語の重なりと意味の近さの
    両方の順位をまとめる。mode=keyword は本文の語の重なりだけ、mode=semantic は意味の
    近さだけで選ぶ。
    近い順に最大20件を返し、見つからなければ空配列を返す。
    """

    query = SearchCapturesQuery(user_id=principal.user_id, q=q, mode=mode)
    captures = await searcher.search(query)
    return ApiResponse(data=[_to_capture_response(capture) for capture in captures])


@router.get(
    "/{capture_id}",
    operation_id="getCapture",
    response_model=ApiResponse[CaptureResponse],
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    dependencies=[Depends(RateLimited(rule=DEFAULT))],
)
async def get_capture(
    capture_id: UUID,
    principal: Principal = Depends(get_principal),
    service: CaptureService = Depends(_get_capture_service),
):
    """記録を 1 件取得する。シナリオと聞き返し文があれば、あわせて返す。

    処理中かどうかは status で分かる。自分の記録でない、または無ければ 404。
    """

    capture: Capture = await service.get_capture(principal.user_id, capture_id)
    return ApiResponse(data=_to_capture_response(capture))


@router.get(
    "",
    operation_id="listCaptures",
    response_model=ApiResponseWithMeta[list[CaptureResponse], CursorMeta],
    responses=problem_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    dependencies=[Depends(RateLimited(rule=DEFAULT))],
)
async def list_captures(
    limit: int = Query(default=20, ge=1, le=50),
    cursor: str | None = Query(default=None),
    principal: Principal = Depends(get_principal),
    service: CaptureService = Depends(_get_capture_service),
):
    """自分の記録を、新しい順に一覧で返す。

    limit は 1 以上 50 以下で、未指定は 20。続きは、前の応答の meta.nextCursor を
    cursor に渡して取得する。cursor が不正なら 400。
    """

    query = ListCapturesQuery(user_id=principal.user_id, limit=limit, cursor=cursor)
    page = await service.list_captures(query)

    meta = CursorMeta(next_cursor=page.next_cursor, has_next_page=page.has_next_page)
    return ApiResponseWithMeta(
        data=[_to_capture_response(capture) for capture in page.items], meta=meta
    )


@router.get(
    "/{capture_id}/messages",
    operation_id="listCaptureMessages",
    response_model=ApiResponse[list[CaptureMessageResponse]],
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    dependencies=[Depends(RateLimited(rule=DEFAULT))],
)
async def list_capture_messages(
    capture_id: UUID,
    principal: Principal = Depends(get_principal),
    service: CaptureService = Depends(_get_capture_service),
):
    """記録に付いた、聞き返しと返信を、古い順に返す。

    記録の詳細に、やり取りを出すために使う。聞き返しの無い記録は、空の一覧で 200。
    自分の記録でない、または無ければ 404。
    """

    messages = await service.list_capture_messages(principal.user_id, capture_id)
    return ApiResponse(data=[_to_capture_message_response(message) for message in messages])


@router.patch(
    "/{capture_id}",
    operation_id="updateCapture",
    response_model=ApiResponse[CaptureResponse],
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_409_CONFLICT,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    dependencies=[Depends(RateLimited(rule=DEFAULT))],
)
async def update_capture(
    capture_id: UUID,
    body: UpdateCaptureRequest,
    principal: Principal = Depends(get_principal),
    service: CaptureService = Depends(_get_capture_service),
):
    """記録の本文を更新する。

    更新できるのは pending、on_hold、failed の記録だけ。処理中と完了済みは 409。本文は
    前後の空白を除いて 1 文字以上 2000 文字以下で、違反は 422。自分の記録でない、
    または無ければ 404。
    """

    command = UpdateCaptureCommand(
        user_id=principal.user_id, capture_id=capture_id, raw_text=body.raw_text
    )
    capture: Capture = await service.update_capture(command)
    return ApiResponse(data=_to_capture_response(capture))


@router.delete(
    "/{capture_id}",
    operation_id="deleteCapture",
    response_model=None,
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(RateLimited(rule=DEFAULT))],
)
async def delete_capture(
    capture_id: UUID,
    principal: Principal = Depends(get_principal),
    service: CaptureService = Depends(_get_capture_service),
):
    """記録を削除する。

    シナリオと embedding も一緒に消える。成功は 204 で本文は無い。自分の記録でない、
    または無ければ 404。
    """

    await service.delete_capture(principal.user_id, capture_id)


@router.delete(
    "/{capture_id}/scenario/done",
    operation_id="unmarkCaptureScenarioDone",
    response_model=ApiResponse[CaptureResponse],
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    dependencies=[Depends(RateLimited(rule=DEFAULT))],
)
async def unmark_capture_scenario_done(
    capture_id: UUID,
    principal: Principal = Depends(get_principal),
    service: CaptureService = Depends(_get_capture_service),
):
    """記録のシナリオを、未完了に戻す。

    完了にしていなくても呼べて、その場合も 200 を返す。戻した記録は、期限などの
    条件が合えば、今日やることに再び出る。成功は 200 で、更新後の記録を返す。本文は
    空にならず、204 ではない。自分の記録でない、記録が無い、またはシナリオが無ければ、
    理由を区別せず 404。
    """

    capture = await service.set_capture_scenario_done(principal.user_id, capture_id, done=False)
    return ApiResponse(data=_to_capture_response(capture))


def _to_capture_response(capture: Capture) -> CaptureResponse:
    """ドメインの Capture を、API のレスポンスに直す。

    Args:
        capture: シナリオ付きでもよい Capture。

    Returns:
        confidence を float にし、シナリオがあれば ScenarioResponse に直した結果。
    """

    return CaptureResponse(
        id=capture.id,
        raw_text=capture.raw_text,
        status=capture.status,
        created_at=capture.created_at,
        updated_at=capture.updated_at,
        category=capture.category,
        route=capture.route,
        urgency=capture.urgency,
        confidence=(float(capture.confidence) if capture.confidence is not None else None),
        policy_version=capture.policy_version,
        question_version=capture.question_version,
        processed_at=capture.processed_at,
        clarification_text=capture.clarification_text,
        scenario=_to_scenario_response(capture.scenario),
    )


def _to_capture_message_response(message: CaptureMessage) -> CaptureMessageResponse:
    """ドメインの CaptureMessage を、API のレスポンスに直す。

    Args:
        message: 記録に付いたメッセージ。

    Returns:
        API のレスポンスのメッセージ。
    """

    return CaptureMessageResponse(
        position=message.position,
        role=message.role,
        body=message.body,
        created_at=message.created_at,
    )


def _to_scenario_response(scenario: CaptureScenario | None) -> ScenarioResponse | None:
    """ドメインの CaptureScenario を、API のレスポンスに直す。

    Args:
        scenario: シナリオ。無ければ None。

    Returns:
        ScenarioResponse。scenario が None なら None。
    """

    if scenario is None:
        return None
    return ScenarioResponse(
        route=scenario.route,
        status=scenario.status,
        title=scenario.title,
        amount=scenario.amount,
        policy_version=scenario.policy_version,
        due_at=scenario.due_at,
        done_at=scenario.done_at,
    )
