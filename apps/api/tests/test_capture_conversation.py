from datetime import UTC, datetime

import pytest

from misura.modules.captures.constants import (
    CAPTURE_MESSAGE_ROLE_ASSISTANT,
    CAPTURE_MESSAGE_ROLE_USER,
)
from misura.modules.captures.conversation import (
    MAX_CLARIFICATION_QUESTIONS,
    MAX_REPLY_LENGTH,
    ConversationTurn,
    build_conversation_text,
    build_scenario_details_text,
    can_ask_again,
)

# 2026-11-10(火)15:00 JST
_AT = datetime(2026, 11, 10, 6, 0, tzinfo=UTC)


def _question(body: str = "いつ買いますか") -> ConversationTurn:
    return ConversationTurn(role=CAPTURE_MESSAGE_ROLE_ASSISTANT, body=body, created_at=_AT)


def _reply(body: str = "明日", *, at: datetime = _AT) -> ConversationTurn:
    return ConversationTurn(role=CAPTURE_MESSAGE_ROLE_USER, body=body, created_at=at)


def test_roles_are_assistant_and_user() -> None:
    assert CAPTURE_MESSAGE_ROLE_ASSISTANT == "assistant"
    assert CAPTURE_MESSAGE_ROLE_USER == "user"


def test_limits_are_three_questions_and_five_hundred_characters() -> None:
    assert MAX_CLARIFICATION_QUESTIONS == 3
    assert MAX_REPLY_LENGTH == 500


def test_text_without_turns_is_the_raw_text_itself() -> None:
    assert build_conversation_text("牛乳を買う", ()) == "牛乳を買う"


def test_text_with_one_exchange_labels_each_line() -> None:
    text = build_conversation_text("牛乳", (_question("買いますか"), _reply("買う")))

    assert text == "本文: 牛乳\n聞き返し: 買いますか\n返信: 買う"


def test_text_keeps_the_order_of_the_turns() -> None:
    turns = (_question("1つ目"), _reply("答え1"), _question("2つ目"), _reply("答え2"))

    text = build_conversation_text("牛乳", turns)

    assert text.splitlines() == [
        "本文: 牛乳",
        "聞き返し: 1つ目",
        "返信: 答え1",
        "聞き返し: 2つ目",
        "返信: 答え2",
    ]


def test_text_ends_with_the_question_when_no_reply_followed() -> None:
    text = build_conversation_text("牛乳", (_question("買いますか"),))

    assert text == "本文: 牛乳\n聞き返し: 買いますか"


@pytest.mark.parametrize(
    ("turns", "expected"),
    [
        ((), True),
        ((_question(),), True),
        ((_question(), _reply(), _question(), _reply()), True),
        ((_question(), _reply(), _question(), _reply(), _question()), False),
        ((_question(), _reply(), _question(), _reply(), _question(), _reply()), False),
    ],
    ids=["no turn", "one question", "two questions", "three questions", "three answered"],
)
def test_can_ask_again_counts_only_the_questions(
    turns: tuple[ConversationTurn, ...], expected: bool
) -> None:
    assert can_ask_again(turns) is expected


def test_the_details_text_has_the_written_time_and_a_calendar() -> None:
    text = build_scenario_details_text("歯医者", (), created_at=_AT, timezone="Asia/Tokyo")

    lines = text.splitlines()
    assert lines[:2] == ["日付の一覧:", "2026-11-10 火"]
    assert lines[-2:] == ["2026-11-30 月", "本文(2026-11-10 火 15:00): 歯医者"]
    assert len(lines) == 23


def test_the_details_text_dates_each_reply_in_the_user_timezone() -> None:
    # UTC では 11/11 20:00 だが、JST では 11/12 05:00
    replied_at = datetime(2026, 11, 11, 20, 0, tzinfo=UTC)
    turns = (_question("いつですか"), _reply("明日の10時", at=replied_at))

    lines = build_scenario_details_text(
        "歯医者", turns, created_at=_AT, timezone="Asia/Tokyo"
    ).splitlines()

    assert lines[-3:] == [
        "本文(2026-11-10 火 15:00): 歯医者",
        "聞き返し: いつですか",
        "返信(2026-11-12 木 05:00): 明日の10時",
    ]
    # 本文を書いた日からの分も、残っている
    assert lines[1] == "2026-11-10 火"
    assert lines[-4] == "2026-12-02 水"
    assert len(lines) == len(set(lines))
