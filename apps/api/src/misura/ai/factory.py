from misura.ai.classification import CaptureClassifier, ClarificationGenerator
from misura.ai.embedding import TextEmbedder
from misura.ai.fake_clarification import FakeClarificationGenerator
from misura.ai.fake_classifier import FakeCaptureClassifier
from misura.ai.fake_embedder import FakeTextEmbedder
from misura.ai.fake_review_summary import FakeReviewSummarizer
from misura.ai.fake_scenario_details import FakeScenarioDetailsExtractor
from misura.ai.jev_classifier import JevCaptureClassifier
from misura.ai.llm_clarification import LlmClarificationGenerator, SdkClarificationClient
from misura.ai.llm_review_summary import LlmReviewSummarizer, SdkReviewClient
from misura.ai.llm_scenario_details import LlmScenarioDetailsExtractor, SdkScenarioDetailsClient
from misura.ai.provider_embedder import ProviderTextEmbedder, SdkEmbeddingClient
from misura.ai.review_summary import ReviewSummarizer
from misura.ai.scenario_details import ScenarioDetailsExtractor
from misura.ai.usage import AI_OPERATION_EMBED_DOCUMENT, AiCallRecorder, AiOperation
from misura.core.config import get_settings


def build_capture_classifier(
    recorder: AiCallRecorder | None = None,
) -> CaptureClassifier:
    """記録を分類する部品を、設定に応じて作る。

    Jev の API キーを見る。ほかの部品とは、提供元もキーも別なので、分類だけを本物にする
    こともできる。

    Args:
        recorder: AI の呼び出しの記録係。None なら記録しない。fake を選んだときは、AI を
            呼ばないので使わない。

    Returns:
        API キーがあれば Jev の部品。空か、空白だけなら fake。fake は、評価データにある文
        だけを分類し、ほかの文は、確信の低い chat にする(聞き返しになる)。
    """

    if get_settings().jev_api_key.get_secret_value().strip():
        return JevCaptureClassifier(recorder)
    return FakeCaptureClassifier()


def build_clarification_generator(
    recorder: AiCallRecorder | None = None,
) -> ClarificationGenerator:
    """聞き返しの文を作る部品を、設定に応じて作る。

    Args:
        recorder: AI の呼び出しの記録係。None なら記録しない。fake を選んだときは、AI を
            呼ばないので使わない。

    Returns:
        OpenAI の API キーがあれば LLM の部品。空か、空白だけなら、category ごとに決まった
        文を返す fake。
    """

    if get_settings().open_ai_api_key.get_secret_value().strip():
        return LlmClarificationGenerator(SdkClarificationClient(recorder))
    return FakeClarificationGenerator()


def build_text_embedder(
    recorder: AiCallRecorder | None = None,
    *,
    operation: AiOperation = AI_OPERATION_EMBED_DOCUMENT,
) -> TextEmbedder:
    """本文と検索語を embedding にする部品を、設定に応じて作る。

    文を作る LLM とは別の、embedding 用の API キーを見る。提供元を、別々に選べるように
    するため。

    Args:
        recorder: AI の呼び出しの記録係。None なら記録しない。fake を選んだときは、AI を
            呼ばないので使わない。
        operation: 記録する処理の種類。本文なら `AI_OPERATION_EMBED_DOCUMENT`、検索語なら
            `AI_OPERATION_EMBED_QUERY`。ベクトルの作り方は変わらない。

    Returns:
        API キーがあれば、提供元の API を呼ぶ部品。空か、空白だけなら fake。fake の
        ベクトルは、意味の近さを表さないので、意味検索の質は確かめられない。
    """

    if get_settings().open_ai_embedding_api_key.get_secret_value().strip():
        return ProviderTextEmbedder(SdkEmbeddingClient(recorder, operation=operation))
    return FakeTextEmbedder()


def build_review_summarizer(
    recorder: AiCallRecorder | None = None,
) -> ReviewSummarizer:
    """ダイジェストの要約を作る部品を、設定に応じて作る。

    聞き返しの生成と同じ、OpenAI の API キーを見る。

    Args:
        recorder: AI の呼び出しの記録係。None なら記録しない。fake を選んだときは、AI を
            呼ばないので使わない。

    Returns:
        API キーがあれば LLM の部品。空か、空白だけなら、件数だけから決まった文を作る
        fake。どちらで作ったかは、保存する `summary_model` で見分けられる。
    """

    if get_settings().open_ai_api_key.get_secret_value().strip():
        return LlmReviewSummarizer(SdkReviewClient(recorder))
    return FakeReviewSummarizer()


def build_scenario_details_extractor(
    recorder: AiCallRecorder | None = None,
) -> ScenarioDetailsExtractor:
    """予定の日時と支出の金額を読み取る部品を、設定に応じて作る。

    聞き返しの生成と同じ、OpenAI の API キーを見る。キーが無い環境でも、記録の処理が
    最後まで動くように、fake に切り替える。

    Args:
        recorder: AI の呼び出しの記録係。None なら記録しない。fake を選んだときは、AI を
            呼ばないので使わない。

    Returns:
        API キーがあれば LLM の部品。空か、空白だけなら、何も読み取らない fake。
    """

    if get_settings().open_ai_api_key.get_secret_value().strip():
        return LlmScenarioDetailsExtractor(SdkScenarioDetailsClient(recorder))
    return FakeScenarioDetailsExtractor()
