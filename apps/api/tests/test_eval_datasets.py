import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from misura.ai.classification import CAPTURE_CATEGORIES
from misura.evals.constants import (
    CLASSIFICATION_DATASET,
    DISPUTED_TAG,
    EVALS_DIR,
    SEARCH_CORPUS,
    SEARCH_QUERIES,
)
from misura.evals.datasets import (
    ClassificationCase,
    DatasetError,
    SearchDocumentCase,
    SearchQueryCase,
    load_classification_cases,
    load_search_dataset,
)


def _classification_row(case_id: str, **overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "caseId": case_id,
        "rawText": "牛乳を買う",
        "expectedCategory": "shopping",
        "shouldClarify": False,
        "tags": ["basic"],
    }
    row.update(overrides)
    return row


def _write_jsonl(path: Path, rows: list[dict[str, Any] | str]) -> Path:
    lines = [row if isinstance(row, str) else json.dumps(row, ensure_ascii=False) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_loads_classification_cases_and_hashes_the_file(tmp_path: Path) -> None:
    path = _write_jsonl(
        tmp_path / "classification.jsonl",
        [
            _classification_row("cls-001"),
            "",
            _classification_row(
                "cls-002",
                rawText="あれやっといて",
                expectedCategory="chat",
                shouldClarify=True,
                tags=["ambiguous", "colloquial"],
            ),
        ],
    )

    dataset = load_classification_cases(path)

    assert dataset.path == path
    assert dataset.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert dataset.cases == (
        ClassificationCase(
            case_id="cls-001",
            raw_text="牛乳を買う",
            expected_category="shopping",
            should_clarify=False,
            tags=("basic",),
        ),
        ClassificationCase(
            case_id="cls-002",
            raw_text="あれやっといて",
            expected_category="chat",
            should_clarify=True,
            tags=("ambiguous", "colloquial"),
        ),
    )


def test_rejects_an_unknown_category_with_the_line_number(tmp_path: Path) -> None:
    path = _write_jsonl(
        tmp_path / "classification.jsonl",
        [
            _classification_row("cls-001"),
            _classification_row("cls-002", expectedCategory="learning"),
        ],
    )

    with pytest.raises(DatasetError) as error:
        load_classification_cases(path)

    assert "classification.jsonl" in str(error.value)
    assert "line 2" in str(error.value)


def test_counts_blank_lines_in_the_line_number(tmp_path: Path) -> None:
    path = _write_jsonl(
        tmp_path / "classification.jsonl",
        [
            _classification_row("cls-001"),
            "",
            _classification_row("cls-002", expectedCategory="learning"),
        ],
    )

    with pytest.raises(DatasetError, match="line 3"):
        load_classification_cases(path)


def test_rejects_a_duplicate_case_id(tmp_path: Path) -> None:
    path = _write_jsonl(
        tmp_path / "classification.jsonl",
        [_classification_row("cls-001"), _classification_row("cls-001")],
    )

    with pytest.raises(DatasetError) as error:
        load_classification_cases(path)

    assert "line 2" in str(error.value)
    assert "cls-001" in str(error.value)


def test_rejects_a_missing_field_and_invalid_json(tmp_path: Path) -> None:
    missing = _classification_row("cls-002")
    del missing["rawText"]
    missing_path = _write_jsonl(
        tmp_path / "missing.jsonl",
        [_classification_row("cls-001"), missing],
    )
    broken_path = _write_jsonl(
        tmp_path / "broken.jsonl",
        [_classification_row("cls-001"), '{"caseId": "cls-002",'],
    )

    with pytest.raises(DatasetError) as missing_error:
        load_classification_cases(missing_path)
    with pytest.raises(DatasetError) as broken_error:
        load_classification_cases(broken_path)

    assert "missing.jsonl line 2" in str(missing_error.value)
    assert "rawText" in str(missing_error.value)
    assert "broken.jsonl line 2" in str(broken_error.value)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("shouldClarify", "yes"),
        ("tags", "basic"),
        ("tags", [1]),
        ("caseId", 1),
    ],
)
def test_rejects_a_field_of_the_wrong_type(tmp_path: Path, field: str, value: object) -> None:
    path = _write_jsonl(
        tmp_path / "classification.jsonl",
        [_classification_row("cls-001", **{field: value})],
    )

    with pytest.raises(DatasetError) as error:
        load_classification_cases(path)

    assert "line 1" in str(error.value)
    assert field in str(error.value)


@pytest.mark.parametrize("raw_text", ["", "   "])
def test_rejects_an_empty_raw_text(tmp_path: Path, raw_text: str) -> None:
    path = _write_jsonl(
        tmp_path / "classification.jsonl",
        [_classification_row("cls-001", rawText=raw_text)],
    )

    with pytest.raises(DatasetError, match="line 1"):
        load_classification_cases(path)


def _write_search_files(tmp_path: Path, queries: list[dict[str, Any] | str]) -> tuple[Path, Path]:
    corpus_path = _write_jsonl(
        tmp_path / "corpus.jsonl",
        [
            {"docId": "doc-001", "text": "牛乳と卵を買う"},
            {"docId": "doc-002", "text": "歯医者の予約を入れる"},
        ],
    )
    queries_path = _write_jsonl(tmp_path / "queries.jsonl", queries)
    return corpus_path, queries_path


def test_loads_the_search_corpus_and_queries(tmp_path: Path) -> None:
    corpus_path, queries_path = _write_search_files(
        tmp_path,
        [
            {
                "queryId": "q-001",
                "query": "買い物",
                "relevantDocIds": ["doc-001"],
                "tags": ["keyword"],
            },
            {
                "queryId": "q-002",
                "query": "予定",
                "relevantDocIds": ["doc-001", "doc-002"],
                "tags": [],
            },
        ],
    )

    corpus, queries = load_search_dataset(corpus_path, queries_path)

    assert corpus.path == corpus_path
    assert corpus.sha256 == hashlib.sha256(corpus_path.read_bytes()).hexdigest()
    assert corpus.cases == (
        SearchDocumentCase(doc_id="doc-001", text="牛乳と卵を買う"),
        SearchDocumentCase(doc_id="doc-002", text="歯医者の予約を入れる"),
    )
    assert queries.sha256 == hashlib.sha256(queries_path.read_bytes()).hexdigest()
    assert queries.cases == (
        SearchQueryCase(
            query_id="q-001",
            query="買い物",
            relevant_doc_ids=frozenset({"doc-001"}),
            tags=("keyword",),
        ),
        SearchQueryCase(
            query_id="q-002",
            query="予定",
            relevant_doc_ids=frozenset({"doc-001", "doc-002"}),
            tags=(),
        ),
    )


def test_rejects_a_query_whose_relevant_doc_is_not_in_the_corpus(tmp_path: Path) -> None:
    corpus_path, queries_path = _write_search_files(
        tmp_path,
        [{"queryId": "q-001", "query": "買い物", "relevantDocIds": ["doc-999"], "tags": []}],
    )

    with pytest.raises(DatasetError) as error:
        load_search_dataset(corpus_path, queries_path)

    assert "queries.jsonl line 1" in str(error.value)
    assert "doc-999" in str(error.value)


def test_rejects_a_query_without_relevant_docs(tmp_path: Path) -> None:
    corpus_path, queries_path = _write_search_files(
        tmp_path,
        [{"queryId": "q-001", "query": "買い物", "relevantDocIds": [], "tags": []}],
    )

    with pytest.raises(DatasetError) as error:
        load_search_dataset(corpus_path, queries_path)

    assert "queries.jsonl line 1" in str(error.value)


def test_rejects_a_duplicate_doc_id_in_the_corpus(tmp_path: Path) -> None:
    corpus_path = _write_jsonl(
        tmp_path / "corpus.jsonl",
        [
            {"docId": "doc-001", "text": "牛乳と卵を買う"},
            {"docId": "doc-001", "text": "歯医者の予約を入れる"},
        ],
    )
    queries_path = _write_jsonl(
        tmp_path / "queries.jsonl",
        [{"queryId": "q-001", "query": "買い物", "relevantDocIds": ["doc-001"], "tags": []}],
    )

    with pytest.raises(DatasetError) as error:
        load_search_dataset(corpus_path, queries_path)

    assert "corpus.jsonl line 2" in str(error.value)
    assert "doc-001" in str(error.value)


# 分類の評価データ v1 で使ってよい tag。書き間違えた tag は、tag ごとの集計で別の行になってしまう
_CLASSIFICATION_TAGS = frozenset(
    {
        "basic",
        "relative-date",
        "amount",
        "colloquial",
        "notation",
        "mixed",
        "ambiguous",
        "undated-plan",
        "place-only",
        "plan-word",
        DISPUTED_TAG,
    }
)


def _scored_classification_cases() -> list[ClassificationCase]:
    # disputed のケースは指標から外れるので、件数の条件も外した後の件数で確かめる
    dataset = load_classification_cases(CLASSIFICATION_DATASET)
    return [case for case in dataset.cases if DISPUTED_TAG not in case.tags]


def test_the_committed_classification_dataset_is_valid_and_balanced() -> None:
    cases = _scored_classification_cases()
    counts = Counter(case.expected_category for case in cases)

    assert len(cases) >= 60
    assert {
        category: counts[category] for category in CAPTURE_CATEGORIES if counts[category] < 10
    } == {}
    assert sum(case.should_clarify for case in cases) >= 10


def test_the_committed_classification_dataset_uses_only_known_tags() -> None:
    dataset = load_classification_cases(CLASSIFICATION_DATASET)
    unknown = {
        case.case_id: sorted(set(case.tags) - _CLASSIFICATION_TAGS)
        for case in dataset.cases
        if not set(case.tags) <= _CLASSIFICATION_TAGS
    }

    assert unknown == {}


def test_each_category_has_more_than_basic_cases() -> None:
    cases = _scored_classification_cases()
    for category in CAPTURE_CATEGORIES:
        in_category = [case for case in cases if case.expected_category == category]
        harder = [case for case in in_category if set(case.tags) - {"basic"}]

        assert len(harder) * 2 >= len(in_category), category


_SEARCH_KINDS = frozenset({"exact", "synonym", "paraphrase", "notation"})


def test_the_committed_search_dataset_is_valid() -> None:
    corpus, queries = load_search_dataset(SEARCH_CORPUS, SEARCH_QUERIES)

    assert len(corpus.cases) >= 60
    assert len(queries.cases) >= 30
    assert _SEARCH_KINDS <= {tag for query in queries.cases for tag in query.tags}


def test_the_committed_search_queries_cover_each_kind() -> None:
    # 語が重なる、同義語、言い換え、表記のゆれ。どれか 1 つに偏ると、keyword と semantic の
    # 差が、評価データの偏りで決まってしまう。disputed の質問は、指標に入らないので数えない
    _, queries = load_search_dataset(SEARCH_CORPUS, SEARCH_QUERIES)

    counts = Counter(
        tag for query in queries.cases if DISPUTED_TAG not in query.tags for tag in query.tags
    )

    for kind in _SEARCH_KINDS:
        assert counts[kind] >= 6, kind


def test_the_committed_search_queries_use_only_known_tags() -> None:
    # tag の綴りの違い(synonyms など)で、tag ごとの集計が割れるのを防ぐ
    _, queries = load_search_dataset(SEARCH_CORPUS, SEARCH_QUERIES)

    used = {tag for query in queries.cases for tag in query.tags}

    assert used <= _SEARCH_KINDS | {DISPUTED_TAG}


def test_search_dataset_v2_keeps_v1_and_adds_proper_noun_queries() -> None:
    v1_corpus, v1_queries = load_search_dataset(SEARCH_CORPUS, SEARCH_QUERIES)
    v2_corpus, v2_queries = load_search_dataset(
        EVALS_DIR / "capture-search-corpus-v2.jsonl",
        EVALS_DIR / "capture-search-queries-v2.jsonl",
    )

    assert v2_corpus.cases[: len(v1_corpus.cases)] == v1_corpus.cases
    assert len(v2_corpus.cases) >= len(v1_corpus.cases) + 12
    assert v2_queries.cases[: len(v1_queries.cases)] == v1_queries.cases
    proper = [query for query in v2_queries.cases if "proper-noun" in query.tags]
    assert len(proper) >= 16
    assert any("unseen" in query.tags for query in proper)
    assert sum(len(query.relevant_doc_ids) >= 2 for query in proper) >= 2


_V3_CATEGORIES = frozenset(
    {
        "compound",
        "okurigana",
        "conjugation",
        "false-positive",
        "short-term",
        "long-vowel",
        "particle",
    }
)


def test_search_dataset_v3_keeps_v2_and_adds_tokenization_queries() -> None:
    v2_corpus, v2_queries = load_search_dataset(
        EVALS_DIR / "capture-search-corpus-v2.jsonl",
        EVALS_DIR / "capture-search-queries-v2.jsonl",
    )
    v3_corpus, v3_queries = load_search_dataset(
        EVALS_DIR / "capture-search-corpus-v3.jsonl",
        EVALS_DIR / "capture-search-queries-v3.jsonl",
    )

    # v2 は、書き換えない。v3 は、その末尾に足したもの
    assert v3_corpus.cases[: len(v2_corpus.cases)] == v2_corpus.cases
    assert v3_queries.cases[: len(v2_queries.cases)] == v2_queries.cases
    assert len(v3_corpus.cases) >= len(v2_corpus.cases) + 16

    added = v3_queries.cases[len(v2_queries.cases) :]
    assert len(added) >= 20
    assert all("tokenization" in query.tags for query in added)
    counts = Counter(tag for query in added for tag in query.tags if tag in _V3_CATEGORIES)
    # 36 の基準: 7 つの分類を、それぞれ 3 問以上
    assert set(counts) == _V3_CATEGORIES
    assert all(count >= 3 for count in counts.values()), counts


def test_search_dataset_v3_false_positive_queries_leave_the_look_alikes_out() -> None:
    # 偽陽性の質問は、字が重なるだけの、別の意味の文書を、正解に入れない
    corpus, queries = load_search_dataset(
        EVALS_DIR / "capture-search-corpus-v3.jsonl",
        EVALS_DIR / "capture-search-queries-v3.jsonl",
    )
    text_by_id = {case.doc_id: case.text for case in corpus.cases}
    look_alikes = {
        "田中さん": "山田中学",
        "ハム": "ハムスター",
        "リス": "リスト",
        "本": "日本語",
        "米": "米国",
    }

    checked = 0
    for query in queries.cases:
        look_alike = look_alikes.get(query.query)
        if look_alike is None or "tokenization" not in query.tags:
            continue
        checked += 1
        assert any(look_alike in text for text in text_by_id.values()), query.query
        for doc_id in query.relevant_doc_ids:
            assert look_alike not in text_by_id[doc_id], (query.query, doc_id)
    assert checked == len(look_alikes)


_V4_CATEGORIES = frozenset(
    {
        "lt-conjugation",
        "lt-compound",
        "lt-okurigana",
        "lt-long-vowel",
        "lt-false-positive",
        "lt-detail",
        "lt-natural",
        "lt-paraphrase",
    }
)


def _load_v3_and_v4() -> tuple[Any, Any, Any, Any]:
    v3_corpus, v3_queries = load_search_dataset(
        EVALS_DIR / "capture-search-corpus-v3.jsonl",
        EVALS_DIR / "capture-search-queries-v3.jsonl",
    )
    v4_corpus, v4_queries = load_search_dataset(
        EVALS_DIR / "capture-search-corpus-v4.jsonl",
        EVALS_DIR / "capture-search-queries-v4.jsonl",
    )
    return v3_corpus, v3_queries, v4_corpus, v4_queries


def test_search_dataset_v4_keeps_v3_and_adds_long_documents_and_queries() -> None:
    v3_corpus, v3_queries, v4_corpus, v4_queries = _load_v3_and_v4()

    # v3 は、書き換えない。v4 は、その末尾に足したもの
    assert v4_corpus.cases[: len(v3_corpus.cases)] == v3_corpus.cases
    assert v4_queries.cases[: len(v3_queries.cases)] == v3_queries.cases

    added_docs = v4_corpus.cases[len(v3_corpus.cases) :]
    assert len(added_docs) >= 30
    lengths = sorted(len(case.text) for case in added_docs)
    # 長文の評価: v3 の文書は平均 12 文字(最長 22 文字)。足す文書は、すべて 60 文字以上
    assert lengths[0] >= 60
    assert lengths[len(lengths) // 2] >= 80

    added_queries = v4_queries.cases[len(v3_queries.cases) :]
    assert len(added_queries) >= 24
    assert all("long-text" in query.tags for query in added_queries)
    counts = Counter(tag for query in added_queries for tag in query.tags if tag in _V4_CATEGORIES)
    assert set(counts) == _V4_CATEGORIES
    assert all(count >= 3 for count in counts.values()), counts


def test_search_dataset_v4_new_documents_do_not_change_the_v3_answers() -> None:
    # 足した文書は、v3 の質問の正解を変えない。v3 の質問の語(助詞を除く)が、足した文書に
    # 出てこないことで確かめる。例外は「リス」だけ。「リスニング」「リスト」は、リスと別の語で、
    # v3 でも「リスト」を、正解に入れていない(偽陽性の罠として、そのまま残す)
    v3_corpus, v3_queries, v4_corpus, _ = _load_v3_and_v4()
    added_docs = v4_corpus.cases[len(v3_corpus.cases) :]
    allowed = {"リス"}

    for query in v3_queries.cases:
        core = query.query.rstrip("はをのがにでと")
        if core in allowed:
            continue
        for case in added_docs:
            assert core not in case.text, (query.query, case.doc_id)


def test_search_dataset_v4_false_positive_queries_leave_the_look_alikes_out() -> None:
    corpus, queries = load_search_dataset(
        EVALS_DIR / "capture-search-corpus-v4.jsonl",
        EVALS_DIR / "capture-search-queries-v4.jsonl",
    )
    text_by_id = {case.doc_id: case.text for case in corpus.cases}
    look_alikes = {"海老": "海老名", "大学": "大学芋", "桜": "桜木町"}

    checked = 0
    for query in queries.cases:
        look_alike = look_alikes.get(query.query)
        if look_alike is None or "lt-false-positive" not in query.tags:
            continue
        checked += 1
        assert any(look_alike in text for text in text_by_id.values()), query.query
        for doc_id in query.relevant_doc_ids:
            assert look_alike not in text_by_id[doc_id], (query.query, doc_id)
    assert checked == len(look_alikes)


def test_search_dataset_v5_is_a_holdout_added_after_the_weights_were_chosen() -> None:
    v4_corpus, v4_queries = load_search_dataset(
        EVALS_DIR / "capture-search-corpus-v4.jsonl",
        EVALS_DIR / "capture-search-queries-v4.jsonl",
    )
    v5_corpus, v5_queries = load_search_dataset(
        EVALS_DIR / "capture-search-corpus-v5.jsonl",
        EVALS_DIR / "capture-search-queries-v5.jsonl",
    )

    # 文書は、v4 の末尾に足す。質問は、重みの選択に使っていない、新しいものだけ
    assert v5_corpus.cases[: len(v4_corpus.cases)] == v4_corpus.cases
    assert len(v5_corpus.cases) - len(v4_corpus.cases) >= 30
    assert len(v5_queries.cases) >= 30
    assert all("holdout" in query.tags for query in v5_queries.cases)

    v4_query_texts = {query.query for query in v4_queries.cases}
    v4_query_ids = {query.query_id for query in v4_queries.cases}
    assert all(query.query not in v4_query_texts for query in v5_queries.cases)
    assert all(query.query_id not in v4_query_ids for query in v5_queries.cases)

    paraphrases = [query for query in v5_queries.cases if "ho-paraphrase" in query.tags]
    assert len(paraphrases) >= 5
