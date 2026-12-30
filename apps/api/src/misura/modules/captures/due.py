from datetime import UTC, date, datetime, time

from misura.core.timezone import zone_for


def resolve_due_at(
    due_date: date | None, due_time: time | None, *, written_at: datetime, timezone: str
) -> datetime | None:
    """読み取った日と時刻を、期限(UTC)に直す。

    時刻が無ければ、その日の 23 時 59 分にする。その日のうちは、期限切れにしないため。
    日が無ければ、時刻だけがあっても、期限を作らない。どの日か分からないまま今日とみなすと、
    間違った期限になるため。

    記録した日より前の日付は、AI の読み違いとみなして捨てる。間違った期限を出すより、
    空のほうが安全なため。同じ日の、過ぎた時刻は残す。「10時に電話」を、その日の午後に
    記録することがあるため。

    Args:
        due_date: 予定の日。ユーザーの timezone での暦日。
        due_time: 予定の時刻。日だけが書かれていたときは None。
        written_at: 本文を記録した日時。aware な datetime。返信した日時ではない。
        timezone: ユーザーの IANA 名。不正な名前は UTC として扱う。

    Returns:
        期限。UTC の aware な datetime。日が無い、または記録した日より前なら None。
    """

    if due_date is None:
        return None
    zone = zone_for(timezone)
    if due_date < written_at.astimezone(zone).date():
        return None
    if due_time is None:
        due_time = time(23, 59)
    return datetime.combine(due_date, due_time, zone).astimezone(UTC)
