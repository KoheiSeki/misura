from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from misura.core.timezone import zone_for
from misura.modules.captures.constants import (
    CAPTURE_MESSAGE_ROLE_ASSISTANT,
    CAPTURE_MESSAGE_ROLE_USER,
)

MAX_CLARIFICATION_QUESTIONS = 3
MAX_REPLY_LENGTH = 500

_ROLE_LABELS = {
    CAPTURE_MESSAGE_ROLE_ASSISTANT: "聞き返し",
    CAPTURE_MESSAGE_ROLE_USER: "返信",
}

# 「再来週の日曜」までを含む日数。月曜に書いたときの、20 日後まで
_CALENDAR_DAYS = 21
_WEEKDAYS = "月火水木金土日"


@dataclass(frozen=True, slots=True)
class ConversationTurn:
    """会話の 1 回分。聞き返しか、返信のどちらか。

    Attributes:
        role: 話し手。`CAPTURE_MESSAGE_ROLE_ASSISTANT` か `CAPTURE_MESSAGE_ROLE_USER`。
        body: 本文。
        created_at: 書いた日時。返信の「明日」を、返信した日から数えるために使う。
    """

    role: str
    body: str
    created_at: datetime


def build_conversation_text(raw_text: str, turns: Sequence[ConversationTurn]) -> str:
    """本文と、聞き返しと返信のやり取りを、分類に渡す 1 つの文字列にする。

    やり取りが無いときは、`raw_text` をそのまま返す。最初の分類は、本文だけを見るため。
    やり取りがあるときは、本文、聞き返し、返信を、`turns` の順に、1 行ずつ並べる。

        本文: 牛乳
        聞き返し: 買いますか
        返信: 買う

    行頭の見出しは、AI が、どれが元の本文で、どれが聞き返しと返信かを、見分けるために付ける。
    本文を、返信で書き換えない。embedding と検索は、元の本文のままにするため。

    Args:
        raw_text: 記録の元の本文。
        turns: これまでのやり取り。古い順。空でもよい。

    Returns:
        分類と聞き返しの AI に渡す文字列。
    """

    if not turns:
        return raw_text
    lines = [f"本文: {raw_text}"]
    lines.extend(f"{_ROLE_LABELS[turn.role]}: {turn.body}" for turn in turns)
    return "\n".join(lines)


def build_scenario_details_text(
    raw_text: str, turns: Sequence[ConversationTurn], *, created_at: datetime, timezone: str
) -> str:
    """日時と金額の読み取りに渡す、書いた日時と、日付の一覧の付いた文字列を作る。

    「明日」は、書いた日によって違う日になる。本文と返信に、それぞれを書いた日時を付けて、
    返信の「明日」を、返信した日から数えられるようにする。聞き返しには付けない。利用者が
    書いたものではなく、日を数える起点にならないため。

    日付の一覧は、本文と返信のそれぞれを書いた日から、`_CALENDAR_DAYS` 日分。曜日の計算は
    AI が間違えることがあるので、一覧から選べるようにする。重なる日は 1 回だけ出す。

        日付の一覧:
        2026-11-10 火
        2026-11-11 水
        ...
        本文(2026-11-10 火 15:00): 歯医者
        聞き返し: いつですか
        返信(2026-11-12 木 05:00): 明日の10時

    `build_conversation_text` と分けるのは、分類と聞き返しには、日付の一覧が要らないため。

    Args:
        raw_text: 記録の元の本文。
        turns: これまでのやり取り。古い順。空でもよい。
        created_at: 本文を書いた日時。aware な datetime。
        timezone: ユーザーの IANA 名。日付と時刻を、この地域のものにする。不正な名前は
            UTC として扱う。

    Returns:
        日時と金額を読み取る AI に渡す文字列。
    """

    zone = zone_for(timezone)
    written = created_at.astimezone(zone)
    days = _following_days(written.date())
    lines = [f"本文({_datetime_label(written)}): {raw_text}"]
    for turn in turns:
        label = _ROLE_LABELS[turn.role]
        if turn.role == CAPTURE_MESSAGE_ROLE_USER:
            replied = turn.created_at.astimezone(zone)
            days.update(_following_days(replied.date()))
            label = f"{label}({_datetime_label(replied)})"
        lines.append(f"{label}: {turn.body}")

    calendar = [_date_label(day) for day in sorted(days)]
    return "\n".join(["日付の一覧:", *calendar, *lines])


def can_ask_again(turns: Sequence[ConversationTurn]) -> bool:
    """これまでのやり取りに、もう 1 つ聞き返しを足せるかを返す。

    聞き返しの数だけを数え、`MAX_CLARIFICATION_QUESTIONS`(3)に達していれば、偽を返す。
    返信の数は数えない。3 つ目の聞き返しに、返信が付いたあとも、付く前も、偽になる。
    際限なく聞き返すと、利用者が記録のたびに質問に付き合うことになり、AI の呼び出しも増えるため。

    偽のとき、解析は、新しい聞き返しを作らない。route は clarify のままで、聞き返しの文を
    持たない記録になる。

    Args:
        turns: これまでのやり取り。最初の聞き返しも含む。空でもよい。

    Returns:
        聞き返しが `MAX_CLARIFICATION_QUESTIONS` 未満なら真。
    """

    if not turns:
        return True
    questions = sum(turn.role == CAPTURE_MESSAGE_ROLE_ASSISTANT for turn in turns)
    return questions < MAX_CLARIFICATION_QUESTIONS


def _following_days(start: date) -> set[date]:
    """start を含む、`_CALENDAR_DAYS` 日分の日付を返す。

    本文と返信の分を合わせたときに、重なる日が 1 つになるように、集合で返す。

    Args:
        start: 最初の日。本文か返信を書いた日。

    Returns:
        日付の集合。順番は無いので、並べるときに整列する。
    """

    return {start + timedelta(days=offset) for offset in range(_CALENDAR_DAYS)}


def _datetime_label(moment: datetime) -> str:
    """日時を、`2026-11-10 火 15:00` の形にする。

    Args:
        moment: ユーザーの timezone に直した日時。この関数は、直さない。

    Returns:
        曜日と、分までの時刻の付いた文字列。
    """

    return f"{_date_label(moment.date())} {moment:%H:%M}"


def _date_label(day: date) -> str:
    """日付を、`2026-11-10 火` の形にする。

    `strftime` の曜日は、動かす環境の言語設定で変わるので、使わない。

    Args:
        day: 暦日。

    Returns:
        曜日の付いた文字列。
    """

    return f"{day.isoformat()} {_WEEKDAYS[day.weekday()]}"
