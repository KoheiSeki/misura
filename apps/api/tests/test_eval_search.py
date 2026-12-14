import hashlib
import json
import math
import sys
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, cast
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest

import misura.evals.__main__ as cli
from misura.ai.embedding import CAPTURE_EMBED_DIMENSIONS, CAPTURE_EMBED_VERSION, Embedding
from misura.core.config import get_settings
from misura.evals.constants import DISPUTED_TAG
from misura.evals.datasets import SearchDocumentCase, SearchQueryCase
from misura.evals.keyword_methods import KeywordRanker
from misura.evals.report import RunMetadata, render_search_markdown
from misura.evals.search import run_search
from misura.modules.captures.constants import CAPTURE_SEARCH_MODES
from misura.modules.captures.search import SearchDocument


class _Clock:
    """呼ぶたびに 0.01 秒進む時計。`advance` で、決めた秒数だけ進められる。"""

    def __init__(self) -> None:
        self._now = 0.0

    def __call__(self) -> float:
        self._now += 0.01
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


class _StubEmbedder:
    """本文ごとに決めたベクトルを返す embedder。順位を、手で計算できるようにする。

    `clock` を渡すと、1 回の embedding に `cost` 秒かかったことにする。
    """

    def __init__(self, *, clock: _Clock | None = None, cost: float = 0.0) -> None:
        self.calls: list[str] = []
        self._clock = clock
        self._cost = cost

    async def embed_text(self, text: str) -> Embedding:
        self.calls.append(text)
        if self._clock is not None:
            self._clock.advance(self._cost)
        vector = _VECTORS[text]
        return Embedding(
            vector=vector, model="stub", dimensions=len(vector), version=CAPTURE_EMBED_VERSION
        )


_VECTORS: dict[str, tuple[float, ...]] = {
    "牛乳を買う": (1, 0),
    "あとで読む記事": (0, 1),
    "ランチ 1200 円": (0.6, 0.8),
    "ミルクを買う": (0.8, 0.6),
    "牛乳": (1, 0),
    "ミルク": (1, 0),
    "記事": (0, 1),
}

_CORPUS = (
    SearchDocumentCase(doc_id="doc-001", text="牛乳を買う"),
    SearchDocumentCase(doc_id="doc-002", text="あとで読む記事"),
    SearchDocumentCase(doc_id="doc-003", text="ランチ 1200 円"),
    SearchDocumentCase(doc_id="doc-004", text="ミルクを買う"),
)

# 質問「牛乳」: keyword は doc-001 だけ。semantic は doc-001、doc-004、doc-003 の順
# 質問「ミルク」: keyword は doc-004 だけ(語が重なる)。semantic は doc-001、doc-004、
# doc-003 の順。正解は doc-001 と doc-004 で、keyword は半分しか見つけられない
_QUERIES = (
    SearchQueryCase(
        query_id="q-001",
        query="牛乳",
        relevant_doc_ids=frozenset({"doc-001"}),
        tags=("exact",),
    ),
    SearchQueryCase(
        query_id="q-002",
        query="ミルク",
        relevant_doc_ids=frozenset({"doc-001", "doc-004"}),
        tags=("synonym", "notation"),
    ),
)

# 正解を、わざと keyword と semantic の両方が外す質問。指標に入れると、平均が下がる
_DISPUTED_QUERY = SearchQueryCase(
    query_id="q-003",
    query="記事",
    relevant_doc_ids=frozenset({"doc-001"}),
    tags=(DISPUTED_TAG,),
)


def _mode(metrics: dict[str, object], mode: str) -> dict[str, Any]:
    return cast(dict[str, Any], metrics[mode])


def _ranked(
    results: tuple[Any, ...],
) -> dict[tuple[str, str], tuple[str, ...]]:
    return {(result.query_id, result.mode): result.ranked_doc_ids for result in results}


async def test_run_search_scores_every_mode() -> None:
    result = await run_search(_CORPUS, _QUERIES, embedder=_StubEmbedder(), clock=_Clock())

    metrics = result.metrics
    assert metrics["documents"] == 4
    assert metrics["queries"] == 2
    assert metrics["disputed"] == 0
    assert "dimensions" not in metrics

    for mode in CAPTURE_SEARCH_MODES:
        scores = _mode(metrics, mode)
        for key in (
            "recall_at_5",
            "recall_at_10",
            "mrr",
            "ndcg_at_5",
            "latency_p50_ms",
            "latency_p95_ms",
            "by_tag",
        ):
            assert key in scores, (mode, key)

    # keyword: 「牛乳」は doc-001 を 1 位で見つける。「ミルク」は doc-004 を 1 位で見つけるが、
    # もう 1 つの正解 doc-001 を見つけられない。nDCG は、DCG が 1、理想の IDCG が
    # 1 + 1 / log2(3)
    keyword = _mode(metrics, "keyword")
    assert keyword["recall_at_5"] == pytest.approx((1.0 + 0.5) / 2)
    assert keyword["recall_at_10"] == pytest.approx((1.0 + 0.5) / 2)
    assert keyword["mrr"] == pytest.approx(1.0)
    assert keyword["ndcg_at_5"] == pytest.approx((1.0 + 1 / (1 + 1 / math.log2(3))) / 2)

    # semantic と hybrid は、「ミルク」でも 2 つの正解を上位 2 件に並べる
    for mode in ("semantic", "hybrid"):
        scores = _mode(metrics, mode)
        assert scores["recall_at_5"] == pytest.approx(1.0)
        assert scores["recall_at_10"] == pytest.approx(1.0)
        assert scores["mrr"] == pytest.approx(1.0)
        assert scores["ndcg_at_5"] == pytest.approx(1.0)


async def test_run_search_scores_the_queries_by_tag() -> None:
    result = await run_search(_CORPUS, _QUERIES, embedder=_StubEmbedder(), clock=_Clock())

    # 2 つの tag を持つ質問は、それぞれの tag に数える。tag は名前の順に並ぶ
    keyword_by_tag = _mode(result.metrics, "keyword")["by_tag"]
    assert list(keyword_by_tag) == ["exact", "notation", "synonym"]
    assert keyword_by_tag == {
        "exact": {"recall_at_5": pytest.approx(1.0), "queries": 1},
        "notation": {"recall_at_5": pytest.approx(0.5), "queries": 1},
        "synonym": {"recall_at_5": pytest.approx(0.5), "queries": 1},
    }
    hybrid_by_tag = _mode(result.metrics, "hybrid")["by_tag"]
    assert hybrid_by_tag["synonym"] == {"recall_at_5": pytest.approx(1.0), "queries": 1}

    # 3 つの mode は同じ質問の集まりで数える。レポートの By tag の表は、tag と質問の数を
    # 最初の mode から取るので、mode によって違うと、表が黙って食い違う
    query_counts = {
        mode: {
            tag: scores["queries"] for tag, scores in _mode(result.metrics, mode)["by_tag"].items()
        }
        for mode in CAPTURE_SEARCH_MODES
    }
    assert query_counts["keyword"] == query_counts["semantic"] == query_counts["hybrid"]


async def test_run_search_returns_every_query_for_every_mode() -> None:
    result = await run_search(_CORPUS, _QUERIES, embedder=_StubEmbedder(), clock=_Clock())

    # 質問の順に、その中で CAPTURE_SEARCH_MODES の順に並ぶ
    assert [(r.query_id, r.mode) for r in result.results] == [
        (query_id, mode) for query_id in ("q-001", "q-002") for mode in CAPTURE_SEARCH_MODES
    ]
    # 順位は、doc_id の並びで残す。内部の UUID は外に出さない
    assert _ranked(result.results) == {
        ("q-001", "keyword"): ("doc-001",),
        ("q-001", "semantic"): ("doc-001", "doc-004", "doc-003"),
        ("q-001", "hybrid"): ("doc-001", "doc-004", "doc-003"),
        ("q-002", "keyword"): ("doc-004",),
        ("q-002", "semantic"): ("doc-001", "doc-004", "doc-003"),
        # keyword と semantic の両方に出た doc-004 が、semantic だけに出た doc-001 より上
        ("q-002", "hybrid"): ("doc-004", "doc-001", "doc-003"),
    }


async def test_run_search_embeds_the_corpus_once() -> None:
    embedder = _StubEmbedder()

    await run_search(_CORPUS, _QUERIES, embedder=embedder, clock=_Clock())

    # 文書は、run の最初に 1 回ずつ。質問は、semantic と hybrid が、それぞれ 1 回ずつ
    for document in _CORPUS:
        assert embedder.calls.count(document.text) == 1, document.text
    for query in _QUERIES:
        assert embedder.calls.count(query.query) == 2, query.query
    assert len(embedder.calls) == 4 + 2 * 2


async def test_run_search_counts_the_query_embedding_in_the_latency() -> None:
    clock = _Clock()
    # 1 回の embedding に 0.1 秒かかる。文書の embedding は、質問ごとの時間に入れない
    embedder = _StubEmbedder(clock=clock, cost=0.1)

    result = await run_search(_CORPUS, _QUERIES, embedder=embedder, clock=clock)

    # keyword は embedding を使わないので、時計の 2 回の読みの差の 0.01 秒だけ
    assert _mode(result.metrics, "keyword")["latency_p50_ms"] == pytest.approx(10.0)
    assert _mode(result.metrics, "keyword")["latency_p95_ms"] == pytest.approx(10.0)
    # semantic と hybrid は、質問の embedding の 0.1 秒を含む
    for mode in ("semantic", "hybrid"):
        assert _mode(result.metrics, mode)["latency_p50_ms"] == pytest.approx(110.0)
        assert _mode(result.metrics, mode)["latency_p95_ms"] == pytest.approx(110.0)
    assert {r.mode: r.latency_ms for r in result.results if r.query_id == "q-001"} == {
        "keyword": pytest.approx(10.0),
        "semantic": pytest.approx(110.0),
        "hybrid": pytest.approx(110.0),
    }


async def test_run_search_leaves_disputed_queries_out_of_the_metrics() -> None:
    result = await run_search(
        _CORPUS, (*_QUERIES, _DISPUTED_QUERY), embedder=_StubEmbedder(), clock=_Clock()
    )

    # 正解を外す disputed の質問を入れても、指標と tag は変わらない
    assert result.metrics["queries"] == 2
    assert result.metrics["disputed"] == 1
    assert _mode(result.metrics, "keyword")["recall_at_5"] == pytest.approx((1.0 + 0.5) / 2)
    assert DISPUTED_TAG not in _mode(result.metrics, "keyword")["by_tag"]
    # 順位の記録には残る
    assert len(result.results) == 3 * len(CAPTURE_SEARCH_MODES)
    assert _ranked(result.results)[("q-003", "keyword")] == ("doc-002",)


async def test_run_search_scores_an_empty_ranking_as_zero() -> None:
    # 語が重ならず、keyword が何も見つけない質問も、0 点として平均に入れる。
    # 飛ばすと、見つからないことが評価に現れない
    corpus = (SearchDocumentCase(doc_id="doc-001", text="牛乳を買う"),)
    queries = (
        SearchQueryCase(
            query_id="q-001",
            query="ミルク",
            relevant_doc_ids=frozenset({"doc-001"}),
            tags=("synonym",),
        ),
    )

    result = await run_search(corpus, queries, embedder=_StubEmbedder(), clock=_Clock())

    assert _ranked(result.results)[("q-001", "keyword")] == ()
    keyword = _mode(result.metrics, "keyword")
    assert keyword["recall_at_5"] == 0.0
    assert keyword["mrr"] == 0.0
    assert keyword["ndcg_at_5"] == 0.0
    assert _mode(result.metrics, "semantic")["recall_at_5"] == pytest.approx(1.0)


async def test_render_search_markdown_compares_the_modes() -> None:
    clock = _Clock()
    result = await run_search(_CORPUS, _QUERIES, embedder=_StubEmbedder(), clock=clock)
    metadata = RunMetadata(
        suite="search",
        label="stub",
        started_at=datetime(2026, 12, 3, 9, 0, tzinfo=UTC),
        git_sha="a" * 40,
        git_dirty=False,
        datasets=(),
        implementation="stub",
        model=None,
        base_url_host=None,
        prompt_version=None,
        temperature=None,
        repeats=1,
        dimensions=2,
    )

    markdown = render_search_markdown(metadata, result.metrics)

    headings = ["## Run", "## Comparison", "## By tag", "## Latency"]
    positions = [markdown.index(heading) for heading in headings]
    assert positions == sorted(positions)
    # 3 つの mode を、1 つの表に並べて比べる
    assert "| Mode | Recall@5 | Recall@10 | MRR | nDCG@5 |" in markdown
    assert "| Dimensions | 2 |" in markdown
    assert "| keyword | 0.750 | 0.750 | 1.000 | 0.807 |" in markdown
    assert "| semantic | 1.000 | 1.000 | 1.000 | 1.000 |" in markdown
    assert "| hybrid | 1.000 | 1.000 | 1.000 | 1.000 |" in markdown
    # tag ごとの Recall@5 も、mode を列にして並べる。hybrid が効く tag が見つけやすい
    assert "| Tag | Queries | keyword | semantic | hybrid |" in markdown
    assert "| synonym | 1 | 0.500 | 1.000 | 1.000 |" in markdown
    assert "| Mode | p50 | p95 |" in markdown
    assert "| keyword | 10.0 ms | 10.0 ms |" in markdown


@pytest.fixture
def clear_settings() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    return path


def _search_files(tmp_path: Path, *, relevant: str = "doc-001") -> tuple[Path, Path]:
    corpus = _write_jsonl(
        tmp_path / "corpus.jsonl",
        [
            {"docId": "doc-001", "text": "牛乳を買う"},
            {"docId": "doc-002", "text": "あとで読む記事"},
            {"docId": "doc-003", "text": "ランチ 1200 円"},
        ],
    )
    queries = _write_jsonl(
        tmp_path / "queries.jsonl",
        [
            {"queryId": "q-001", "query": "牛乳", "relevantDocIds": [relevant], "tags": ["exact"]},
            {
                "queryId": "q-002",
                "query": "ミルク",
                "relevantDocIds": [relevant],
                "tags": ["synonym"],
            },
        ],
    )
    return corpus, queries


def _search_args(corpus: Path, queries: Path, reports_dir: Path, *extra: str) -> list[str]:
    return [
        "search",
        "--corpus",
        str(corpus),
        "--queries",
        str(queries),
        "--reports-dir",
        str(reports_dir),
        *extra,
    ]


def _never_called(*_: object, **__: object) -> object:
    raise AssertionError("the embedder must not be built")


def test_main_writes_a_search_report_with_the_fake_embedder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    corpus, queries = _search_files(tmp_path)
    reports_dir = tmp_path / "reports"

    code = cli.main(_search_args(corpus, queries, reports_dir, "--embedder", "fake"))

    assert code == 0
    md_files = list(reports_dir.glob("*.md"))
    json_files = list(reports_dir.glob("*.json"))
    assert len(md_files) == len(json_files) == 1
    assert md_files[0].name.endswith(f"-search-fake-{CAPTURE_EMBED_DIMENSIONS}d.md")

    report = json.loads(json_files[0].read_text(encoding="utf-8"))
    metadata = report["metadata"]
    assert metadata["suite"] == "search"
    assert metadata["label"] == f"fake-{CAPTURE_EMBED_DIMENSIONS}d"
    assert metadata["implementation"] == "fake"
    assert metadata["model"] is None
    assert metadata["base_url_host"] is None
    assert [d["sha256"] for d in metadata["datasets"]] == [
        hashlib.sha256(corpus.read_bytes()).hexdigest(),
        hashlib.sha256(queries.read_bytes()).hexdigest(),
    ]
    assert metadata["dimensions"] == CAPTURE_EMBED_DIMENSIONS
    assert "dimensions" not in report["metrics"]
    assert report["metrics"]["queries"] == 2
    # 質問の数 x mode の数。1 件が 1 つの dict
    assert len(report["cases"]) == 2 * len(CAPTURE_SEARCH_MODES)
    assert set(report["cases"][0]) == {"query_id", "mode", "ranked_doc_ids", "latency_ms"}
    # 「ミルク」は、語が重ならないので keyword は見つけられない。fake の固定ベクトルで
    # 意味が近い「牛乳を買う」を見つける semantic と、それを合わせた hybrid は見つける
    assert report["metrics"]["keyword"]["recall_at_5"] == pytest.approx(0.5)
    assert report["metrics"]["hybrid"]["recall_at_5"] == pytest.approx(1.0)

    out = capsys.readouterr().out
    assert str(md_files[0]) in out
    assert str(json_files[0]) in out


def test_main_requires_the_embedding_key_for_the_provider_embedder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clear_settings: None,
) -> None:
    corpus, queries = _search_files(tmp_path)
    reports_dir = tmp_path / "reports"
    monkeypatch.setenv("MISURA_OPEN_AI_EMBEDDING_API_KEY", "")
    monkeypatch.setattr(cli, "ProviderTextEmbedder", _never_called)

    code = cli.main(_search_args(corpus, queries, reports_dir, "--embedder", "provider"))

    assert code == 2
    assert "MISURA_OPEN_AI_EMBEDDING_API_KEY" in capsys.readouterr().err
    assert list(reports_dir.glob("*")) == []


class _FakeProviderEmbedder:
    """ProviderTextEmbedder の代わり。作ったときの引数を残し、次元数どおりのベクトルを返す。"""

    created: ClassVar[list[dict[str, object]]] = []

    def __init__(self, **kwargs: object) -> None:
        _FakeProviderEmbedder.created.append(kwargs)
        self._dimensions = cast(int, kwargs["dimensions"])

    async def embed_text(self, text: str) -> Embedding:
        del text
        vector = (1.0, *([0.0] * (self._dimensions - 1)))
        return Embedding(
            vector=vector,
            model="embed-model",
            dimensions=self._dimensions,
            version=CAPTURE_EMBED_VERSION,
        )


def test_main_passes_the_dimensions_to_the_provider_embedder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clear_settings: None
) -> None:
    corpus, queries = _search_files(tmp_path)
    reports_dir = tmp_path / "reports"
    _FakeProviderEmbedder.created = []
    monkeypatch.setattr(cli, "ProviderTextEmbedder", _FakeProviderEmbedder)
    monkeypatch.setenv("MISURA_OPEN_AI_EMBEDDING_API_KEY", "test-key")
    monkeypatch.setenv(
        "MISURA_OPEN_AI_EMBEDDING_BASE_URL", "https://user:secret@embed.example.com/v1"
    )
    monkeypatch.setenv("MISURA_OPEN_AI_EMBEDDING_MODEL", "embed-model")

    code = cli.main(
        _search_args(corpus, queries, reports_dir, "--embedder", "provider", "--dimensions", "256")
    )

    assert code == 0
    assert _FakeProviderEmbedder.created == [{"dimensions": 256}]
    json_path = next(reports_dir.glob("*.json"))
    assert json_path.name.endswith("-search-provider-256d.json")
    report_text = json_path.read_text(encoding="utf-8")
    report = json.loads(report_text)
    assert report["metadata"]["implementation"] == "provider"
    assert report["metadata"]["model"] == "embed-model"
    assert report["metadata"]["base_url_host"] == "embed.example.com"
    assert report["metadata"]["dimensions"] == 256
    assert "secret" not in report_text
    assert "test-key" not in report_text


def test_main_defaults_the_provider_dimensions_to_the_production_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clear_settings: None
) -> None:
    corpus, queries = _search_files(tmp_path)
    _FakeProviderEmbedder.created = []
    monkeypatch.setattr(cli, "ProviderTextEmbedder", _FakeProviderEmbedder)
    monkeypatch.setenv("MISURA_OPEN_AI_EMBEDDING_API_KEY", "test-key")

    code = cli.main(_search_args(corpus, queries, tmp_path / "reports", "--embedder", "provider"))

    assert code == 0
    assert _FakeProviderEmbedder.created == [{"dimensions": CAPTURE_EMBED_DIMENSIONS}]


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (("--embedder", "fake", "--dimensions", "256"), "--dimensions"),
        (("--embedder", "provider", "--dimensions", "0"), "--dimensions"),
    ],
    ids=["fake_has_fixed_dimensions", "dimensions_below_one"],
)
def test_main_rejects_unusable_dimensions_before_reading_anything(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    extra: tuple[str, ...],
    message: str,
) -> None:
    # fake の次元数は固定。指定を黙って無視すると、レポートの label が実際と食い違う。
    # corpus のパスは存在しない。引数だけで分かる確認なので、読む前に止まる
    reports_dir = tmp_path / "reports"
    monkeypatch.setattr(cli, "ProviderTextEmbedder", _never_called)

    code = cli.main(
        _search_args(tmp_path / "missing-corpus.jsonl", tmp_path / "q.jsonl", reports_dir, *extra)
    )

    assert code == 2
    err = capsys.readouterr().err
    assert message in err
    assert "missing-corpus" not in err
    assert list(reports_dir.glob("*")) == []


def test_main_stops_before_embedding_on_a_broken_search_dataset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clear_settings: None,
) -> None:
    # 正解の doc-999 が corpus に無い。embedding の API を 1 回も呼ばずに止まる
    corpus, queries = _search_files(tmp_path, relevant="doc-999")
    reports_dir = tmp_path / "reports"
    monkeypatch.setenv("MISURA_OPEN_AI_EMBEDDING_API_KEY", "test-key")
    monkeypatch.setattr(cli, "ProviderTextEmbedder", _never_called)

    code = cli.main(_search_args(corpus, queries, reports_dir, "--embedder", "provider"))

    assert code == 2
    assert "queries.jsonl" in capsys.readouterr().err
    assert list(reports_dir.glob("*")) == []


async def test_run_search_passes_the_keyword_weight_to_the_hybrid() -> None:
    # 重み 0 の hybrid は、keyword の分を足さないので、semantic と同じ順位になる
    result = await run_search(
        _CORPUS, _QUERIES, embedder=_StubEmbedder(), clock=_Clock(), keyword_weight=0
    )

    ranked = _ranked(result.results)
    for query in _QUERIES:
        assert ranked[(query.query_id, "hybrid")] == ranked[(query.query_id, "semantic")]


def test_main_records_the_rrf_constant_and_the_keyword_weight(tmp_path: Path) -> None:
    corpus, queries = _search_files(tmp_path)
    reports_dir = tmp_path / "reports"

    code = cli.main(
        _search_args(
            corpus,
            queries,
            reports_dir,
            "--embedder",
            "fake",
            "--rrf-k",
            "10",
            "--keyword-weight",
            "0.5",
        )
    )

    assert code == 0
    json_path = next(reports_dir.glob("*.json"))
    metadata = json.loads(json_path.read_text(encoding="utf-8"))["metadata"]
    assert metadata["rrf_k"] == 10
    assert metadata["keyword_weight"] == 0.5
    assert metadata["label"] == f"fake-{CAPTURE_EMBED_DIMENSIONS}d-k10-w0.5"
    assert "k10-w0.5" in json_path.name


def test_main_records_the_default_rrf_constant_and_keyword_weight(tmp_path: Path) -> None:
    corpus, queries = _search_files(tmp_path)
    reports_dir = tmp_path / "reports"

    code = cli.main(_search_args(corpus, queries, reports_dir, "--embedder", "fake"))

    assert code == 0
    metadata = json.loads(next(reports_dir.glob("*.json")).read_text(encoding="utf-8"))["metadata"]
    assert metadata["rrf_k"] == 60
    assert metadata["keyword_weight"] == 1.0
    assert metadata["label"] == f"fake-{CAPTURE_EMBED_DIMENSIONS}d"


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (("--rrf-k", "0"), "--rrf-k"),
        (("--keyword-weight", "-1"), "--keyword-weight"),
        (("--keyword-weight", "nan"), "--keyword-weight"),
    ],
    ids=["rrf_k_below_one", "negative_weight", "weight_not_finite"],
)
def test_main_rejects_an_unusable_rrf_constant_or_weight(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    extra: tuple[str, ...],
    message: str,
) -> None:
    reports_dir = tmp_path / "reports"

    code = cli.main(
        _search_args(
            tmp_path / "missing-corpus.jsonl",
            tmp_path / "q.jsonl",
            reports_dir,
            "--embedder",
            "fake",
            *extra,
        )
    )

    assert code == 2
    assert message in capsys.readouterr().err
    assert list(reports_dir.glob("*")) == []


def _capture_id(doc_id: str) -> UUID:
    # run_search が、doc_id から作る capture_id と同じ決め方(`_embed_corpus` の docstring)
    return uuid5(NAMESPACE_URL, doc_id)


async def test_run_search_ranks_keyword_and_hybrid_with_the_ranker_from_the_factory() -> None:
    seen: dict[str, object] = {}

    @asynccontextmanager
    async def factory(documents: Sequence[SearchDocument]) -> AsyncIterator[KeywordRanker]:
        seen["texts"] = sorted(document.text for document in documents)

        async def ranker(query: str) -> list[UUID]:
            return [_capture_id("doc-004")] if query == "牛乳" else []

        yield ranker
        seen["closed"] = True

    result = await run_search(
        _CORPUS,
        _QUERIES,
        embedder=_StubEmbedder(),
        clock=_Clock(),
        keyword_ranker_factory=factory,
    )

    ranked = _ranked(result.results)
    assert ranked[("q-001", "keyword")] == ("doc-004",)
    assert ranked[("q-002", "keyword")] == ()
    # 工場は、埋め込み済みの全文書で、1 回だけ呼ばれ、run が終わったら閉じられる
    assert seen["texts"] == sorted(case.text for case in _CORPUS)
    assert seen["closed"] is True
    # hybrid は、渡された keyword の順位と、本番の semantic の順位を、本番の合わせ方でまとめる。
    # 質問「牛乳」: semantic は doc-001、doc-004、doc-003 の順。keyword は doc-004 だけ
    assert ranked[("q-001", "hybrid")][:3] == ("doc-004", "doc-001", "doc-003")
    # semantic は、工場の影響を受けない
    assert ranked[("q-001", "semantic")][0] == "doc-001"


async def test_run_search_closes_the_ranker_even_when_a_search_fails() -> None:
    closed: list[bool] = []

    @asynccontextmanager
    async def factory(documents: Sequence[SearchDocument]) -> AsyncIterator[KeywordRanker]:
        async def ranker(query: str) -> list[UUID]:
            raise RuntimeError("boom")

        try:
            yield ranker
        finally:
            closed.append(True)

    with pytest.raises(RuntimeError, match="boom"):
        await run_search(
            _CORPUS,
            _QUERIES,
            embedder=_StubEmbedder(),
            clock=_Clock(),
            keyword_ranker_factory=factory,
        )

    assert closed == [True]


def test_main_records_the_default_keyword_method(tmp_path: Path) -> None:
    corpus, queries = _search_files(tmp_path)
    reports_dir = tmp_path / "reports"

    code = cli.main(_search_args(corpus, queries, reports_dir, "--embedder", "fake"))

    assert code == 0
    json_path = next(reports_dir.glob("*.json"))
    metadata = json.loads(json_path.read_text(encoding="utf-8"))["metadata"]
    assert metadata["keyword_method"] == "tfidf"
    assert metadata["label"] == f"fake-{CAPTURE_EMBED_DIMENSIONS}d"
    assert "Keyword method" in next(reports_dir.glob("*.md")).read_text(encoding="utf-8")


def test_main_measures_the_sudachi_method_and_labels_the_report(tmp_path: Path) -> None:
    pytest.importorskip("sudachipy")
    pytest.importorskip("sudachidict_core")
    corpus, queries = _search_files(tmp_path)
    reports_dir = tmp_path / "reports"

    code = cli.main(
        _search_args(
            corpus, queries, reports_dir, "--embedder", "fake", "--keyword-method", "sudachi"
        )
    )

    assert code == 0
    json_path = next(reports_dir.glob("*.json"))
    report = json.loads(json_path.read_text(encoding="utf-8"))
    assert report["metadata"]["keyword_method"] == "sudachi"
    assert report["metadata"]["label"] == f"fake-{CAPTURE_EMBED_DIMENSIONS}d-sudachi"
    assert report["metrics"]["keyword"]["recall_at_5"] is not None


def test_main_rejects_sudachi_without_the_library_before_reading_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "sudachipy", None)
    reports_dir = tmp_path / "reports"

    code = cli.main(
        _search_args(
            tmp_path / "missing-corpus.jsonl",
            tmp_path / "q.jsonl",
            reports_dir,
            "--embedder",
            "fake",
            "--keyword-method",
            "sudachi",
        )
    )

    assert code == 2
    assert "--group eval" in capsys.readouterr().err
    assert list(reports_dir.glob("*")) == []


@pytest.mark.parametrize("method", ["pgroonga", "pgroonga-mecab"])
def test_main_rejects_pgroonga_without_a_database_url(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clear_settings: None,
    method: str,
) -> None:
    monkeypatch.setenv("MISURA_DATABASE_URL", "")
    reports_dir = tmp_path / "reports"

    code = cli.main(
        _search_args(
            tmp_path / "missing-corpus.jsonl",
            tmp_path / "q.jsonl",
            reports_dir,
            "--embedder",
            "fake",
            "--keyword-method",
            method,
        )
    )

    assert code == 2
    assert "MISURA_DATABASE_URL" in capsys.readouterr().err
    assert list(reports_dir.glob("*")) == []


def test_main_rejects_an_unknown_keyword_method(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # argparse の choices の誤りは、main の戻り値ではなく、SystemExit(2) になる
    with pytest.raises(SystemExit) as raised:
        cli.main(
            _search_args(
                tmp_path / "c.jsonl",
                tmp_path / "q.jsonl",
                tmp_path / "reports",
                "--embedder",
                "fake",
                "--keyword-method",
                "bigram",
            )
        )

    assert raised.value.code == 2
    assert "--keyword-method" in capsys.readouterr().err
