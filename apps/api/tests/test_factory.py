from types import SimpleNamespace

from pydantic import SecretStr

from misura.ai import factory
from misura.ai.factory import (
    build_capture_classifier,
    build_clarification_generator,
    build_review_summarizer,
    build_scenario_details_extractor,
    build_text_embedder,
)
from misura.ai.fake_clarification import FakeClarificationGenerator
from misura.ai.fake_classifier import FakeCaptureClassifier
from misura.ai.fake_embedder import FakeTextEmbedder
from misura.ai.fake_review_summary import FakeReviewSummarizer
from misura.ai.fake_scenario_details import FakeScenarioDetailsExtractor
from misura.ai.jev_classifier import JevCaptureClassifier
from misura.ai.llm_clarification import LlmClarificationGenerator
from misura.ai.llm_review_summary import LlmReviewSummarizer
from misura.ai.llm_scenario_details import LlmScenarioDetailsExtractor
from misura.ai.provider_embedder import ProviderTextEmbedder


def test_build_capture_classifier_uses_fake_without_api_key(monkeypatch) -> None:
    monkeypatch.setattr(
        factory,
        "get_settings",
        lambda: SimpleNamespace(jev_api_key=SecretStr("")),
    )

    assert isinstance(build_capture_classifier(), FakeCaptureClassifier)


def test_build_capture_classifier_uses_jev_when_api_key_is_set(monkeypatch) -> None:
    monkeypatch.setattr(
        factory,
        "get_settings",
        lambda: SimpleNamespace(jev_api_key=SecretStr("test-key")),
    )

    assert isinstance(build_capture_classifier(), JevCaptureClassifier)


def test_build_clarification_generator_uses_fake_without_api_key(monkeypatch) -> None:
    monkeypatch.setattr(
        factory,
        "get_settings",
        lambda: SimpleNamespace(open_ai_api_key=SecretStr("")),
    )

    assert isinstance(build_clarification_generator(), FakeClarificationGenerator)


def test_build_clarification_generator_uses_llm_when_api_key_is_set(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        factory,
        "get_settings",
        lambda: SimpleNamespace(open_ai_api_key=SecretStr("test-key")),
    )

    assert isinstance(build_clarification_generator(), LlmClarificationGenerator)


def test_build_text_embedder_uses_fake_without_api_key(monkeypatch) -> None:
    monkeypatch.setattr(
        factory,
        "get_settings",
        lambda: SimpleNamespace(open_ai_embedding_api_key=SecretStr("")),
    )

    assert isinstance(build_text_embedder(), FakeTextEmbedder)


def test_build_text_embedder_uses_fake_for_a_blank_api_key(monkeypatch) -> None:
    monkeypatch.setattr(
        factory,
        "get_settings",
        lambda: SimpleNamespace(open_ai_embedding_api_key=SecretStr("   ")),
    )

    assert isinstance(build_text_embedder(), FakeTextEmbedder)


def test_build_text_embedder_uses_provider_when_api_key_is_set(monkeypatch) -> None:
    monkeypatch.setattr(
        factory,
        "get_settings",
        lambda: SimpleNamespace(open_ai_embedding_api_key=SecretStr("test-key")),
    )

    assert isinstance(build_text_embedder(), ProviderTextEmbedder)


def test_review_summarizer_falls_back_to_the_fake_without_an_api_key(monkeypatch) -> None:
    monkeypatch.setattr(
        factory,
        "get_settings",
        lambda: SimpleNamespace(open_ai_api_key=SecretStr("")),
    )

    assert isinstance(build_review_summarizer(), FakeReviewSummarizer)


def test_review_summarizer_falls_back_to_the_fake_for_a_blank_api_key(monkeypatch) -> None:
    monkeypatch.setattr(
        factory,
        "get_settings",
        lambda: SimpleNamespace(open_ai_api_key=SecretStr("   ")),
    )

    assert isinstance(build_review_summarizer(), FakeReviewSummarizer)


def test_review_summarizer_uses_the_llm_when_the_api_key_is_set(monkeypatch) -> None:
    monkeypatch.setattr(
        factory,
        "get_settings",
        lambda: SimpleNamespace(open_ai_api_key=SecretStr("test-key")),
    )

    assert isinstance(build_review_summarizer(), LlmReviewSummarizer)


def test_scenario_details_extractor_uses_the_llm_only_when_the_api_key_is_set(monkeypatch) -> None:
    for key, expected in (
        ("   ", FakeScenarioDetailsExtractor),
        ("test-key", LlmScenarioDetailsExtractor),
    ):
        settings = SimpleNamespace(open_ai_api_key=SecretStr(key))
        monkeypatch.setattr(factory, "get_settings", lambda settings=settings: settings)

        assert isinstance(build_scenario_details_extractor(), expected)
