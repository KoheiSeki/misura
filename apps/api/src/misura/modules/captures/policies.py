from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from misura.ai.classification import (
    CAPTURE_CATEGORIES,
    CAPTURE_CATEGORY_CHAT,
    CAPTURE_QUESTION_VERSION,
    Classification,
)
from misura.ai.scenario_details import ScenarioDetails
from misura.modules.captures.constants import (
    CAPTURE_MESSAGE_ROLE_ASSISTANT,
    CAPTURE_ROUTE_CLARIFY,
    CAPTURE_ROUTE_EXPENSE,
    CAPTURE_ROUTE_REMINDER,
    CAPTURE_SCENARIO_ROUTES,
    CAPTURE_SCENARIO_STATUS_PROPOSED,
    CAPTURE_SCENARIO_TITLE_MAX_LENGTH,
)
from misura.modules.captures.conversation import ConversationTurn
from misura.modules.captures.due import resolve_due_at

# 閾値と版は、ルールを変えたら一緒に変える値なので、ルールの隣に置く
CAPTURE_ROUTE_CONFIDENCE_THRESHOLD = Decimal("0.70")
CAPTURE_ROUTE_POLICY_VERSION = "capture-route-v1"
CAPTURE_SCENARIO_POLICY_VERSION = "capture-scenario-v1"


# 種類が決まったあとに、足りない値を聞く文。聞くことが決まっているので、AI では作らない。
# 答えられないときや、種類が違うときの返し方も書く。同じことを、聞き続けないため
SCENARIO_DETAILS_QUESTIONS: dict[str, str] = {
    CAPTURE_ROUTE_REMINDER: "いつの予定ですか。決まっていなければ「未定」と返してください。",
    CAPTURE_ROUTE_EXPENSE: "金額はいくらですか。支出の記録でなければ「メモ」と返してください。",
}


@dataclass(frozen=True, slots=True)
class ScenarioProposal:
    """Worker が保存する、シナリオの提案 1 件。

    Attributes:
        route: shopping、reminder、expense のいずれか。
        status: 保存時は常に proposed。accepted にできるのは確認 API だけ。
        title: 画面に出すシナリオの題。200 文字まで。長い本文は、切って末尾を「…」にする。
        amount: 円の整数。支出で金額が取れたときだけ。
        policy_version: シナリオを作った policy の版。
        due_at: 期限。UTC の aware な datetime。reminder で解釈できたときだけ。
    """

    route: str
    status: str
    title: str
    amount: int | None
    policy_version: str
    due_at: datetime | None = None


def decide_capture_route(*, category: str, confidence: Decimal) -> str:
    """category と confidence から、処理の route を決める。

    confidence が閾値(0.70)以上なら category をそのまま route にする。
    未満なら clarify にして、聞き返しに回す。

    Args:
        category: 正規化済みの category。
        confidence: 分類の確信度。0 以上 1 以下。

    Returns:
        確定した category、または clarify。
    """

    if confidence >= CAPTURE_ROUTE_CONFIDENCE_THRESHOLD:
        return category
    return CAPTURE_ROUTE_CLARIFY


def normalize_classification(classification: Classification) -> Classification:
    """分類の結果が許可された形か確かめ、不正なら chat の確信度 0 に置き換える。

    category が未知、confidence が範囲外、question_version が現行と違うときは、
    例外にせず chat、確信度 0 にする。route は clarify になり、聞き返しで完了する。

    Args:
        classification: 分類器が返した結果。

    Returns:
        正しければ引数のまま。不正なら置き換えた結果。
    """

    if (
        classification.category not in CAPTURE_CATEGORIES
        or not Decimal("0") <= classification.confidence <= Decimal("1")
        or classification.question_version != CAPTURE_QUESTION_VERSION
    ):
        return replace(
            classification,
            category=CAPTURE_CATEGORY_CHAT,
            confidence=Decimal("0"),
            question_version=CAPTURE_QUESTION_VERSION,
        )

    return classification


def propose_capture_scenario(
    *,
    route: str,
    raw_text: str,
    details: ScenarioDetails,
    written_at: datetime,
    timezone: str,
) -> ScenarioProposal | None:
    """route が実行できるものなら、シナリオの提案を作る。

    shopping、reminder、expense だけが対象。題は、本文を trim し、長ければ切った値にする。
    返信の内容は、題に入れない。金額は expense、期限は reminder のときだけ入れる。

    Args:
        route: 確定した route。
        raw_text: Capture の本文。
        details: AI が読み取った日時と金額。読み取っていなければ、空の値。
        written_at: 本文を記録した日時。aware な datetime。これより前の日は、期限にしない。
        timezone: ユーザーの IANA 名。期限の計算にだけ使う。

    Returns:
        シナリオの提案。route が shopping、reminder、expense 以外なら None。
    """

    if route not in CAPTURE_SCENARIO_ROUTES:
        return None

    title, amount, due_at = (
        _title(raw_text),
        _expense_amount(route, details),
        _due_at(route=route, details=details, written_at=written_at, timezone=timezone),
    )
    return ScenarioProposal(
        route=route,
        status=CAPTURE_SCENARIO_STATUS_PROPOSED,
        title=title,
        amount=amount,
        policy_version=CAPTURE_SCENARIO_POLICY_VERSION,
        due_at=due_at,
    )


def normalize_urgency_score(score: float) -> Decimal | None:
    """Jev の緊急度を、DB に保存できる小数 2 桁の Decimal に直す。

    保存先の `captures.urgency_score` は `numeric(3,2)` で、0 以上 1 以下の
    check がある。範囲外の値は保存せず None を返すので、呼び出し側は
    分類の完了を止めずに、緊急度だけを null で保存できる。float の誤差を
    避けるため、文字列を経由して Decimal にしてから、小数 2 桁に丸める。

    Args:
        score: Jev が返した緊急度。

    Returns:
        0 以上 1 以下なら、小数 2 桁の Decimal。範囲外、または NaN なら None。
    """

    if not 0 <= score <= 1:
        return None
    return Decimal(str(score)).quantize(Decimal("0.01"))


def asked_details_route(turns: Sequence[ConversationTurn]) -> str | None:
    """直前の聞き返しが、日時か金額を聞く文なら、聞いていた route を返す。

    「未定」のような短い返信は、分類の確信が下がる。種類は決まっていたので、もう一度
    聞かずに済むように、質問の文から元の種類を求める。

    Args:
        turns: これまでのやり取り。古い順。空でもよい。

    Returns:
        reminder か expense。直前の聞き返しが、ほかの文なら None。
    """

    questions = [turn.body for turn in turns if turn.role == CAPTURE_MESSAGE_ROLE_ASSISTANT]
    if not questions:
        return None

    for route, question in SCENARIO_DETAILS_QUESTIONS.items():
        if questions[-1] == question:
            return route
    return None


def _title(raw_text: str) -> str:
    """本文から、シナリオの題を作る。

    DB に保存できる長さを超える本文は、切って末尾を「…」にする。切らないと保存に失敗し、
    記録の全体が失敗になるため。全文は、Capture の本文に残っている。

    Args:
        raw_text: Capture の本文。

    Returns:
        前後の空白を除いた題。`CAPTURE_SCENARIO_TITLE_MAX_LENGTH` 文字以下。
    """

    title = raw_text.strip()
    if len(title) <= CAPTURE_SCENARIO_TITLE_MAX_LENGTH:
        return title
    return title[: CAPTURE_SCENARIO_TITLE_MAX_LENGTH - 1] + "…"


def _expense_amount(
    route: str,
    details: ScenarioDetails,
) -> int | None:
    """expense のときだけ、読み取った金額を返す。

    AI が余計な項目を返しても、ほかの種類のシナリオに、金額が混ざらないようにするため。

    Args:
        route: 確定した route。
        details: AI が読み取った値。

    Returns:
        円の整数。expense でない、または読み取れていなければ None。
    """

    if route != CAPTURE_ROUTE_EXPENSE:
        return None
    return details.amount


def _due_at(
    *,
    route: str,
    details: ScenarioDetails,
    written_at: datetime,
    timezone: str,
) -> datetime | None:
    """reminder のときだけ、読み取った日時から期限を求める。

    AI が余計な項目を返しても、ほかの種類のシナリオに、期限が混ざらないようにするため。

    Args:
        route: 確定した route。
        details: AI が読み取った値。
        written_at: 本文を記録した日時。aware な datetime。
        timezone: ユーザーの IANA 名。

    Returns:
        期限。UTC の aware な datetime。reminder でない、または日が決まらなければ None。
    """

    if route != CAPTURE_ROUTE_REMINDER:
        return None
    return resolve_due_at(
        details.due_date, details.due_time, written_at=written_at, timezone=timezone
    )
