"""keyword 検索の方式(A、C、D)の、1 回の検索にかかる時間を、疑似データで測る。

基準は `docs/architecture/36-keyword-search-evaluation-criteria.md` の基準 5。測り方もそこに
従う。5,000 件と 20,000 件の疑似文書で、質問 10 本を、1 本ずつ繰り返し測り、p50 と p95 を出す。

実行は、設定(`.env.local`)を読むため、`apps/api` で行う。

`stored_terms`(D2)の実測は、設定の `MISURA_DATABASE_URL` のデータベースに、評価用の利用者
(`EVAL_USER_ID`)と、その文書と語を実際に入れて測る。測る前と後に、その利用者を消す
(関連する行は cascade で消える)。ローカルの開発用のデータベースで実行する。

    cd apps/api
    uv run python ../../scripts/measure_keyword_latency.py --output <markdown のパス>

`--corpus` と `--queries` で、元にする評価データを選ぶ。`--min-length` を付けると、その文字数以上の
文書だけを、疑似文書の元にする(長文の測定は、v4 と `--min-length 60`)。
"""

import argparse
import asyncio
import hashlib
import random
import time
from collections import Counter, defaultdict
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from math import log
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from misura.core.config import get_settings
from misura.db.engine import dispose_engine, get_engine
from misura.evals.constants import EVAL_USER_ID
from misura.evals.datasets import load_search_dataset
from misura.evals.keyword_latency import (
    P95_LIMIT_MS,
    Ranker,
    find_ranking_mismatches,
    is_within_p95_limit,
)
from misura.evals.keyword_methods import open_pgroonga_keyword_ranker, tokenize_sudachi
from misura.evals.metrics import percentile
from misura.modules.captures.constants import (
    CAPTURE_STATUS_COMPLETED,
    CAPTURE_TERMS_TOKENIZER_VERSION,
)
from misura.modules.captures.models import (
    CaptureModel,
    CaptureTermModel,
    CaptureTermSetModel,
)
from misura.modules.captures.repository import CaptureRepository
from misura.modules.captures.search import (
    SearchDocument,
    rank_capture_by_keyword,
    tokenize_text,
)
from misura.modules.captures.search_terms import count_terms, rank_by_stored_terms
from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CORPUS = REPO_ROOT / "docs/ai/evals/capture-search-corpus-v3.jsonl"
DEFAULT_QUERIES = REPO_ROOT / "docs/ai/evals/capture-search-queries-v3.jsonl"

DOCUMENT_COUNTS = (5_000, 20_000)
QUERY_COUNT = 10
REPEATS_PER_QUERY = 5
SEED = 20261215
# 1 回の INSERT に入れる行数。多すぎると、1 つの文のパラメーターの上限を超える
INSERT_CHUNK_SIZE = 2_000
# `captures.raw_text` の上限(DB の制約)
RAW_TEXT_MAX_LENGTH = 2_000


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


def scan_db_ranker(repository: CaptureRepository, user_id: UUID) -> Ranker:
    """今の `scan` を、DB から本文を読むところから測る ranker を作る(本番と同じ経路)。

    検索のたびに `list_search_documents` で、完了した全行の本文を読み、`rank_capture_by_keyword`
    で、本文を語に分けて点を付ける。DB の往復と、行を読む時間を含む。
    """

    async def rank(query: str) -> list[UUID]:
        documents = await repository.list_search_documents(user_id)
        return rank_capture_by_keyword(documents, user_id=user_id, query=query)

    return rank


def stored_terms_db_ranker(repository: CaptureRepository, user_id: UUID) -> Ranker:
    """DB の `capture_terms` を引いて点を付ける ranker を作る(`stored_terms` の実測)。

    `CaptureService._rank_by_stored_terms` と同じ流れ。質問を sudachi で語に分け、その語を
    含む行と出現回数、完了した記録の数を DB から引き、`rank_by_stored_terms` で点を付ける。
    本文は読まない。

    Args:
        repository: 評価用の利用者の行を読む repository。
        user_id: 評価用の利用者。

    Returns:
        質問から、点の高い順の capture_id を返す関数。
    """

    async def rank(query: str) -> list[UUID]:
        terms = tokenize_sudachi(query)
        if not terms:
            return []
        postings = await repository.find_term_postings(
            user_id, terms=list(dict.fromkeys(terms))
        )
        corpus_size = await repository.count_term_documents(user_id)
        return rank_by_stored_terms(terms, postings=postings, corpus_size=corpus_size)

    return rank


@asynccontextmanager
async def stored_corpus(
    documents: Sequence[SearchDocument],
) -> AsyncIterator[AsyncSession]:
    """評価用の利用者と文書、語を、実際の DB に入れ、使い終わったら消す。

    測る前に、前回の残りを消してから入れる。使い終わったら、正常でも例外でも、利用者を消す。
    `captures` と語の表の行は、利用者に紐づくので、cascade で一緒に消える。文書と語は、
    本番の保存と同じ形(`captures` の完了した行、`capture_term_sets`、`capture_terms`)で入れる。
    速さのため、1 件ずつ `save_capture_terms` を呼ばず、まとめて INSERT する。

    入れたあと、`ANALYZE` を実行する。実行しないと、統計が古く、索引が使われず、測定が
    不当に遅くなる。

    Args:
        documents: 入れる文書。`user_id` は `EVAL_USER_ID`、`status` は完了であること。

    Yields:
        文書と語を入れた、評価用の利用者の行を読める session。

    Raises:
        ValueError: 本文が `captures.raw_text` の上限を超える文書があるとき。
    """

    too_long = [d for d in documents if len(d.text) > RAW_TEXT_MAX_LENGTH]
    if too_long:
        raise ValueError(
            f"{len(too_long)} documents are longer than {RAW_TEXT_MAX_LENGTH}"
        )

    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    try:
        async with factory() as session:
            await _remove_eval_user(session)
            try:
                await _insert_corpus(session, documents)
                yield session
            finally:
                await session.rollback()
                await _remove_eval_user(session)
    finally:
        await dispose_engine()


async def _remove_eval_user(session: AsyncSession) -> None:
    """評価用の利用者を消す。`captures` と語の表の行も、cascade で消える。"""

    await session.execute(
        text("delete from auth.users where id = :id"), {"id": EVAL_USER_ID}
    )
    await session.commit()


async def _insert_corpus(
    session: AsyncSession, documents: Sequence[SearchDocument]
) -> None:
    """評価用の利用者、`captures`、`capture_term_sets`、`capture_terms` に行を入れる。"""

    await session.execute(
        text("insert into auth.users (id) values (:id)"), {"id": EVAL_USER_ID}
    )

    terms_by_text = {
        body: count_terms(body, tokenize_sudachi)
        for body in {document.text for document in documents}
    }
    captures = []
    term_sets = []
    terms = []
    for index, document in enumerate(documents):
        captures.append(
            {
                "id": document.capture_id,
                "user_id": EVAL_USER_ID,
                "raw_text": document.text,
                "status": CAPTURE_STATUS_COMPLETED,
                "idempotency_key": f"synthetic-{index:08d}",
                "request_hash": "0" * 64,
            }
        )
        term_sets.append(
            {
                "capture_id": document.capture_id,
                "user_id": EVAL_USER_ID,
                "content_hash": hashlib.sha256(document.text.encode()).hexdigest(),
                "tokenizer_version": CAPTURE_TERMS_TOKENIZER_VERSION,
            }
        )
        terms.extend(
            {
                "capture_id": document.capture_id,
                "user_id": EVAL_USER_ID,
                "term": term,
                "term_count": term_count,
            }
            for term, term_count in terms_by_text[document.text].items()
        )

    # 外部キーの順(captures、語の表、語)に入れる
    for model, rows in (
        (CaptureModel, captures),
        (CaptureTermSetModel, term_sets),
        (CaptureTermModel, terms),
    ):
        for start in range(0, len(rows), INSERT_CHUNK_SIZE):
            await session.execute(
                insert(model), rows[start : start + INSERT_CHUNK_SIZE]
            )
    await session.commit()

    for table in ("app.captures", "app.capture_term_sets", "app.capture_terms"):
        await session.execute(text(f"analyze {table}"))
    await session.commit()
    print(f"  inserted {len(captures)} captures and {len(terms)} terms", flush=True)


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

        async with stored_corpus(documents) as session:
            repository = CaptureRepository(session)
            db_rankers = (
                ("A scan (DB)", scan_db_ranker(repository, EVAL_USER_ID)),
                (
                    "D2 stored_terms (DB)",
                    stored_terms_db_ranker(repository, EVAL_USER_ID),
                ),
            )

            # DB の `stored_terms` の順位が、D の分け方の `rank_capture_by_keyword` と同じことを
            # 確かめる。違えば、別の処理の時間を測ってしまうので、測らずに止める
            mismatches = await find_ranking_mismatches(
                queries,
                reference=python_ranker(documents, tokenize_sudachi),
                candidate=db_rankers[1][1],
            )
            if mismatches:
                raise SystemExit(f"stored_terms の順位が一致しない質問: {mismatches}")

            for method, ranker in db_rankers:
                # 接続と文の準備の時間は、測る時間に入れない。先に 1 回、呼んでおく
                await ranker(queries[0])
                samples = await measure(ranker, queries)
                rows.append(_row(method, count, samples))
                print(rows[-1], flush=True)

        started = time.perf_counter()
        async with open_pgroonga_keyword_ranker(database_url, documents) as ranker:
            index_seconds[count] = time.perf_counter() - started
            samples = await measure(ranker, queries)
        rows.append(_row("C (pgroonga)", count, samples))
        print(rows[-1], flush=True)

    output.write_text(
        _render(rows, index_seconds, queries, corpus_path, queries_path, min_length),
        encoding="utf-8",
    )
    print(output)


def _row(
    method: str, count: int, samples: list[float]
) -> tuple[str, int, float, float, str]:
    """方式と件数ごとの p50、p95 と、基準 5 の判定を 1 行にまとめる。"""

    p50 = percentile(samples, 50)
    p95 = percentile(samples, 95)
    assert p50 is not None and p95 is not None
    verdict = (
        "pass" if is_within_p95_limit(document_count=count, p95_ms=p95) else "FAIL"
    )
    return (method, count, p50, p95, verdict)


def _render(
    rows: list[tuple[str, int, float, float, str]],
    index_seconds: dict[int, float],
    queries: Sequence[str],
    corpus_path: Path,
    queries_path: Path,
    min_length: int,
) -> str:
    """測った結果を、Markdown の文書にする。

    元にした評価データは、ファイル名を書く。`--corpus` と `--queries` で選べるので、版を
    固定の文字にすると、実際に使った版と食い違う。
    """

    lines = [
        f"# keyword 検索の性能(疑似データ、{datetime.now().astimezone().date().isoformat()})",
        "",
        "基準 5([36](../../architecture/36-keyword-search-evaluation-criteria.md))の測定。",
        "",
        (
            f"- 疑似文書: `{corpus_path.name}` の文書(本文が {min_length} 字以上)から "
            f"1 から 2 件を選んで連ねたもの(seed {SEED})"
        ),
        (
            f"- 質問: `{queries_path.name}` から {QUERY_COUNT} 本(seed 固定)。1 本ずつ {REPEATS_PER_QUERY} 回、"
            f"合計 {QUERY_COUNT * REPEATS_PER_QUERY} 回の p50 と p95"
        ),
        "- A と D は、全文書を Python で分け直す。D は、辞書の読み込みを除く",
        "- A2 と D2 は、文書の語を測る前に求めて保存した場合(36 の改訂 3)。走査は、保存した語を全文書について",
        "  調べる。転置索引は、質問の語を含む文書だけを計算する。DB から語を読む時間は入らない(下限の見積り)。",
        "  保存した語で点を付けた順位は、今の `rank_capture_by_keyword` と同じことを、測る前に確かめている",
        "- A scan (DB) と D2 stored_terms (DB) は、実際の DB(`captures`、`capture_terms`)を読む。",
        "  DB への往復を含む。5b の受け入れの対象は、D2 stored_terms (DB)。測る前に、順位が、D の",
        "  分け方の `rank_capture_by_keyword` と同じことを、質問すべてで確かめている",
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
