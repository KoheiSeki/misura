from datetime import UTC, date, datetime, time

import pytest

from misura.ai.scenario_details import ScenarioDetails
from misura.modules.captures.constants import CAPTURE_SCENARIO_STATUS_PROPOSED
from misura.modules.captures.policies import (
    CAPTURE_SCENARIO_POLICY_VERSION,
    ScenarioProposal,
    propose_capture_scenario,
)

# 2026-11-10 15:00 JST
WRITTEN_AT = datetime(2026, 11, 10, 6, 0, tzinfo=UTC)
FULL = ScenarioDetails(due_date=date(2026, 11, 13), due_time=time(10, 0), amount=1800)


def _propose(
    route: str, raw_text: str = "卵を買う", details: ScenarioDetails | None = None
) -> ScenarioProposal | None:
    return propose_capture_scenario(
        route=route,
        raw_text=raw_text,
        details=details or ScenarioDetails(),
        written_at=WRITTEN_AT,
        timezone="Asia/Tokyo",
    )


@pytest.mark.parametrize("route", ["shopping", "reminder", "expense"])
def test_executable_routes_get_a_proposal(route: str) -> None:
    proposal = _propose(route)

    assert proposal is not None
    assert proposal.route == route
    assert proposal.status == CAPTURE_SCENARIO_STATUS_PROPOSED
    assert proposal.policy_version == CAPTURE_SCENARIO_POLICY_VERSION
    assert proposal.due_at is None
    assert proposal.amount is None


@pytest.mark.parametrize("route", ["clarify", "note", "chat"])
def test_other_routes_get_no_proposal(route: str) -> None:
    assert _propose(route) is None


@pytest.mark.parametrize("raw_text", ["牛乳を買う", " 牛乳を買う "])
def test_the_title_is_the_trimmed_text(raw_text: str) -> None:
    proposal = _propose("shopping", raw_text)

    assert proposal is not None
    assert proposal.title == "牛乳を買う"


@pytest.mark.parametrize(
    ("raw_text", "expected"),
    [
        ("あ" * 200, "あ" * 200),
        ("  " + "あ" * 200 + "  ", "あ" * 200),
        ("あ" * 201, "あ" * 199 + "…"),
        ("あ" * 2000, "あ" * 199 + "…"),
    ],
    ids=["200", "200 with spaces", "201", "2000"],
)
def test_a_long_title_is_cut_to_200_characters(raw_text: str, expected: str) -> None:
    proposal = _propose("shopping", raw_text)

    assert proposal is not None
    assert proposal.title == expected


def test_a_reminder_takes_the_due_only() -> None:
    proposal = _propose("reminder", details=FULL)

    assert proposal is not None
    assert proposal.due_at == datetime(2026, 11, 13, 1, 0, tzinfo=UTC)
    assert proposal.amount is None


def test_an_expense_takes_the_amount_only() -> None:
    proposal = _propose("expense", details=FULL)

    assert proposal is not None
    assert proposal.amount == 1800
    assert proposal.due_at is None


def test_shopping_takes_neither() -> None:
    proposal = _propose("shopping", details=FULL)

    assert proposal is not None
    assert proposal.due_at is None
    assert proposal.amount is None
