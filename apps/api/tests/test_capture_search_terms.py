from collections.abc import Mapping
from importlib.metadata import version
from uuid import UUID

import pytest

from misura.ai.tokens import tokenize_text
from misura.evals.constants import EVAL_USER_ID
from misura.modules.captures.constants import (
    CAPTURE_STATUS_COMPLETED,
    CAPTURE_TERMS_TOKENIZER_VERSION,
)
from misura.modules.captures.search import SearchDocument, rank_capture_by_keyword
from misura.modules.captures.search_terms import count_terms, rank_by_stored_terms


def _document(number: int, text: str) -> SearchDocument:
    return SearchDocument(
        capture_id=UUID(int=number),
        user_id=EVAL_USER_ID,
        status=CAPTURE_STATUS_COMPLETED,
        text=text,
        embedding=None,
    )


_TEXTS = {
    1: "歯医者の予約 歯医者",
    2: "医者に相談",
    3: "牛乳を買う",
    4: "東京都の手続き",
    5: "京都の宿を予約する",
    6: "!!! ???",  # 語が 1 つも無い(それでも、corpus の件数には入る)
    7: "牛乳を買う 牛乳",
}


def _postings(texts: Mapping[int, str]) -> dict[str, dict[UUID, int]]:
    """保存する語の表を、そのまま転置索引の形にする(DB の `capture_terms` の読み出しと同じ形)。"""

    postings: dict[str, dict[UUID, int]] = {}
    for number, text in texts.items():
        for term, count in count_terms(text, tokenize_text).items():
            postings.setdefault(term, {})[UUID(int=number)] = count
    return postings


def test_count_terms_counts_how_many_times_each_term_appears() -> None:
    assert count_terms("牛乳を買う 牛乳", tokenize_text) == {"牛乳": 2, "を": 1, "買": 1, "う": 1}
    assert count_terms("!!! ???", tokenize_text) == {}
    assert count_terms("", tokenize_text) == {}


def test_count_terms_uses_the_given_tokenizer() -> None:
    assert count_terms("a b a", str.split) == {"a": 2, "b": 1}


@pytest.mark.parametrize(
    "query",
    [
        "医者",
        "歯医者の予約",
        "牛乳を",
        "京都",
        "見つからない語",
        "牛乳 牛乳",
        "予約 予約 医者",
        "!!!",
        "",
    ],
)
def test_stored_terms_rank_the_same_as_the_current_keyword_search(query: str) -> None:
    # 保存した語で点を付けても、今の `rank_capture_by_keyword`(語を、そのつど求める)と、
    # 同じ順位になる。点の式(tf x idf、idf は log((1 + N) / (1 + df)) + 1)、同点の
    # capture_id の昇順、点が 0 の行を返さないこと、質問の同じ語が重なるときの数え方が、同じ
    documents = [_document(number, text) for number, text in _TEXTS.items()]

    expected = rank_capture_by_keyword(documents, user_id=EVAL_USER_ID, query=query)
    actual = rank_by_stored_terms(
        tokenize_text(query), postings=_postings(_TEXTS), corpus_size=len(_TEXTS)
    )

    assert actual == expected


def test_a_document_without_terms_still_counts_in_the_corpus_size() -> None:
    # idf の分母は、完了した行の数。語が無い行(記号だけの記録)も数える。数えないと、
    # 今の検索と、idf が変わって、順位が変わりうる
    texts = {1: "医者", 2: "医者に相談", 3: "!!!"}
    documents = [_document(number, text) for number, text in texts.items()]

    expected = rank_capture_by_keyword(documents, user_id=EVAL_USER_ID, query="医者")
    actual = rank_by_stored_terms(
        tokenize_text("医者"), postings=_postings(texts), corpus_size=len(texts)
    )

    assert actual == expected == [UUID(int=1), UUID(int=2)]


def test_no_query_terms_or_an_empty_corpus_return_nothing() -> None:
    assert rank_by_stored_terms([], postings=_postings(_TEXTS), corpus_size=len(_TEXTS)) == []
    assert rank_by_stored_terms(["医者"], postings={}, corpus_size=0) == []


def test_the_tokenizer_version_follows_the_installed_dictionary() -> None:
    # 辞書を上げると、分け方が変わりうる。版に辞書の版を含めておけば、上げたときに、定数を
    # 直さない限り、このテストが落ちる。直さずに上げると、古い語が「最新」に見えてしまう
    assert version("sudachidict-core") in CAPTURE_TERMS_TOKENIZER_VERSION
