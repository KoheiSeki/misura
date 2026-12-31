import pytest

from misura.ai.fake_clarification import FakeClarificationGenerator


@pytest.mark.asyncio
async def test_fake_clarification_returns_category_question() -> None:
    question = await FakeClarificationGenerator().generate_clarification(
        "牛乳を買う",
        category="shopping",
    )

    assert question == "それはいつ買いますか？"  # noqa: RUF001


@pytest.mark.asyncio
async def test_fake_clarification_uses_template_for_unknown_category() -> None:
    question = await FakeClarificationGenerator().generate_clarification(
        "牛乳を買う",
        category="unknown",
    )

    assert question == "もう少し具体的に教えてください。"
