import random
import time
from math import log
from uuid import UUID

from misura.ai.tokens import tokenize_text
from misura.modules.captures.constants import CAPTURE_STATUS_COMPLETED, CAPTURE_STATUS_PENDING
from misura.modules.captures.search import SearchDocument, rank_capture_by_keyword

_OWNER_ID = UUID(int=1)
_OTHER_USER_ID = UUID(int=2)

_VOCABULARY = [
    "牛乳",
    "卵",
    "パン",
    "歯医者",
    "電気代",
    "家賃",
    "ランチ",
    "コーヒー",
    "田中さん",
    "打ち合わせ",
    "資料",
    "送る",
    "買う",
    "予約",
    "京都",
    "出張",
    "新幹線",
    "本",
    "返す",
    "病院",
]


def _document(
    capture_id: int,
    text: str,
    *,
    user_id: UUID = _OWNER_ID,
    status: str = CAPTURE_STATUS_COMPLETED,
) -> SearchDocument:
    return SearchDocument(
        capture_id=UUID(int=capture_id),
        user_id=user_id,
        status=status,
        text=text,
        embedding=None,
    )


def _random_text(rng: random.Random) -> str:
    return " ".join(rng.choices(_VOCABULARY, k=rng.randint(1, 8)))


def _reference_rank(documents: list[SearchDocument], *, user_id: UUID, query: str) -> list[UUID]:
    """順位の決め方を、そのまま書いた、遅くても分かりやすい手本。速くした実装と比べるために置く。"""

    query_terms = tokenize_text(query)
    if not query_terms:
        return []
    candidates = [
        (document.capture_id, tokenize_text(document.text))
        for document in documents
        if document.user_id == user_id and document.status == CAPTURE_STATUS_COMPLETED
    ]
    corpus = [terms for _, terms in candidates]
    scored: list[tuple[UUID, float]] = []
    for capture_id, terms in candidates:
        score = 0.0
        if terms:
            for term in query_terms:
                df = sum(term in other for other in corpus)
                idf = log((1 + len(corpus)) / (1 + df)) + 1
                score += terms.count(term) * idf
        scored.append((capture_id, score))
    scored.sort(key=lambda item: (-item[1], item[0]))
    return [capture_id for capture_id, score in scored if score > 0]


def test_the_ranking_matches_the_plain_reference_on_random_corpora() -> None:
    # 速くしても、順位は変わらない。他人の行と、完了していない行が混ざり、同じ語を 2 回書いた
    # 質問(その語の点が 2 回足される)も含める
    rng = random.Random(20261213)
    documents = [_document(i + 10, _random_text(rng)) for i in range(60)]
    documents += [_document(200 + i, _random_text(rng), user_id=_OTHER_USER_ID) for i in range(20)]
    documents += [
        _document(300 + i, _random_text(rng), status=CAPTURE_STATUS_PENDING) for i in range(20)
    ]
    queries = [
        "牛乳",
        "牛乳 牛乳",
        "歯医者 予約",
        "京都 出張 新幹線",
        "存在しない語",
        "!!!",
        "本 返す 本",
    ]

    for query in queries:
        assert rank_capture_by_keyword(documents, user_id=_OWNER_ID, query=query) == (
            _reference_rank(documents, user_id=_OWNER_ID, query=query)
        ), query


def test_keyword_search_stays_fast_for_thousands_of_captures() -> None:
    # 語を含む本文の数は、質問の語ごとに 1 回数えれば足りる。本文ごとに全件を数え直すと、
    # 件数の 2 乗の時間がかかる(5,000 件で 6 秒を超えた)。余裕を見て、1.5 秒を上限にする
    rng = random.Random(7)
    documents = [_document(i + 10, _random_text(rng)) for i in range(5000)]

    started = time.perf_counter()
    ranked = rank_capture_by_keyword(documents, user_id=_OWNER_ID, query="牛乳 歯医者")
    elapsed = time.perf_counter() - started

    assert ranked  # 何も見つからない検索では、遅さを測れない
    assert elapsed < 1.5, f"keyword search took {elapsed:.2f}s for 5,000 captures"
