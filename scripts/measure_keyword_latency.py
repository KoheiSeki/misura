"""keyword 検索の方式(A、C、D)の、1 回の検索にかかる時間を、疑似データで測る。

基準は `docs/architecture/36-keyword-search-evaluation-criteria.md` の基準 5。測り方もそこに
従う。5,000 件と 20,000 件の疑似文書で、質問 10 本を、1 本ずつ繰り返し測り、p50 と p95 を出す。

実行は、設定(`.env.local`)を読むため、`apps/api` で行う。

    cd apps/api
    uv run --group eval python ../../scripts/measure_keyword_latency.py --output <markdown のパス>

`--corpus` と `--queries` で、元にする評価データを選ぶ。`--min-length` を付けると、その文字数以上の
文書だけを、疑似文書の元にする(長文の測定は、v4 と `--min-length 60`)。
"""

import argparse
import asyncio
import random
import time
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from math import log
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from misura.core.config import get_settings
from misura.evals.constants import EVAL_USER_ID
from misura.evals.datasets import load_search_dataset
from misura.evals.keyword_methods import open_pgroonga_keyword_ranker, tokenize_sudachi
from misura.evals.metrics import percentile
from misura.modules.captures.constants import CAPTURE_STATUS_COMPLETED
from misura.modules.captures.search import (
    SearchDocument,
    rank_capture_by_keyword,
    tokenize_text,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CORPUS = REPO_ROOT / "docs/ai/evals/capture-search-corpus-v3.jsonl"
DEFAULT_QUERIES = REPO_ROOT / "docs/ai/evals/capture-search-queries-v3.jsonl"

DOCUMENT_COUNTS = (5_000, 20_000)
QUERY_COUNT = 10
REPEATS_PER_QUERY = 5
SEED = 20261215
# 基準 5: 件数ごとの、keyword 検索の p95 の上限(ミリ秒)
P95_LIMIT_MS = {5_000: 100.0, 20_000: 500.0}

Ranker = Callable[[str], Awaitable[list[UUID]]]


def build_documents(
    count: int, texts: Sequence[str], rng: random.Random
) -> list[SearchDocument]:
    """v3 の文書から 1 から 2 件を選んで連ねた、疑似文書を `count` 件作る。

    実在しない文を一から作ると、語の分布が実データと離れる。v3 の本文をそのまま連ねて、
    語の長さと分布を、実際の記録に近づける。同じ文が繰り返し出るので、idf は、実データより
    偏る。方式どうしの比較には、同じ文書を使うので、影響しない。

    Args:
        count: 作る文書の件数。
        texts: 元にする本文。
        rng: 乱数。seed を固定して、毎回同じ文書を作る。

    Returns:
        完了した、評価用の利用者の文書。
    """

    documents = []
    for index in range(count):
        picked = rng.sample(list(texts), k=rng.choice((1, 2)))
        documents.append(
            SearchDocument(
                capture_id=uuid5(NAMESPACE_URL, f"synthetic-{index}"),
                user_id=EVAL_USER_ID,
                status=CAPTURE_STATUS_COMPLETED,
                text="。".join(picked),
                embedding=None,
            )
        )
    return documents


async def measure(ranker: Ranker, queries: Sequence[str]) -> list[float]:
    """質問を 1 本ずつ、`REPEATS_PER_QUERY` 回ずつ測り、ミリ秒の一覧を返す。"""

    samples = []
    for query in queries:
        for _ in range(REPEATS_PER_QUERY):
            started = time.perf_counter()
            await ranker(query)
            samples.append((time.perf_counter() - started) * 1000)
    return samples


def python_ranker(
    documents: Sequence[SearchDocument], tokenize: Callable[[str], list[str]] | None
) -> Ranker:
    """本番の `rank_capture_by_keyword` を、`tokenize` を変えて呼ぶ ranker を作る(A と D)。"""

    async def rank(query: str) -> list[UUID]:
        if tokenize is None:
            return rank_capture_by_keyword(documents, user_id=EVAL_USER_ID, query=query)
        return rank_capture_by_keyword(
            documents, user_id=EVAL_USER_ID, query=query, tokenize=tokenize
        )

    return rank


def stored_terms_rankers(
    documents: Sequence[SearchDocument], tokenize: Callable[[str], list[str]]
) -> tuple[Ranker, Ranker]:
    """文書の語を、測る前に求めて保存した場合の、2 つの ranker を作る(A2 と D2 の見積り)。

    (a) 走査: 保存した語を、全文書について調べ、本番の `rank_capture_by_keyword` で TF-IDF を
    計算する。(b) 転置索引: 語から、その語を含む文書と出現回数を引き、質問の語を含む文書だけを
    計算する。点の付け方は、本番と同じ(`tf x idf`、idf は `log((1 + N) / (1 + df)) + 1`)。
    保存した語を作る時間は、測る時間に入らない(書き込み時に済ませる前提)。DB から語を読む
    時間も入らないので、どちらも下限の見積り。

    Args:
        documents: 検索の対象の文書。
        tokenize: 語に分ける関数。

    Returns:
        (a) 走査の ranker と、(b) 転置索引の ranker。
    """

    terms_by_text = {document.text: tokenize(document.text) for document in documents}

    def stored(text: str) -> list[str]:
        terms = terms_by_text.get(text)
        return terms if terms is not None else tokenize(text)

    scan = python_ranker(documents, stored)

    ids = [document.capture_id for document in documents]
    postings: dict[str, dict[int, int]] = defaultdict(dict)
    for index, document in enumerate(documents):
        for term, count in Counter(terms_by_text[document.text]).items():
            postings[term][index] = count

    async def rank_by_index(query: str) -> list[UUID]:
        query_terms = tokenize(query)
        scores: dict[int, float] = defaultdict(float)
        for term in query_terms:
            posting = postings.get(term, {})
            idf = log((1 + len(documents)) / (1 + len(posting))) + 1
            for index, count in posting.items():
                scores[index] += count * idf
        ranked = sorted(scores.items(), key=lambda item: (-item[1], ids[item[0]]))
        return [ids[index] for index, score in ranked if score > 0]

    return scan, rank_by_index


async def run(
    output: Path, corpus_path: Path, queries_path: Path, min_length: int
) -> None:
    """全方式、全件数を測り、結果の表を書く。"""

    corpus, queries_dataset = load_search_dataset(corpus_path, queries_path)
    rng = random.Random(SEED)
    texts = [case.text for case in corpus.cases if len(case.text) >= min_length]
    queries = [q.query for q in rng.sample(list(queries_dataset.cases), k=QUERY_COUNT)]
    database_url = get_settings().database_url

    # 辞書の読み込みは、測る時間に入れない(基準 36)。先に 1 回、呼んでおく
    tokenize_sudachi("暖機運転")

    rows: list[tuple[str, int, float, float, str]] = []
    index_seconds: dict[int, float] = {}
    for count in DOCUMENT_COUNTS:
        documents = build_documents(count, texts, random.Random(SEED + count))
        mean_terms = sum(len(tokenize_sudachi(d.text)) for d in documents[:500]) / 500
        print(
            f"[{count}] documents ready, about {mean_terms:.1f} sudachi terms per document",
            flush=True,
        )

        a_scan, a_index = stored_terms_rankers(documents, tokenize_text)
        d_scan, d_index = stored_terms_rankers(documents, tokenize_sudachi)

        # 保存した語で点を付けた順位が、今の `rank_capture_by_keyword` と同じことを確かめる。
        # 違えば、見積りが、別の処理の時間を測ってしまう
        for check_query in queries[:3]:
            for tokenize, scan, index in (
                (tokenize_text, a_scan, a_index),
                (tokenize_sudachi, d_scan, d_index),
            ):
                reference = await python_ranker(documents, tokenize)(check_query)
                assert await scan(check_query) == reference, (check_query, "scan")
                assert await index(check_query) == reference, (check_query, "index")

        for method, ranker in (
            ("A (今の作り)", python_ranker(documents, None)),
            ("D (今の作り)", python_ranker(documents, tokenize_sudachi)),
            ("A2 走査", a_scan),
            ("A2 転置索引", a_index),
            ("D2 走査", d_scan),
            ("D2 転置索引", d_index),
        ):
            samples = await measure(ranker, queries)
            rows.append(_row(method, count, samples))
            print(rows[-1], flush=True)

        started = time.perf_counter()
        async with open_pgroonga_keyword_ranker(database_url, documents) as ranker:
            index_seconds[count] = time.perf_counter() - started
            samples = await measure(ranker, queries)
        rows.append(_row("C (pgroonga)", count, samples))
        print(rows[-1], flush=True)

    output.write_text(_render(rows, index_seconds, queries), encoding="utf-8")
    print(output)


def _row(
    method: str, count: int, samples: list[float]
) -> tuple[str, int, float, float, str]:
    """方式と件数ごとの p50、p95 と、基準 5 の判定を 1 行にまとめる。"""

    p50 = percentile(samples, 50)
    p95 = percentile(samples, 95)
    assert p50 is not None and p95 is not None
    verdict = "pass" if p95 <= P95_LIMIT_MS[count] else "FAIL"
    return (method, count, p50, p95, verdict)


def _render(
    rows: list[tuple[str, int, float, float, str]],
    index_seconds: dict[int, float],
    queries: Sequence[str],
) -> str:
    """測った結果を、Markdown の文書にする。"""

    lines = [
        f"# keyword 検索の性能(疑似データ、{datetime.now().astimezone().date().isoformat()})",
        "",
        "基準 5([36](../../architecture/36-keyword-search-evaluation-criteria.md))の測定。",
        "",
        f"- 疑似文書: 評価データの文書から 1 から 2 件を選んで連ねたもの(seed {SEED})",
        (
            f"- 質問: v3 の質問から {QUERY_COUNT} 本(seed 固定)。1 本ずつ {REPEATS_PER_QUERY} 回、"
            f"合計 {QUERY_COUNT * REPEATS_PER_QUERY} 回の p50 と p95"
        ),
        "- A と D は、全文書を Python で分け直す。D は、辞書の読み込みを除く",
        "- A2 と D2 は、文書の語を測る前に求めて保存した場合(36 の改訂 3)。走査は、保存した語を全文書について",
        "  調べる。転置索引は、質問の語を含む文書だけを計算する。DB から語を読む時間は入らない(下限の見積り)。",
        "  保存した語で点を付けた順位は、今の `rank_capture_by_keyword` と同じことを、測る前に確かめている",
        "- C は、DB への往復を含む。索引の作成は、別に記録する",
        "",
        "| 方式 | 件数 | p50 (ms) | p95 (ms) | 上限 p95 (ms) | 基準 5 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for method, count, p50, p95, verdict in rows:
        lines.append(
            f"| {method} | {count} | {p50:.1f} | {p95:.1f} | {P95_LIMIT_MS[count]:.0f} | {verdict} |"
        )
    lines += [
        "",
        "C の索引の作成(文書の投入を含む、検索の前に 1 回)",
        "",
        "| 件数 | 秒 |",
        "| --- | --- |",
        *[f"| {count} | {seconds:.1f} |" for count, seconds in index_seconds.items()],
        "",
        "質問: " + "、".join(queries),
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    """引数を読み、測定を実行する。"""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, required=True, help="結果の Markdown の書き出し先"
    )
    parser.add_argument(
        "--corpus", type=Path, default=DEFAULT_CORPUS, help="元にする文書(JSONL)"
    )
    parser.add_argument(
        "--queries", type=Path, default=DEFAULT_QUERIES, help="質問(JSONL)"
    )
    parser.add_argument(
        "--min-length", type=int, default=0, help="元にする文書の最小の文字数"
    )
    args = parser.parse_args()
    asyncio.run(run(args.output, args.corpus, args.queries, args.min_length))


if __name__ == "__main__":
    main()
