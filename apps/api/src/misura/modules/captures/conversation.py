from collections.abc import Sequence
from dataclasses import dataclass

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


@dataclass(frozen=True, slots=True)
class ConversationTurn:
    """会話の 1 回分。聞き返しか、返信のどちらか。

    Attributes:
        role: 話し手。`CAPTURE_MESSAGE_ROLE_ASSISTANT` か `CAPTURE_MESSAGE_ROLE_USER`。
        body: 本文。
    """

    role: str
    body: str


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
