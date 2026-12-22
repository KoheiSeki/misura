from collections.abc import Callable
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
from misura.core.timezone import utc_now
from misura.modules.captures.constants import CAPTURE_ROUTE_CLARIFY
from misura.modules.captures.policies import (
    ScenarioProposal,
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
        raw_text: 解析する本文。
        processing_generation: job が想定する処理の世代。保存のときの、世代の確認に使う。
        timezone: 所有者のタイムゾーン。リマインダーのシナリオの日時の計算に使う。
        has_same_content_embedding: 同じ本文の embedding が保存済みか。True なら、
            embedding を作り直さない。
    """

    capture_id: UUID
    user_id: UUID
    raw_text: str
    processing_generation: int
    timezone: str
    has_same_content_embedding: bool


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
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        """解析に使う AI の部品と、時計を受け取る。

        Args:
            classifier: 本文を分類する部品。
            generator: 確認質問の文を作る部品。
            embedder: 本文の embedding を作る部品。
            clock: 現在時刻を返す関数。リマインダーの日時の基準になる。試験で差し替える。
        """
        self._classifier = classifier
        self._generator = generator
        self._embedder = embedder
        self._clock = clock

    async def analyze(self, capture_input: CaptureProcessingInput) -> CaptureAnalysis:
        """本文を分類し、route に応じて確認質問とシナリオを作り、embedding を作る。

        分類の結果は、保存する前に正規化する。確認質問は route が clarify のときだけ作る。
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
        classification = await self._classifier.classify_capture(
            capture_input.raw_text,
            question_version=CAPTURE_QUESTION_VERSION,
        )
        normalized_classification = normalize_classification(classification)
        urgency_score = normalize_urgency_score(normalized_classification.urgency_score)
        route = decide_capture_route(
            category=normalized_classification.category,
            confidence=normalized_classification.confidence,
        )
        clarification_text: str | None = None
        if route == CAPTURE_ROUTE_CLARIFY:
            generated = await self._generator.generate_clarification(
                capture_input.raw_text,
                category=normalized_classification.category,
            )
            clarification_text = normalize_clarification_text(generated)

        scenario = propose_capture_scenario(
            route=route,
            raw_text=capture_input.raw_text,
            now=self._clock(),
            timezone=capture_input.timezone,
        )

        embedding: Embedding | None = None
        if capture_input.raw_text.strip() and not capture_input.has_same_content_embedding:
            embedding = await self._embedder.embed_text(capture_input.raw_text)
        return CaptureAnalysis(
            category=normalized_classification.category,
            route=route,
            urgency_score=urgency_score,
            confidence=normalized_classification.confidence,
            question_version=normalized_classification.question_version,
            clarification_text=clarification_text,
            scenario=scenario,
            embedding=embedding,
        )
