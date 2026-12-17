from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from math import log
from uuid import UUID

from misura.modules.captures.search import Tokenizer


def count_terms(text: str, tokenize: Tokenizer) -> dict[str, int]:
    """本文を語に分け、語ごとの出現回数を数える。

    書き込み時に 1 回だけ呼び、結果を `capture_terms` に保存する。検索のたびに本文を
    分け直さないため。語の分け方は引数で受け取る。本番は `tokenize_sudachi` を渡し、
    テストは軽い関数を渡せる。

    語が 1 つも無い本文(記号だけ、空)は、空の辞書を返す。呼び出し側は、その場合も
    `capture_term_sets` の行を作る。idf の分母 N は、語が無い行も数えるため。

    Args:
        text: 本文。
        tokenize: 本文を語の列に分ける関数。

    Returns:
        語から出現回数への辞書。回数は 1 以上。語が無ければ空。
    """

    return dict(Counter(tokenize(text)))


def rank_by_stored_terms(
    query_terms: Sequence[str],
    *,
    postings: Mapping[str, Mapping[UUID, int]],
    corpus_size: int,
) -> list[UUID]:
    """保存した語から、TF-IDF の点が高い順に、Capture を並べる。

    点の付け方は、`rank_capture_by_keyword` と同じにする。質問の語ごとに「その語が
    本文に出る回数 x idf」を足す。idf は `log((1 + N) / (1 + df)) + 1`。本文を分け直さず、
    DB から引いた転置索引(語から、その語を含む Capture と出現回数)だけで計算する。

    点の計算を SQL にせず Python で行うのは、浮動小数点の丸めの違いで、同点に近い行の
    順が、今の検索と入れ替わらないようにするため。

    N(`corpus_size`)は、利用者の完了した Capture の数で、語が無い Capture も数える。
    今の検索が、そう数えているため。df は、`postings` の語ごとの件数から求める。
    質問に同じ語が複数あるときは、今と同じく、重ねて数える。

    点が 0 の行は返さない。点が同じ行は `capture_id` の昇順に並べる。結果が、実行の
    たびに変わらないようにするため。

    Args:
        query_terms: 質問を、保存時と同じ分け方で分けた語。順序と重複は、そのまま使う。
        postings: 質問の語から、その語を含む Capture の `capture_id` と出現回数への対応。
            他人の行を含めない(呼び出し側が、`user_id` で絞って引く)。質問の語で、
            Capture が無い語は、無くても空でもよい。
        corpus_size: idf の分母 N。

    Returns:
        点の高い順の `capture_id`。質問の語が無いとき、または一致する行が無いときは空。
    """

    if not query_terms:
        return []

    scores: dict[UUID, float] = defaultdict(float)
    for term in query_terms:
        posting = postings.get(term, {})
        idf = log((1 + corpus_size) / (1 + len(posting))) + 1
        for capture_id, count in posting.items():
            scores[capture_id] += count * idf
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return [capture_id for capture_id, score in ranked if score > 0]
