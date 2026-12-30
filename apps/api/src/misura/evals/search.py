"""検索の評価の run。keyword、semantic、hybrid の 3 つを、同じ質問と文書で測る。

本番の検索と同じ順位付けの関数(`modules/captures/search.py`)を、そのまま呼ぶ。評価の
ための別の実装を作ると、測った結果が、本番の検索と食い違うため。評価が本番に依存し、
逆の依存は作らない。

レポートの書き出しは `report.py` が受け持つ。この module は、順位と指標を作るだけで、
`report.py` を import しない。互いに import し合わないようにするため。
"""

import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from uuid import NAMESPACE_URL, UUID, uuid5

from misura.ai.embedding import TextEmbedder
from misura.evals.constants import (
    DEFAULT_KEYWORD_WEIGHT,
    DEFAULT_RRF_K,
    DISPUTED_TAG,
    EVAL_USER_ID,
)
from misura.evals.datasets import SearchDocumentCase, SearchQueryCase
from misura.evals.keyword_methods import KeywordRanker, KeywordRankerFactory
from misura.evals.metrics import mean, ndcg_at_k, percentile, recall_at_k, reciprocal_rank
from misura.modules.captures.constants import (
    CAPTURE_SEARCH_MODE_HYBRID,
    CAPTURE_SEARCH_MODE_KEYWORD,
    CAPTURE_SEARCH_MODE_SEMANTIC,
    CAPTURE_SEARCH_MODES,
    CAPTURE_STATUS_COMPLETED,
)
from misura.modules.captures.search import (
    SearchDocument,
    fuse_rankings_by_rrf,
    rank_capture_by_keyword,
    rank_captures_by_hybrid,
    rank_captures_by_semantic,
)


@dataclass(frozen=True, slots=True)
class SearchRunResult:
    """検索の run の結果。

    Attributes:
        results: 質問ごと、mode ごとの結果。質問の順で、その中は `CAPTURE_SEARCH_MODES` の順。
            disputed の質問も含む。
        metrics: レポートに書く指標。値は JSON にそのまま書ける型。構造は `run_search`
            の docstring にある。
    """

    results: tuple[QueryResult, ...]
    metrics: dict[str, object]


@dataclass(frozen=True, slots=True)
class QueryResult:
    """1 つの質問を、1 つの mode で検索した結果。

    Attributes:
        query_id: 質問の ID。
        mode: 検索の mode。`CAPTURE_SEARCH_MODES` のどれか。
        ranked_doc_ids: 見つかった文書の doc_id。順位の高い順。何も見つからなければ空。
            件数は打ち切らない。Recall@5 と Recall@10 のように、k を変えて測れるように
            するため。
        latency_ms: 検索にかかった時間(ミリ秒)。semantic と hybrid は、質問の
            embedding を作る時間も含む。
    """

    query_id: str
    mode: str
    ranked_doc_ids: tuple[str, ...]
    latency_ms: float


async def run_search(
    corpus: Sequence[SearchDocumentCase],
    queries: Sequence[SearchQueryCase],
    *,
    embedder: TextEmbedder,
    clock: Callable[[], float] = time.perf_counter,
    rrf_k: int = DEFAULT_RRF_K,
    keyword_weight: float = DEFAULT_KEYWORD_WEIGHT,
    keyword_ranker_factory: KeywordRankerFactory | None = None,
) -> SearchRunResult:
    """全文書を 1 回 embedding にし、全質問を 3 つの mode で検索して、順位と指標をまとめる。

    文書の embedding は、run の最初に 1 件ずつ作る。本番は、保存済みの embedding を使い、
    検索のたびには作り直さない。それと同じ条件にするため。質問の embedding は、semantic と
    hybrid が、それぞれ作る。hybrid は、中で semantic を呼ぶ本番の関数をそのまま使うので、
    共有する工夫はしない。そのため、2 つの latency は、どちらも質問の embedding を含み、
    公平に比べられる。

    keyword の方式は、`keyword_ranker_factory` で差し替える。None なら、本番の
    `rank_capture_by_keyword` と `rank_captures_by_hybrid` をそのまま使う。評価が、本番の
    関数を測る性質を保つため。factory があるときは、keyword の順位をその ranker から
    取り、hybrid は、その順位と本番の `rank_captures_by_semantic` の順位を、本番と同じ
    `fuse_rankings_by_rrf` で合わせる。semantic は、factory の影響を受けない。

    factory は、全文書の embedding を作った後に、1 回だけ開く。質問ごとに開くと、
    pgroonga は、そのたびに使い捨てのデータベースと索引を作り直し、遅くなるうえ、
    latency も、検索ではなく準備の時間になってしまうため。途中で例外が出ても、run が終わる
    ときに閉じる。開く時間は、latency に入れない。

    latency は、mode ごとの検索の前後で、clock を 2 回だけ読んで測る。文書の embedding の
    時間は入れない。検索のたびにかかるものではないため。disputed の質問も含めた全部で、
    p50 と p95 を数える。速さは、正解かどうかに関係ないため。

    disputed の質問は、指標と tag の集計から外し、順位の記録には残す。何も見つからない
    質問は、飛ばさず 0 点として平均に入れる。飛ばすと、見つからないことが評価に現れない。

    metrics の構造:
        documents: corpus の件数。
        queries: 指標に入れた質問の数。disputed を除く。
        disputed: 外した質問の数。
        dimensions: embedding の次元数。corpus が空なら None。
        keyword、semantic、hybrid: それぞれ次の項目を持つ dict。
            recall_at_5、recall_at_10、mrr、ndcg_at_5: 質問ごとの値の平均。指標に入れる
                質問が無ければ None。
            latency_p50_ms、latency_p95_ms: 結果が無ければ None。
            by_tag: tag から `{"recall_at_5", "queries"}` への dict。名前の順。

    Args:
        corpus: 検索される文書。
        queries: 質問と正解。disputed の質問を含んでよい。
        embedder: 文書と質問を embedding にする。
        clock: 秒を返す時計。テストで、時間を決めて測れるように、差し替えられる。
        rrf_k: hybrid の RRF の定数。keyword と semantic の測定には影響しない。
        keyword_weight: hybrid の keyword の重み。keyword と semantic の測定には影響しない。
        keyword_ranker_factory: keyword の順位を付ける ranker を、文書から作って渡す factory。
            None なら、本番の関数を使う。pgroonga や sudachi など、比べる方式を渡すときに
            使う。

    Returns:
        質問と mode ごとの順位と、指標。

    Raises:
        EmbeddingProviderError: 文書か質問の embedding を作れなかったとき。run を止める。
            一部の質問だけで計算した指標が、全体の結果のように残るのを避けるため。
        Exception: `keyword_ranker_factory` を開くときや、その ranker の検索で出た例外は、
            そのまま伝わる。接続できない、pgroonga が入っていないなど。開いたものは、閉じてから
            伝わる。
    """

    documents, doc_id_by_capture_id = await _embed_corpus(corpus, embedder)
    results: list[QueryResult] = []

    cm = (
        keyword_ranker_factory(documents)
        if keyword_ranker_factory is not None
        else nullcontext(None)
    )
    async with cm as keyword_ranker:
        for query in queries:
            for mode in CAPTURE_SEARCH_MODES:
                started = clock()
                ranked = await _rank(
                    mode,
                    documents,
                    query.query,
                    embedder,
                    rrf_k=rrf_k,
                    keyword_weight=keyword_weight,
                    keyword_ranker=keyword_ranker,
                )
                latency_ms = (clock() - started) * 1000
                results.append(
                    QueryResult(
                        query_id=query.query_id,
                        mode=mode,
                        ranked_doc_ids=tuple(doc_id_by_capture_id[i] for i in ranked),
                        latency_ms=latency_ms,
                    )
                )
    return SearchRunResult(
        results=tuple(results), metrics=_summarize(len(documents), queries, results)
    )


async def _embed_corpus(
    corpus: Sequence[SearchDocumentCase], embedder: TextEmbedder
) -> tuple[list[SearchDocument], dict[UUID, str]]:
    """全文書を 1 件ずつ embedding にし、順位付けの関数に渡せる形にする。

    capture_id は、doc_id から決まる UUID(`uuid5`)にする。run のたびに同じ ID になり、
    同点のときの並び(capture_id の昇順)を、再現できるため。並びは、doc_id の順ではなく、
    UUID の順になる。決まった順だが、意味のある順ではない。

    結果は doc_id で記録し、内部の UUID は外に出さない。そのため、UUID から doc_id へ
    戻す対応も返す。

    Args:
        corpus: 検索される文書。
        embedder: 文書を embedding にする。

    Returns:
        検索の対象の文書と、capture_id から doc_id への対応。

    Raises:
        EmbeddingProviderError: embedding を作れなかったとき。
    """

    documents: list[SearchDocument] = []
    doc_id_by_capture_id: dict[UUID, str] = {}
    for case in corpus:
        capture_id = uuid5(NAMESPACE_URL, case.doc_id)
        embedding = await embedder.embed_text(case.text)
        documents.append(
            SearchDocument(
                capture_id=capture_id,
                user_id=EVAL_USER_ID,
                status=CAPTURE_STATUS_COMPLETED,
                text=case.text,
                embedding=embedding,
            )
        )
        doc_id_by_capture_id[capture_id] = case.doc_id
    return documents, doc_id_by_capture_id


async def _rank(
    mode: str,
    documents: Sequence[SearchDocument],
    query: str,
    embedder: TextEmbedder,
    *,
    rrf_k: int,
    keyword_weight: float,
    keyword_ranker: KeywordRanker | None,
) -> list[UUID]:
    """1 つの mode で質問を検索し、capture_id を順位の高い順に返す。

    本番の `search_captures` と同じ関数を呼ぶ。`CAPTURE_SEARCH_MODES` に無い mode は、黙って
    keyword などに落とさず、例外にする。綴りの間違いが、別の mode の結果として、
    レポートに残るのを避けるため。

    `keyword_ranker` があるときだけ、keyword の順位をその ranker から取る。hybrid も、本番の
    `rank_captures_by_hybrid` は中で `tokenize_text` の keyword を使うので呼べない。
    ranker の順位と semantic の順位を、`fuse_rankings_by_rrf` で合わせる。None のときは、
    本番の関数をそのまま呼ぶ。

    Args:
        mode: 検索の mode。
        documents: 検索の対象の文書。
        query: 検索語。
        embedder: 質問を embedding にする。semantic と hybrid が使う。
        rrf_k: hybrid の RRF の定数。
        keyword_weight: hybrid の keyword の重み。
        keyword_ranker: keyword の順位を付ける関数。None なら、本番の関数を使う。
            開いて閉じるのは `run_search` で、ここでは開かない。

    Returns:
        capture_id。順位の高い順。

    Raises:
        ValueError: mode が `CAPTURE_SEARCH_MODES` に無いとき。
        EmbeddingProviderError: 質問の embedding を作れなかったとき(semantic と hybrid)。
    """

    if mode == CAPTURE_SEARCH_MODE_KEYWORD:
        if keyword_ranker is not None:
            return await keyword_ranker(query)
        return rank_capture_by_keyword(documents, user_id=EVAL_USER_ID, query=query)

    query_embedding = await embedder.embed_text(query)
    if mode == CAPTURE_SEARCH_MODE_SEMANTIC:
        return rank_captures_by_semantic(
            documents, user_id=EVAL_USER_ID, query_embedding=query_embedding
        )
    if mode == CAPTURE_SEARCH_MODE_HYBRID:
        if keyword_ranker is not None:
            keyword = await keyword_ranker(query)
            semantic = rank_captures_by_semantic(
                documents, user_id=EVAL_USER_ID, query_embedding=query_embedding
            )
            return fuse_rankings_by_rrf(
                keyword, semantic, rrf_k=rrf_k, keyword_weight=keyword_weight
            )
        return rank_captures_by_hybrid(
            documents,
            user_id=EVAL_USER_ID,
            query=query,
            query_embedding=query_embedding,
            rrf_k=rrf_k,
            keyword_weight=keyword_weight,
        )
    raise ValueError(f"unknown search mode: {mode!r}")


def _summarize(
    document_count: int,
    queries: Sequence[SearchQueryCase],
    results: Sequence[QueryResult],
) -> dict[str, object]:
    """結果から、レポートに書く指標を作る。構造は `run_search` の docstring にある。

    指標は、mode のどれでも、同じ質問の集まりで数える。mode によって対象の質問が
    違うと、数字を比べられないため。disputed の質問は、指標と tag の集計から外す。
    正解に迷いがあり、検索の質と、正解の誤りを区別できないため。順位の記録(`results`)
    には残る。

    Args:
        document_count: 検索の対象にした文書の件数
        queries: 質問と正解。disputed を含む。
        results: 質問ごと、mode ごとの結果。

    Returns:
        `documents`、`queries`、`disputed` と、mode ごとの指標の dict。
    """

    scored = [q for q in queries if DISPUTED_TAG not in q.tags]
    queries_by_id = {q.query_id: q for q in queries}

    metrics: dict[str, object] = {
        "documents": document_count,
        "queries": len(scored),
        "disputed": len(queries) - len(scored),
    }
    for mode in CAPTURE_SEARCH_MODES:
        mode_results = [r for r in results if r.mode == mode]
        metrics[mode] = _mode_metrics(mode_results, queries_by_id)
    return metrics


def _mode_metrics(
    results: Sequence[QueryResult], queries_by_id: Mapping[str, SearchQueryCase]
) -> dict[str, object]:
    """1 つの mode の、Recall、MRR、nDCG、latency、tag ごとの Recall を返す。

    Recall、MRR、nDCG は、disputed を除いた質問の平均。latency は、disputed も含めた
    全部の結果で数える。速さは、正解かどうかに関係ないため。

    何も見つからなかった質問も、0 点として平均に入れる。飛ばすと、見つからないことが
    評価に現れない。指標に入れる質問が無いときは、平均を None にする。0 にすると、
    「全部外した」と区別できなくなるため。

    Args:
        results: 1 つの mode の結果。質問の順。
        queries_by_id: query_id から質問への対応。正解と tag を引く。

    Returns:
        `recall_at_5`、`recall_at_10`、`mrr`、`ndcg_at_5`、`latency_p50_ms`、
        `latency_p95_ms`、`by_tag` の dict。

        by_tag は tag から `{"recall_at_5", "queries"}` への dict。
    """

    scored_results = [r for r in results if DISPUTED_TAG not in queries_by_id[r.query_id].tags]

    recall_5: list[float] = []
    recall_10: list[float] = []
    rr: list[float] = []
    ndcg: list[float] = []
    for result in scored_results:
        relevant = queries_by_id[result.query_id].relevant_doc_ids
        recall_5.append(recall_at_k(result.ranked_doc_ids, relevant, 5))
        recall_10.append(recall_at_k(result.ranked_doc_ids, relevant, 10))
        rr.append(reciprocal_rank(result.ranked_doc_ids, relevant))
        ndcg.append(ndcg_at_k(result.ranked_doc_ids, relevant, 5))
    latencies = [result.latency_ms for result in results]
    return {
        "recall_at_5": mean(recall_5),
        "recall_at_10": mean(recall_10),
        "mrr": mean(rr),
        "ndcg_at_5": mean(ndcg),
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
        "by_tag": _recall_by_tag(scored_results, queries_by_id),
    }


def _recall_by_tag(
    scored: Sequence[QueryResult], queries_by_id: Mapping[str, SearchQueryCase]
) -> dict[str, dict[str, object]]:
    """tag ごとの Recall@5 と、その tag の質問の数を返す。

    質問が持つ tag のすべてに数える。tag は名前の順に並べる。件数の少ない tag は、
    1 問で値が大きく動くので、質問の数も残す。

    Args:
        scored: 指標に入れる結果(disputed を除く)。
        queries_by_id: query_id から質問への対応。

    Returns:
        tag から `{"recall_at_5", "queries"}` への dict。
    """

    recalls_by_tag: dict[str, list[float]] = {}
    for result in scored:
        query = queries_by_id[result.query_id]
        recall = recall_at_k(result.ranked_doc_ids, query.relevant_doc_ids, 5)
        for tag in query.tags:
            recalls_by_tag.setdefault(tag, []).append(recall)
    return {
        tag: {"recall_at_5": mean(values), "queries": len(values)}
        for tag, values in sorted(recalls_by_tag.items())
    }
