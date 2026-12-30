from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from misura.ai.classification import (
    CAPTURE_QUESTION_VERSION,
    CaptureClassifier,
    ClarificationGenerator,
    normalize_clarification_text,
)
from misura.ai.embedding import Embedding, TextEmbedder
from misura.ai.scenario_details import ScenarioDetails, ScenarioDetailsExtractor
from misura.modules.captures.constants import (
    CAPTURE_ROUTE_CLARIFY,
    CAPTURE_ROUTE_EXPENSE,
    CAPTURE_ROUTE_REMINDER,
)
from misura.modules.captures.conversation import (
    ConversationTurn,
    build_conversation_text,
    build_scenario_details_text,
    can_ask_again,
)
from misura.modules.captures.policies import (
    SCENARIO_DETAILS_QUESTIONS,
    ScenarioProposal,
    asked_details_route,
    decide_capture_route,
    normalize_classification,
    normalize_urgency_score,
    propose_capture_scenario,
)


@dataclass(frozen=True, slots=True)
class CaptureProcessingInput:
    """AI の解析に必要な値を、DB の外へ持ち出すための入力。

    `claim_capture` が、transaction の中で読んで返す。ORM のオブジェクトではなく、
    値だけの dataclass にするのは、commit のあとで session の外から使うため。
    解析の間は DB 接続を持たないので、ここに無い値は、解析器から読めない。

    Attributes:
        capture_id: 処理する Capture の id。
        user_id: Capture の所有者。
        raw_text: 記録の元の本文。返信を足しても変わらない。embedding と検索は、これを使う。
        processing_generation: job が想定する処理の世代。保存のときの、世代の確認に使う。
        timezone: 所有者のタイムゾーン。リマインダーのシナリオの日時の計算に使う。
        has_same_content_embedding: 同じ本文の embedding が保存済みか。True なら、
            embedding を作り直さない。
        created_at: 記録した日時。「明日」などの日を、ここから数える。処理した日時から
            数えると、返信ややり直しが後日のとき、期限がずれるため。
        conversation: これまでの聞き返しと返信。古い順。最初の処理では空。
            `raw_text` には含めない。解析器が、`build_conversation_text` で本文と合わせて、
            AI に渡す。
    """

    capture_id: UUID
    user_id: UUID
    raw_text: str
    processing_generation: int
    timezone: str
    has_same_content_embedding: bool
    created_at: datetime
    conversation: tuple[ConversationTurn, ...] = ()


@dataclass(frozen=True, slots=True)
class CaptureAnalysis:
    """AI の解析の結果。`complete_capture` が、この値を保存する。

    分類の結果は、正規化したあとの値を持つ。`urgency` と `policy_version` のような、
    AI の結果ではない定数は、保存する側(`complete_capture`)が足す。Capture の id や
    世代は、`CaptureProcessingInput` が持つので、ここには持たない。

    Attributes:
        category: 正規化済みの category。
        route: 確定した route。
        urgency_score: 緊急度。範囲外のときは None。
        confidence: 分類の確信度。
        question_version: 分類に使った質問の版。
        clarification_text: 聞き返し文。route が clarify でなければ None。
        scenario: 保存するシナリオの提案。route が shopping、reminder、expense 以外なら None。
        embedding: 保存する embedding。作らなかったときは None。
    """

    category: str
    route: str
    urgency_score: Decimal | None
    confidence: Decimal
    question_version: str
    clarification_text: str | None
    scenario: ScenarioProposal | None
    embedding: Embedding | None


class CaptureAnalyzer:
    """AI で Capture の本文を解析し、保存する値を組み立てる。DB には触れない。

    分類、確認質問、シナリオ、embedding をここで作る。リポジトリも session も受け取らない
    ので、AI の呼び出しの間に、DB 接続や行ロックを握らない。DB から読む値(タイムゾーン、
    embedding の有無)は、入力(`CaptureProcessingInput`)で受け取る。
    """

    def __init__(
        self,
        classifier: CaptureClassifier,
        generator: ClarificationGenerator,
        embedder: TextEmbedder,
        extractor: ScenarioDetailsExtractor,
    ) -> None:
        """解析に使う AI の部品を受け取る。

        Args:
            classifier: 本文を分類する部品。
            generator: 確認質問の文を作る部品。
            embedder: 本文の embedding を作る部品。
            extractor: 予定の日時と、支出の金額を読み取る部品。
        """

        self._classifier = classifier
        self._generator = generator
        self._embedder = embedder
        self._extractor = extractor

    async def analyze(self, capture_input: CaptureProcessingInput) -> CaptureAnalysis:
        """本文とやり取りを分類し、route に応じた確認質問、シナリオ、embedding を作る。

        分類と確認質問は、本文に、聞き返しと返信を足した文字列(`build_conversation_text`)を
        読む。やり取りが無いときは、本文のまま。シナリオの題と embedding は、元の本文だけから
        作る。題が、やり取りの見出しを含まないようにし、embedding と検索を、本文のままにするため。

        route が reminder か expense のときだけ、日時か金額を、本文と返信から AI で読み取る。
        必要な値が書かれていなければ、route を clarify に変え、決まった文で聞き返す。category は
        変えない。シナリオは、返信を受けて分類し直したときに作る。すでに 3 回聞いていれば、
        聞き返さず、値の無いシナリオを作る。

        この文への返信のあとで、分類の確信が足りないときは、聞いていた種類のまま進める。
        「未定」のような短い返信で、種類をもう一度聞かないため。確信があれば、その種類に変える。

        分類の結果は、保存する前に正規化する。確認質問は、route が clarify で、さらに
        聞き返せるとき(`can_ask_again`。聞き返しは 3 回まで)だけ作る。3 回聞いても
        clarify のときは、route を clarify のまま、確認質問を持たない結果にする。
        シナリオは route が shopping、reminder、expense のときだけ作り、タイムゾーンは
        期限の計算に使う。embedding は、本文が空白だけのときと、同じ本文のものが保存済み
        (`has_same_content_embedding`)のときは作らない。AI の呼び出しが失敗したときは、
        例外をそのまま投げる。再試行や失敗の扱いは、呼び出し側(job)が決める。

        Args:
            capture_input: `claim_capture` が返した、解析の入力。

        Returns:
            保存する値をまとめた解析結果。

        Raises:
            ClarificationProviderError: 確認質問の生成に失敗したとき。
            ClassificationTimeoutError: 分類がタイムアウトしたとき。
        """

        conversation_text = build_conversation_text(
            capture_input.raw_text, capture_input.conversation
        )
        classification = await self._classifier.classify_capture(
            conversation_text,
            question_version=CAPTURE_QUESTION_VERSION,
        )
        normalized_classification = normalize_classification(classification)
        urgency_score = normalize_urgency_score(normalized_classification.urgency_score)
        route = decide_capture_route(
            category=normalized_classification.category,
            confidence=normalized_classification.confidence,
        )
        category = normalized_classification.category
        if route == CAPTURE_ROUTE_CLARIFY:
            asked_route = asked_details_route(capture_input.conversation)
            if asked_route is not None:
                category = route = asked_route
        clarification_text: str | None = None
        if route == CAPTURE_ROUTE_CLARIFY and can_ask_again(capture_input.conversation):
            generated = await self._generator.generate_clarification(
                conversation_text,
                category=category,
            )
            clarification_text = normalize_clarification_text(generated)
        details = ScenarioDetails()
        if route in (CAPTURE_ROUTE_REMINDER, CAPTURE_ROUTE_EXPENSE):
            text = build_scenario_details_text(
                capture_input.raw_text,
                capture_input.conversation,
                created_at=capture_input.created_at,
                timezone=capture_input.timezone,
            )
            details = await self._extractor.extract(text, category=route)
            if details.should_ask and can_ask_again(capture_input.conversation):
                clarification_text = SCENARIO_DETAILS_QUESTIONS[route]
                route = CAPTURE_ROUTE_CLARIFY

        scenario = propose_capture_scenario(
            route=route,
            raw_text=capture_input.raw_text,
            details=details,
            written_at=capture_input.created_at,
            timezone=capture_input.timezone,
        )

        embedding: Embedding | None = None
        if capture_input.raw_text.strip() and not capture_input.has_same_content_embedding:
            embedding = await self._embedder.embed_text(capture_input.raw_text)
        return CaptureAnalysis(
            category=category,
            route=route,
            urgency_score=urgency_score,
            confidence=normalized_classification.confidence,
            question_version=normalized_classification.question_version,
            clarification_text=clarification_text,
            scenario=scenario,
            embedding=embedding,
        )
