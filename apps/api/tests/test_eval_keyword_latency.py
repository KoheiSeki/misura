from uuid import UUID

import pytest

from misura.evals.keyword_latency import (
    P95_LIMIT_MS,
    find_ranking_mismatches,
    is_within_p95_limit,
)

_A = UUID("00000000-0000-4000-8000-00000000000a")
_B = UUID("00000000-0000-4000-8000-00000000000b")
_C = UUID("00000000-0000-4000-8000-00000000000c")


def test_the_p95_limits_are_the_ones_in_the_criteria() -> None:
    assert P95_LIMIT_MS == {5_000: 100.0, 20_000: 500.0}


@pytest.mark.parametrize(
    ("document_count", "p95_ms", "within_limit"),
    [
        (5_000, 99.9, True),
        (5_000, 100.0, True),
        (5_000, 100.1, False),
        (20_000, 500.0, True),
        (20_000, 500.1, False),
    ],
)
def test_the_p95_passes_up_to_and_including_the_limit(
    document_count: int, p95_ms: float, within_limit: bool
) -> None:
    assert is_within_p95_limit(document_count, p95_ms) is within_limit


def test_a_count_without_a_limit_is_an_error() -> None:
    with pytest.raises(ValueError, match="1000"):
        is_within_p95_limit(1_000, 10.0)


@pytest.mark.asyncio
async def test_no_mismatch_when_both_rankings_agree_for_every_query() -> None:
    rankings = {"牛乳": [_A, _B], "記事": [_C], "なし": []}

    async def reference(query: str) -> list[UUID]:
        return rankings[query]

    async def candidate(query: str) -> list[UUID]:
        return list(rankings[query])

    assert (
        await find_ranking_mismatches(list(rankings), reference=reference, candidate=candidate)
        == []
    )


@pytest.mark.asyncio
async def test_the_mismatched_queries_are_returned_in_the_given_order() -> None:
    reference_rankings = {"牛乳": [_A, _B], "記事": [_C], "歯医者": [_A, _B]}
    candidate_rankings = {"牛乳": [_A, _B], "記事": [], "歯医者": [_B, _A]}

    async def reference(query: str) -> list[UUID]:
        return reference_rankings[query]

    async def candidate(query: str) -> list[UUID]:
        return candidate_rankings[query]

    mismatches = await find_ranking_mismatches(
        ["歯医者", "牛乳", "記事"], reference=reference, candidate=candidate
    )

    # 順位の入れ替わりも、件数の違いも、食い違いにする。返す順は、質問を渡した順
    assert mismatches == ["歯医者", "記事"]
