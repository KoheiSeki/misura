from datetime import UTC, date, datetime, time

import pytest

from misura.modules.captures.due import resolve_due_at

# 2026-11-10 15:00 JST
WRITTEN_AT = datetime(2026, 11, 10, 6, 0, tzinfo=UTC)
JST = "Asia/Tokyo"


@pytest.mark.parametrize(
    ("due_date", "due_time", "expected"),
    [
        (date(2026, 11, 13), time(10, 0), datetime(2026, 11, 13, 1, 0, tzinfo=UTC)),
        (date(2026, 11, 13), None, datetime(2026, 11, 13, 14, 59, tzinfo=UTC)),
        (date(2026, 11, 13), time(0, 0), datetime(2026, 11, 12, 15, 0, tzinfo=UTC)),
        (date(2026, 11, 10), time(10, 0), datetime(2026, 11, 10, 1, 0, tzinfo=UTC)),
    ],
    ids=["day and time", "day only", "midnight", "a past time of the same day"],
)
def test_due_is_the_user_local_time_in_utc(
    due_date: date, due_time: time | None, expected: datetime
) -> None:
    due_at = resolve_due_at(due_date, due_time, written_at=WRITTEN_AT, timezone=JST)

    assert due_at == expected
    assert due_at.tzinfo is UTC


def test_there_is_no_due_without_a_day() -> None:
    assert resolve_due_at(None, time(10, 0), written_at=WRITTEN_AT, timezone=JST) is None


def test_a_day_before_the_capture_was_written_is_dropped() -> None:
    # UTC では 11/10 20:00 だが、JST では 11/11 05:00
    written_at = datetime(2026, 11, 10, 20, 0, tzinfo=UTC)

    assert resolve_due_at(date(2026, 11, 10), None, written_at=written_at, timezone=JST) is None
    assert resolve_due_at(date(2026, 11, 11), None, written_at=written_at, timezone=JST)


def test_an_unknown_timezone_is_treated_as_utc() -> None:
    assert resolve_due_at(
        date(2026, 11, 11), time(9, 0), written_at=WRITTEN_AT, timezone="Not/AZone"
    ) == datetime(2026, 11, 11, 9, 0, tzinfo=UTC)
