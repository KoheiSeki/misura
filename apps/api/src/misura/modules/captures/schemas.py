from datetime import datetime
from typing import Literal
from uuid import UUID

from misura.core.models import ApiModel


class CreateCaptureRequest(ApiModel):
    """記録の作成の入力。

    rawText は前後の空白を除いて 1 文字以上 2000 文字以下。違反は 422。
    """

    raw_text: str


class UpdateCaptureRequest(ApiModel):
    """記録の本文の更新の入力。

    rawText は作成のときと同じ制約。更新できるのは pending、on_hold、failed の記録だけ。
    """

    raw_text: str


class CaptureResponse(ApiModel):
    """記録 1 件。

    status は pending、processing、on_hold、completed、failed のいずれか。on_hold は、
    今月の AI の上限に達したので、処理を止めている状態で、翌月 1 日に自動で再開する。
    category、route、urgency、confidence、policyVersion、questionVersion、processedAt は、処理が
    終わるまで null。clarificationText は、route が clarify で、答えを待つ聞き返しが
    あるときだけ入る。返信を送ったあとの再処理の間と、聞き返しが 3 回に達したあとは、
    route が clarify でも null。
    scenario は、completed で route が shopping、reminder、expense のときだけ入る。
    """

    id: UUID
    raw_text: str
    status: str
    created_at: datetime
    updated_at: datetime
    category: str | None = None
    route: str | None = None
    urgency: str | None = None
    confidence: float | None = None
    policy_version: str | None = None
    question_version: str | None = None
    processed_at: datetime | None = None
    clarification_text: str | None = None
    scenario: ScenarioResponse | None = None


class ScenarioResponse(ApiModel):
    """記録から作った、やることの提案と、その進み具合。

    status が proposed なら提案、accepted ならユーザーが確認済み。doneAt が入って
    いれば完了済みで、status とは独立している。title は 200 文字までで、長い本文は切って
    末尾を「…」にする。全文は rawText にある。amount は支出で金額が取れたときだけ、
    dueAt は予定で日が決まったときだけ入る。
    """

    route: str
    status: str
    title: str
    amount: int | None = None
    policy_version: str
    due_at: datetime | None = None
    done_at: datetime | None = None


class CreateCaptureReplyRequest(ApiModel):
    """聞き返しへの返信の入力。

    body は前後の空白を除いて 1 文字以上 500 文字以下。違反は 422 で、errors の pointer は
    /body。返信できるのは、completed で route が clarify、かつ clarificationText が入っている
    記録だけ。
    """

    body: str


class CaptureMessageResponse(ApiModel):
    """記録に付いた、聞き返しか返信の 1 件。

    position は記録の中での順番で、1 から始まる。一覧は position の昇順。role は
    assistant(Misura の聞き返し)か user(利用者の返信)。null になる値は無い。
    """

    position: int
    role: Literal["assistant", "user"]
    body: str
    created_at: datetime
