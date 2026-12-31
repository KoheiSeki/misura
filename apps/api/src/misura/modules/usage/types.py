from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True, slots=True)
class MonthlyUsage:
    """利用者 1 人が、今月 AI を呼んだ回数と、その上限。

    回数は、AI の API を呼んだ 1 回を 1 と数え、失敗した呼び出しも含む。

    Attributes:
        period_start: 数え始めの日。利用者の timezone での、今月の 1 日。
        limit: 1 か月の上限の回数。
        capture_count: 記録の整理(分類、聞き返し、日時と金額の読み取り、embedding)の回数。
        digest_count: 振り返りの要約の回数。
        search_count: 検索語の embedding の回数。
        resets_at: 回数が 0 に戻る時刻。利用者の timezone での、翌月 1 日 0 時に当たる UTC。
    """

    period_start: date
    limit: int
    capture_count: int
    digest_count: int
    search_count: int
    resets_at: datetime

    @property
    def total_count(self) -> int:
        """内訳を足した、今月の合計の回数。上限を超えることもある。"""

        return self.capture_count + self.digest_count + self.search_count

    @property
    def is_limit_reached(self) -> bool:
        """今月の合計が、上限に達したかどうか。上限ちょうどでも True。"""

        return self.total_count >= self.limit
