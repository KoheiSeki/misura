from decimal import Decimal

from typesafe_sdk import AsyncTypeSafeClient, Choice, RetryPolicy, Score
from typesafe_sdk._core.errors import (
    TypeSafeAPIConnectionError,
    TypeSafeAPITimeoutError,
    TypeSafeInternalServerError,
)
from typesafe_sdk._core.response_types import ChoiceAnswer, ScoreAnswer

from misura.ai.classification import (
    CAPTURE_CATEGORY_CRITERIA,
    CallUsage,
    Classification,
    ClassificationTimeoutError,
)
from misura.ai.usage import AI_OPERATION_CLASSIFY, AiCallRecorder, track_ai_call
from misura.core.config import get_settings

JEV_MODEL = "jev-1.13.0"


class JevCaptureClassifier:
    """Jev の API を使う、`CaptureClassifier` の実装。

    category と緊急度を、1 回の呼び出しで求める。
    """

    def __init__(self, recorder: AiCallRecorder | None = None) -> None:
        """記録係を受け取る。

        Args:
            recorder: AI の呼び出しの記録係。None なら記録しない。
        """

        self._recorder = recorder

    async def classify_capture(self, text: str, *, question_version: str) -> Classification:
        async with AsyncTypeSafeClient(
            api_key=get_settings().jev_api_key.get_secret_value(),
            model=JEV_MODEL,
            retry=RetryPolicy(max_retries=0),
        ) as client:
            questions = {
                "category": Choice(
                    instructions="次の一文を、許可された category のどれか1つに分類する。",
                    criteria=CAPTURE_CATEGORY_CRITERIA,
                ),
                "urgency": Score(
                    instructions="この一文の緊急度を0から1で採点する。",
                    criteria=["急がない", "通常", "急ぐ"],
                ),
            }
            try:
                async with track_ai_call(
                    self._recorder,
                    operation=AI_OPERATION_CLASSIFY,
                    model=JEV_MODEL,
                    input_text=text,
                ) as call:
                    result = await client.system_one(state=text, questions=questions)
                    call.input_tokens = result.usage.input_tokens
                    call.output_tokens = result.usage.output_tokens
                    call.output_text = f"{result.choices} {result.scores}"
                category_answer: ChoiceAnswer | None = result.choices.get("category")
                urgency_answer: ScoreAnswer | None = result.scores.get("urgency")

                has_category: bool = (
                    category_answer is not None and category_answer.choice is not None
                )
                has_urgency: bool = urgency_answer is not None and urgency_answer.score is not None

                return Classification(
                    category=(result.choices["category"].choice if has_category else "unknown"),
                    confidence=(
                        Decimal(str(result.choices["category"].confidence))
                        if has_category
                        else Decimal("0")
                    ),
                    urgency_score=(result.scores["urgency"].score if has_urgency else 0.0),
                    question_version=question_version,
                    usage=CallUsage(
                        input_tokens=result.usage.input_tokens,
                        output_tokens=result.usage.output_tokens,
                    ),
                )
            except (
                TypeSafeAPITimeoutError,
                TypeSafeAPIConnectionError,
                TypeSafeInternalServerError,
            ) as error:
                raise ClassificationTimeoutError() from error
