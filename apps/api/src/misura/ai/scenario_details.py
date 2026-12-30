from dataclasses import dataclass
from datetime import date, time
from typing import Protocol


@dataclass(frozen=True, slots=True)
class ScenarioDetails:
    """記録から AI が読み取った、予定の日時と支出の金額。

    検証済みの値だけを持つ。AI の応答が壊れているときは、すべて既定値の、空の値にする。

    Attributes:
        due_date: 予定の日。ユーザーのタイムゾーンでの暦日。決められないときは None。
        due_time: 予定の時刻。日だけが書かれているときは None。
        amount: 円の整数。書かれていない、または決められないときは None。
        should_ask: 値が要るのに、書かれていない、または 1 つに決められないとき True。
            日が決まっていなくても役に立つ予定(「傘を持っていく」など)と、利用者が「未定」の
            ように答えたあとは False。要らないことや、同じことを、聞かないため。
    """

    due_date: date | None = None
    due_time: time | None = None
    amount: int | None = None
    should_ask: bool = False


@dataclass
class ScenarioDetailsProviderError(Exception):
    """日時と金額の読み取りで、AI の呼び出しが、一時的な理由で失敗したことを表す。

    job が再試行する。応答の形が壊れているときは、これを使わず、空の `ScenarioDetails` にする。
    """


class ScenarioDetailsExtractor(Protocol):
    """記録の文から、予定の日時か、支出の金額を読み取る部品。"""

    async def extract(self, text: str, *, category: str) -> ScenarioDetails:
        """文を読み、category に応じて、日時か金額を返す。

        Args:
            text: 本文と返信に、書いた日時と、日付の一覧を付けた文。
            category: `reminder` なら日時、`expense` なら金額を読む。

        Returns:
            読み取った値。読み取れなかった項目は None。

        Raises:
            ScenarioDetailsProviderError: timeout、接続失敗、429、5xx。
        """

        ...
