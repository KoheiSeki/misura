from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID

import pytest
from profile_helpers import FakeProfileRepository, as_profile_repository
from sqlalchemy.ext.asyncio import AsyncSession

from misura.ai.fake_embedder import FakeTextEmbedder
from misura.ai.tokens import tokenize_text
from misura.modules.captures import service as service_module
from misura.modules.captures.constants import (
    CAPTURE_KEYWORD_BACKEND_STORED_TERMS,
    CAPTURE_SEARCH_MODE_DEFAULT,
    CAPTURE_SEARCH_MODE_HYBRID,
    CAPTURE_SEARCH_MODE_KEYWORD,
    CAPTURE_SEARCH_MODE_SEMANTIC,
    CAPTURE_STATUS_COMPLETED,
    CAPTURE_STATUS_PENDING,
    HYBRID_KEYWORD_WEIGHT,
    HYBRID_KEYWORD_WEIGHT_STORED_TERMS,
    HYBRID_RRF_K,
)
from misura.modules.captures.repository import CaptureRepository
from misura.modules.captures.search import SearchDocument
from misura.modules.captures.search_readiness import StoredTermsReadiness
from misura.modules.captures.search_terms import count_terms
from misura.modules.captures.service import CaptureService
from misura.modules.captures.types import (
    Capture,
    SearchCapturesQuery,
)

_OWNER_ID = UUID("11111111-1111-4111-8111-111111111111")
_OTHER_ID = UUID("22222222-2222-4222-8222-222222222222")
_NOW = datetime(2026, 10, 18, 14, 2, tzinfo=UTC)


def _capture(capture_id: UUID, raw_text: str, *, user_id: UUID = _OWNER_ID) -> Capture:
    return Capture(
        id=capture_id,
        user_id=user_id,
        raw_text=raw_text,
        status=CAPTURE_STATUS_COMPLETED,
        idempotency_key=str(capture_id),
        request_hash="a" * 64,
        processing_generation=1,
        category="shopping",
        route="shopping",
        urgency="normal",
        confidence=None,
        policy_version=None,
        question_version=None,
        processed_at=_NOW,
        clarification_text=None,
        created_at=_NOW,
        updated_at=_NOW,
    )


class FakeSearchRepository:
    def __init__(self, captures: list[Capture], *, statuses: dict[UUID, str] | None = None) -> None:
        self.captures = captures
        self.statuses = statuses or {}
        self.document_calls = 0

    async def list_search_documents(self, user_id: UUID) -> list[SearchDocument]:
        self.document_calls += 1
        documents: list[SearchDocument] = []
        for capture in self.captures:
            status = self.statuses.get(capture.id, capture.status)
            if capture.user_id != user_id or status != CAPTURE_STATUS_COMPLETED:
                continue
            documents.append(
                SearchDocument(
                    capture_id=capture.id,
                    user_id=capture.user_id,
                    status=status,
                    text=capture.raw_text,
                    embedding=await FakeTextEmbedder().embed_text(capture.raw_text),
                )
            )
        return documents

    async def list_captures_by_ids(
        self, user_id: UUID, *, capture_ids: Sequence[UUID]
    ) -> list[Capture]:
        wanted = set(capture_ids)
        return [
            capture
            for capture in self.captures
            if capture.id in wanted and capture.user_id == user_id
        ]


def _service(repository: FakeSearchRepository) -> CaptureService:
    return CaptureService(
        cast(AsyncSession, None),
        cast(CaptureRepository, repository),
        as_profile_repository(FakeProfileRepository()),
    )


async def _search(
    service: CaptureService, q: str, *, mode: str = CAPTURE_SEARCH_MODE_KEYWORD
) -> list[Capture]:
    embedding = None
    if mode != CAPTURE_SEARCH_MODE_KEYWORD:
        embedding = await FakeTextEmbedder().embed_text(q)
    return await service.search_captures(
        SearchCapturesQuery(user_id=_OWNER_ID, q=q, mode=mode), embedding
    )


_MILK_ID = UUID(int=1)
_ARTICLE_ID = UUID(int=2)
_LUNCH_ID = UUID(int=3)


def _default_captures() -> list[Capture]:
    return [
        _capture(_MILK_ID, "牛乳を買う"),
        _capture(_ARTICLE_ID, "あとで読む記事"),
        _capture(_LUNCH_ID, "ランチ 1200 円"),
    ]


@pytest.mark.asyncio
async def test_keyword_search_finds_the_matching_capture() -> None:
    repository = FakeSearchRepository(_default_captures())

    found = await _search(_service(repository), "牛乳")

    assert [capture.id for capture in found] == [_MILK_ID]


@pytest.mark.asyncio
async def test_keyword_search_does_not_match_a_synonym() -> None:
    repository = FakeSearchRepository(_default_captures())

    found = await _search(_service(repository), "ミルク")

    assert found == []


@pytest.mark.asyncio
async def test_keyword_search_finds_the_note() -> None:
    repository = FakeSearchRepository(_default_captures())

    found = await _search(_service(repository), "記事")

    assert [capture.id for capture in found] == [_ARTICLE_ID]


@pytest.mark.asyncio
async def test_semantic_search_finds_the_synonym() -> None:
    repository = FakeSearchRepository(_default_captures())

    found = await _search(_service(repository), "ミルク", mode=CAPTURE_SEARCH_MODE_SEMANTIC)

    assert [capture.id for capture in found] == [_MILK_ID]


@pytest.mark.asyncio
async def test_semantic_search_does_not_return_milk_for_a_lunch_query() -> None:
    repository = FakeSearchRepository(_default_captures())

    # 固定ベクトルの本文で引く。単独の「ランチ」はhashで牛乳と同じ次元に落ちる
    found = await _search(_service(repository), "ランチ 1200 円", mode=CAPTURE_SEARCH_MODE_SEMANTIC)

    assert [capture.id for capture in found] == [_LUNCH_ID]


_MILK_WORD_ID = UUID(int=4)


@pytest.mark.asyncio
async def test_hybrid_search_returns_the_captures_found_by_either_method() -> None:
    # 質問「ミルク」: 「牛乳を買う」は意味だけで見つかり、「ミルクを買う」は語だけで見つかる。
    # keyword だけなら後者、semantic だけなら前者だけが返る。keyword の重みが 1 より小さいので、
    # 意味だけで見つかった前者が上に来る
    repository = FakeSearchRepository(
        [*_default_captures(), _capture(_MILK_WORD_ID, "ミルクを買う")]
    )

    found = await _search(_service(repository), "ミルク", mode=CAPTURE_SEARCH_MODE_HYBRID)

    assert [capture.id for capture in found] == [_MILK_ID, _MILK_WORD_ID]


def test_the_default_search_mode_is_hybrid_with_the_chosen_weights() -> None:
    # 値は、v2 の評価で選んだ設定(docs/architecture/30-week10-5-evaluation-and-hybrid-search.md)
    assert CAPTURE_SEARCH_MODE_DEFAULT == CAPTURE_SEARCH_MODE_HYBRID
    assert HYBRID_RRF_K == 10
    assert HYBRID_KEYWORD_WEIGHT == 0.25


@pytest.mark.asyncio
async def test_hybrid_search_passes_the_chosen_weights(monkeypatch: pytest.MonkeyPatch) -> None:
    received: dict[str, object] = {}

    def fake_rank(*_: object, **kwargs: object) -> list[UUID]:
        received.update(kwargs)
        return []

    monkeypatch.setattr(service_module, "rank_captures_by_hybrid", fake_rank)

    await _search(
        _service(FakeSearchRepository(_default_captures())), "牛乳", mode=CAPTURE_SEARCH_MODE_HYBRID
    )

    assert received["rrf_k"] == HYBRID_RRF_K
    assert received["keyword_weight"] == HYBRID_KEYWORD_WEIGHT


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [CAPTURE_SEARCH_MODE_KEYWORD, CAPTURE_SEARCH_MODE_SEMANTIC, CAPTURE_SEARCH_MODE_HYBRID],
)
async def test_search_skips_unfinished_captures(mode: str) -> None:
    repository = FakeSearchRepository(
        _default_captures(), statuses={_MILK_ID: CAPTURE_STATUS_PENDING}
    )

    found = await _search(
        _service(repository), "牛乳" if mode == CAPTURE_SEARCH_MODE_KEYWORD else "ミルク", mode=mode
    )

    assert found == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [CAPTURE_SEARCH_MODE_KEYWORD, CAPTURE_SEARCH_MODE_SEMANTIC, CAPTURE_SEARCH_MODE_HYBRID],
)
async def test_search_skips_other_owners(mode: str) -> None:
    repository = FakeSearchRepository([_capture(_MILK_ID, "牛乳を買う", user_id=_OTHER_ID)])

    found = await _search(
        _service(repository), "牛乳" if mode == CAPTURE_SEARCH_MODE_KEYWORD else "ミルク", mode=mode
    )

    assert found == []


@pytest.mark.asyncio
async def test_search_returns_at_most_twenty_captures() -> None:
    captures = [_capture(UUID(int=index + 10), "牛乳を買う") for index in range(25)]
    repository = FakeSearchRepository(captures)

    found = await _search(_service(repository), "牛乳")

    assert len(found) == 20


@pytest.mark.asyncio
async def test_search_returns_an_empty_list_without_candidates() -> None:
    repository = FakeSearchRepository([])

    found = await _search(_service(repository), "牛乳")

    assert found == []
    assert repository.document_calls == 1


class FakeStoredTermsRepository(FakeSearchRepository):
    """保存した語の表を持つ repository。語は、本文から `tokenize_text` で求める。"""

    def __init__(self, captures: list[Capture], *, stale: int = 0) -> None:
        super().__init__(captures)
        self.stale = stale
        self.stale_checks = 0
        self.posting_calls = 0

    async def count_captures_without_current_terms(self, *, tokenizer_version: str) -> int:
        del tokenizer_version
        self.stale_checks += 1
        return self.stale

    async def count_term_documents(self, user_id: UUID) -> int:
        return len([c for c in self.captures if c.user_id == user_id])

    async def find_term_postings(
        self, user_id: UUID, *, terms: Sequence[str]
    ) -> dict[str, dict[UUID, int]]:
        self.posting_calls += 1
        postings: dict[str, dict[UUID, int]] = {}
        for capture in self.captures:
            if capture.user_id != user_id:
                continue
            for term, count in count_terms(capture.raw_text, tokenize_text).items():
                if term in terms:
                    postings.setdefault(term, {})[capture.id] = count
        return postings


def _stored_terms_service(
    repository: FakeSearchRepository, readiness: StoredTermsReadiness | None = None
) -> CaptureService:
    return CaptureService(
        cast(AsyncSession, None),
        cast(CaptureRepository, repository),
        as_profile_repository(FakeProfileRepository()),
        tokenize=tokenize_text,
        keyword_backend=CAPTURE_KEYWORD_BACKEND_STORED_TERMS,
        terms_readiness=readiness or StoredTermsReadiness(ttl=timedelta(seconds=60)),
    )


def test_the_stored_terms_backend_uses_the_weight_chosen_with_sudachi() -> None:
    # 0.75 は、sudachi の分け方で測って選んだ値(docs/architecture/30 の v4 と v5)。
    # 今の分け方(`tokenize_text`)の 0.25 とは、別の値
    assert HYBRID_KEYWORD_WEIGHT_STORED_TERMS == 0.75
    assert HYBRID_KEYWORD_WEIGHT == 0.25


@pytest.mark.asyncio
@pytest.mark.parametrize("q", ["牛乳", "記事", "ランチ 円", "牛乳 牛乳", "見つからない"])
async def test_stored_terms_keyword_search_gives_the_same_order_as_the_scan(q: str) -> None:
    captures = [*_default_captures(), _capture(_MILK_WORD_ID, "ミルクを買う 牛乳 牛乳")]

    expected = await _search(_service(FakeSearchRepository(captures)), q)
    actual = await _search(_stored_terms_service(FakeStoredTermsRepository(captures)), q)

    assert [capture.id for capture in actual] == [capture.id for capture in expected]


@pytest.mark.asyncio
async def test_stored_terms_keyword_search_does_not_read_the_bodies() -> None:
    # 本文と embedding を全件読まないことが、保存した語で引く目的。keyword だけなら、読まない
    repository = FakeStoredTermsRepository(_default_captures())

    found = await _search(_stored_terms_service(repository), "牛乳")

    assert [capture.id for capture in found] == [_MILK_ID]
    assert repository.document_calls == 0
    assert repository.posting_calls == 1


@pytest.mark.asyncio
async def test_stored_terms_search_falls_back_to_the_scan_while_the_terms_are_stale() -> None:
    # 語の表が最新でない行があると、その記録は、保存した語で引くと見つからない
    repository = FakeStoredTermsRepository(_default_captures(), stale=1)

    found = await _search(_stored_terms_service(repository), "牛乳")

    assert [capture.id for capture in found] == [_MILK_ID]
    assert repository.document_calls == 1
    assert repository.posting_calls == 0


@pytest.mark.asyncio
async def test_the_readiness_is_checked_once_for_searches_that_share_it() -> None:
    repository = FakeStoredTermsRepository(_default_captures())
    readiness = StoredTermsReadiness(ttl=timedelta(seconds=60))

    await _search(_stored_terms_service(repository, readiness), "牛乳")
    await _search(_stored_terms_service(repository, readiness), "記事")

    assert repository.stale_checks == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stale", "weight", "keyword_ranking_is_passed"),
    [(0, HYBRID_KEYWORD_WEIGHT_STORED_TERMS, True), (1, HYBRID_KEYWORD_WEIGHT, False)],
)
async def test_hybrid_search_uses_the_weight_of_the_backend_in_use(
    monkeypatch: pytest.MonkeyPatch, stale: int, weight: float, keyword_ranking_is_passed: bool
) -> None:
    received: dict[str, object] = {}

    def fake_rank(*_: object, **kwargs: object) -> list[UUID]:
        received.update(kwargs)
        return []

    monkeypatch.setattr(service_module, "rank_captures_by_hybrid", fake_rank)

    await _search(
        _stored_terms_service(FakeStoredTermsRepository(_default_captures(), stale=stale)),
        "牛乳",
        mode=CAPTURE_SEARCH_MODE_HYBRID,
    )

    assert received["rrf_k"] == HYBRID_RRF_K
    assert received["keyword_weight"] == weight
    # 保存した語で求めた keyword の順位を、hybrid に渡す。`scan` のときは渡さない(None か
    # 未指定)ので、今のまま hybrid の中で求める
    if keyword_ranking_is_passed:
        assert received["keyword_ranking"] == [_MILK_ID]
    else:
        assert received.get("keyword_ranking") is None


@pytest.mark.asyncio
async def test_semantic_search_ignores_the_stored_terms() -> None:
    repository = FakeStoredTermsRepository(_default_captures())

    await _search(_stored_terms_service(repository), "ミルク", mode=CAPTURE_SEARCH_MODE_SEMANTIC)

    assert repository.stale_checks == 0
    assert repository.posting_calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [CAPTURE_SEARCH_MODE_SEMANTIC, CAPTURE_SEARCH_MODE_HYBRID])
async def test_a_search_by_meaning_requires_the_embedding_of_the_query(mode: str) -> None:
    repository = FakeSearchRepository(_default_captures())

    # 黙ってキーワードだけの結果を返すと、つなぎ間違いに気づけない
    with pytest.raises(ValueError, match="query_embedding"):
        await _service(repository).search_captures(
            SearchCapturesQuery(user_id=_OWNER_ID, q="牛乳", mode=mode), None
        )

    assert repository.document_calls == 0
