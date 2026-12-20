"""Capture の検索の順位付け。キーワード、意味、その 2 つを合わせた hybrid の 3 つ。

DB にも HTTP にも依存しない、純粋な関数だけを置く。評価の道具(`misura.evals`)も、本番の
検索と同じこの関数を呼ぶ方針にしている。評価のために別の実装を作ると、測った結果が、
本番の検索の結果と食い違うため。
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from math import log
from uuid import UUID

import numpy as np

from misura.ai.embedding import Embedding, TextEmbedder
from misura.ai.tokens import tokenize_text
from misura.modules.captures.constants import (
    CAPTURE_STATUS_COMPLETED,
)

# RRF の定数。大きいほど、上位と下位の点の差が小さくなる。60 は一般に使われる値で、
# この規模の検索では調整しない
_RRF_K = 60

# 本文か検索語を、語の列に分ける関数。キーワード検索の語の分け方を、差し替えるための型
Tokenizer = Callable[[str], list[str]]


@dataclass(frozen=True, slots=True)
class SearchDocument:
    """検索の対象になる 1 件の Capture。順位付けに要る項目だけを集めたもの。

    repository の行をそのまま渡さず、この形にする。順位付けを DB から切り離し、テストや
    評価で、DB 無しに作れるようにするため。

    Attributes:
        capture_id: Capture の ID。結果は、この ID の並びで返す。
        user_id: 所有者。他人の行を結果に混ぜないための絞り込みに使う。
        status: 処理の状態。完了した行だけが、検索の対象になる。
        text: 本文。キーワード検索が、語に分けて数える。
        embedding: 本文の embedding。作る job が終わっていない、または失敗した行は None。
            None の行は、意味検索の対象にならない。
    """

    capture_id: UUID
    user_id: UUID
    status: str
    text: str
    embedding: Embedding | None = None


async def rank_captures_by_hybrid(
    documents: Sequence[SearchDocument],
    *,
    user_id: UUID,
    query: str,
    embedder: TextEmbedder,
    rrf_k: int = _RRF_K,
    keyword_weight: float = 1.0,
    keyword_ranking: Sequence[UUID] | None = None,
) -> list[UUID]:
    """キーワード検索と意味検索の結果を、RRF でまとめて、1 つの順位にする。

    2 つの検索は、`rank_capture_by_keyword` と `rank_captures_by_semantic` に任せ、
    順位のまとめ方は、`fuse_rankings_by_rrf` に任せる。点の足し方、重み、同点の決め方は、
    そちらを見る。評価の道具が、別の方式のキーワード検索の順位を、本番と同じ合わせ方で
    まとめられるように、まとめる部分だけを、別の関数にしている。

    keyword の順位は、`keyword_ranking` で、外から渡せる。保存した語で求めた順位(`stored_terms`)
    を、呼び出し側が先に求めて渡すため。渡されたときは、`rank_capture_by_keyword` を呼ばず、
    その順位をそのまま使う。渡さなければ、`documents` から求める(`scan`)。`scan` を外すとき、
    keyword の取得は、この関数から外し、呼び出し側が `fuse_rankings_by_rrf` に渡す形にする。

    他人の行、完了していない行、類似度が 0 の行の除外は、2 つの検索に任せる。embedding
    が無い行は意味検索に出ないが、語が重なればキーワードで残る。件数の上限は、ここでは
    決めない。呼び出し側が先頭から切る。

    Args:
        documents: 検索の対象にする行。所有者と状態の絞り込みは、2 つの検索が行う。意味検索は、
            `keyword_ranking` を渡したときも、この行の embedding を使う。
        user_id: 検索する利用者。この利用者の行だけを対象にする。
        query: 検索語。
        embedder: 検索語を embedding にする。呼ぶのは 1 回だけ。
        rrf_k: RRF の定数。1 以上。大きいほど、上位と下位の点の差が小さくなる。
        keyword_weight: キーワード検索の点にかける重み。0 以上。
        keyword_ranking: 呼び出し側が求めた keyword の順位(点の高い順の capture_id)。渡すと、
            keyword は、`documents` から求めない。所有者と状態の絞り込みは、呼び出し側が済ませて
            おく。渡さなければ None で、`documents` から求める。空のリストは「当たる記録が無い」
            を表し、`None` とは区別する。

    Returns:
        点の高い順の capture_id。どちらの検索にも出なければ空のリスト。

    Raises:
        ValueError: `rrf_k` が 1 未満、または `keyword_weight` が負のとき。
            `fuse_rankings_by_rrf` が判定するので、検索語の embedding を作ったあとになる。
        EmbeddingProviderError: 検索語の embedding を作れなかったとき。意味検索と同じく、
            キーワードだけに切り替えず、そのまま上げる。
    """

    keyword = (
        keyword_ranking
        if keyword_ranking is not None
        else rank_capture_by_keyword(documents, user_id=user_id, query=query)
    )
    semantic = await rank_captures_by_semantic(
        documents, user_id=user_id, query=query, embedder=embedder
    )
    return fuse_rankings_by_rrf(keyword, semantic, rrf_k=rrf_k, keyword_weight=keyword_weight)


def rank_capture_by_keyword(
    documents: Sequence[SearchDocument],
    *,
    user_id: UUID,
    query: str,
    tokenize: Tokenizer = tokenize_text,
) -> list[UUID]:
    """本文の語の重なりで、完了した自分の Capture を、TF-IDF の点が高い順に並べる。

    語は、既定では `tokenize_text` で、ひらがな、カタカナ、漢字、数字の連なりに分ける。
    形態素解析はしないので、「牛乳を買う」は「牛乳」「を」「買」「う」になる。同義語(ミルクと
    牛乳)は一致しない。それを補うのが意味検索。

    語の分け方は、`tokenize` で差し替えられる。評価の道具が、別の分け方を、同じ点の付け方
    (TF-IDF)で比べるため。本文と質問の両方を、同じ関数で分ける。本番は、既定のままにする。

    点は、質問の語ごとに「その語が本文に出る回数 x idf」を足したもの。idf は、多くの
    本文に出る語ほど小さくなる。助詞のようにありふれた語が、順位を決めてしまわない
    ようにするため。

    idf を数える対象は、本人の完了した行だけにする。他人の行を含めると、他人が記録を
    増やしただけで、自分の結果の順位が変わってしまうため。

    点が 0 の行(質問の語を 1 つも含まない行)は返さない。点が同じ行は capture_id の
    昇順に並べる。結果が、実行のたびに変わらないようにするため。

    Args:
        documents: 検索の対象にする行。所有者と状態の絞り込みは、ここで行う。
        user_id: 検索する利用者。
        query: 検索語。語に分けられないとき(記号だけなど)は、空のリストを返す。
        tokenize: 本文と検索語を、語に分ける関数。既定は `tokenize_text`。

    Returns:
        点の高い順の capture_id。
    """

    query_terms = tokenize(query)
    if not query_terms:
        return []

    candidates = [
        (document.capture_id, tokenize(document.text))
        for document in documents
        if document.user_id == user_id and document.status == CAPTURE_STATUS_COMPLETED
    ]
    corpus: list[list[str]] = [terms for _, terms in candidates]
    document_frequency_by_term = {
        term: _document_frequency(term, corpus) for term in set(query_terms)
    }
    scored = [
        (
            capture_id,
            _tf_idf_score(
                query_terms,
                document_terms,
                corpus_size=len(corpus),
                document_frequency_by_term=document_frequency_by_term,
            ),
        )
        for capture_id, document_terms in candidates
    ]
    scored.sort(key=lambda item: (-item[1], item[0]))

    return [capture_id for capture_id, score in scored if score > 0]


async def rank_captures_by_semantic(
    documents: Sequence[SearchDocument], *, user_id: UUID, query: str, embedder: TextEmbedder
) -> list[UUID]:
    """検索語と意味が近い、完了した自分の Capture を、コサイン類似度が高い順に並べる。

    検索語だけを、`embedder` で 1 回 embedding にする。本文の embedding は、保存済みの
    ものを使い、作り直さない。検索のたびに全部の本文を embedding にすると、遅く、API の
    費用もかかるため。

    次の行は、対象にしない。embedding が無い行(まだ作っていない、または失敗した行。語が
    重なれば、キーワード検索で見つかる)。embedding の version が検索語と違う行(モデルや
    次元が違うベクトルは、比べても意味がないため)。

    類似度が 0 以下の行は返さない。近くない行まで並べると、関係のない記録が、結果の末尾に
    混ざるため。類似度が同じ行は capture_id の昇順に並べる。結果が、実行のたびに変わらない
    ようにするため。

    Args:
        documents: 検索の対象にする行。所有者と状態の絞り込みは、ここで行う。
        user_id: 検索する利用者。
        query: 検索語。
        embedder: 検索語を embedding にする。呼ぶのは 1 回だけ。

    Returns:
        類似度の高い順の capture_id。

    Raises:
        EmbeddingProviderError: 検索語の embedding を作れなかったとき。
    """

    embed_query = await embedder.embed_text(query)

    candidates = [
        document
        for document in documents
        if document.user_id == user_id and document.status == CAPTURE_STATUS_COMPLETED
    ]
    cosine_similarities = [
        (
            candidate.capture_id,
            _cosine_similarity(list(embed_query.vector), list(candidate.embedding.vector)),
        )
        for candidate in candidates
        if candidate.embedding is not None and candidate.embedding.version == embed_query.version
    ]
    cosine_similarities.sort(key=lambda item: (-item[1], item[0]))

    return [
        capture_id for capture_id, cosine_similarity in cosine_similarities if cosine_similarity > 0
    ]


def fuse_rankings_by_rrf(
    keyword: Sequence[UUID],
    semantic: Sequence[UUID],
    *,
    rrf_k: int = _RRF_K,
    keyword_weight: float = 1.0,
) -> list[UUID]:
    """キーワード検索と意味検索の順位を、Reciprocal Rank Fusion (RRF) で 1 つにまとめる。

    2 つの検索の点は、単位が違う。TF-IDF の点は上限が無く、コサイン類似度は 0 から 1 で、
    足したり比べたりできない。そのため点は使わず、各検索での順位だけを使う。
    文書 d の点は、d が出た検索ごとに `重み / (rrf_k + 順位)` を足したもの。順位は 1 始まりで、
    出なかった検索の分は足さない。重みは、キーワード検索が `keyword_weight`、意味検索が 1。

    片方にだけ出た文書も、結果に残る。両方に出た文書は、2 つの点を足すので上に来る。

    重みは、固有名詞を拾うキーワード検索を残しつつ、言い換えの質問で、意味検索の上位の
    文書を、キーワードだけに出た文書が押し下げすぎないようにするために足した。
    `keyword_weight` が 0 のときは、キーワードの分を足さない。キーワードだけに出た文書は、
    点が 0 なので、結果に出ない。

    点が同じ文書は、capture_id の昇順に並べる。入力の順や実行のたびに、結果が変わらない
    ようにするため。

    順位は、呼び出し側が、検索の方式ごとに決めて渡す。このため、本番の hybrid と、評価の
    道具(別の語の分け方や、DB の検索の順位)が、同じ合わせ方を使える。

    Args:
        keyword: キーワード検索の結果。順位の高い順の capture_id。
        semantic: 意味検索の結果。順位の高い順の capture_id。
        rrf_k: RRF の定数。1 以上。大きいほど、上位と下位の点の差が小さくなる。
        keyword_weight: キーワード検索の点にかける重み。0 以上。

    Returns:
        点の高い順の capture_id。どちらにも出なければ空のリスト。

    Raises:
        ValueError: `rrf_k` が 1 未満、または `keyword_weight` が負のとき。
    """

    if rrf_k < 1:
        raise ValueError("rrf_k must be at least 1")
    if keyword_weight < 0:
        raise ValueError("keyword_weight must not be negative")
    scores: dict[UUID, float] = {}
    for ranked, weight in ((keyword, keyword_weight), (semantic, 1.0)):
        if weight == 0:
            continue
        for rank, capture_id in enumerate(ranked, start=1):
            scores[capture_id] = scores.get(capture_id, 0.0) + weight / (rrf_k + rank)
    return [
        capture_id for capture_id, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    ]


def _tf_idf_score(
    query_terms: list[str],
    document_terms: list[str],
    *,
    corpus_size: int,
    document_frequency_by_term: dict[str, int],
) -> float:
    """1 つの本文の、質問に対する TF-IDF の点を返す。

    点は、質問の語ごとの「tf x idf」の合計。tf は、その語が本文に出る回数。idf は、
    `log((1 + corpus_size) / (1 + その語を含む本文の数)) + 1`。末尾の `+ 1` は、全部の本文に
    出る語でも、idf が 0 にならないようにするため。

    「その語を含む本文の数」は、呼び出し側が、検索ごとに、語ごとに 1 回だけ数えて渡す。
    この関数の中で、本文ごとに数え直すと、全記録を走査する回数が、本文の数だけ増えて、
    記録の件数の 2 乗の時間がかかるため。

    質問に同じ語が 2 回あるときは、その語の点が、2 回足される。

    Args:
        query_terms: 質問を語に分けたもの。
        document_terms: この本文を語に分けたもの。
        corpus_size: idf を数える対象の数。本人の完了した行の件数。
        document_frequency_by_term: 質問の語ごとの、その語を含む本文の数。
            `query_terms` の語を、すべて含むこと。

    Returns:
        点。本文が空、または質問の語を 1 つも含まないときは 0。

    Raises:
        KeyError: `document_frequency_by_term` に、質問の語が無いとき。
    """

    if not document_terms:
        return 0.0

    tf_by_term: dict[str, float] = {term: _term_count(term, document_terms) for term in query_terms}
    score = 0.0
    for term in query_terms:
        idf = log((1 + corpus_size) / (1 + document_frequency_by_term[term])) + 1
        score += tf_by_term[term] * idf

    return score


def _term_count(term: str, document_terms: list[str]) -> int:
    """本文の語の中に、`term` が何回出るかを返す。TF-IDF の tf。"""

    return document_terms.count(term)


def _document_frequency(term: str, corpus: list[list[str]]) -> int:
    """`term` を含む本文の数を返す。TF-IDF の idf の分母。

    同じ本文に何回出ても 1 と数える。「何回出るか」は tf が見ていて、idf は「どれだけ
    多くの本文に出るか」だけを見るため。
    """

    return sum(term in document_terms for document_terms in corpus)


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    """2 つのベクトルのコサイン類似度を返す。向きが同じなら 1、直交なら 0、逆なら -1。

    長さで割るので、ベクトルの長さは結果に影響しない。embedding は、長さではなく向きに
    意味があるため。

    どちらかが零ベクトルのときは 0 を返す。向きが決まらず、似ているとは言えないため。
    0 で割って nan にすると、`sort` に入ったとき、nan は大小を比べられないので、他の行の
    並び順まで崩れる。provider の embedding では起きないが、fake の embedder は、語を
    含まない文(記号だけなど)で零ベクトルを返す。

    Args:
        a: 1 つ目のベクトル。
        b: 2 つ目のベクトル。a と同じ次元。

    Returns:
        コサイン類似度。零ベクトルがあるときは 0。
    """

    a_arr, b_arr = np.array(a), np.array(b)
    norm = np.linalg.norm(a_arr) * np.linalg.norm(b_arr)
    if norm == 0:
        return 0.0
    return float(np.dot(a_arr, b_arr) / norm)
