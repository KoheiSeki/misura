from collections.abc import Awaitable, Callable, Sequence
from uuid import UUID

Ranker = Callable[[str], Awaitable[list[UUID]]]
# 基準 5 の、件数ごとの keyword 検索の p95 の上限(ミリ秒)。数字は仮で、SLA は未決
# (docs/architecture/37-stored-terms-keyword-search.md)。決まったら、36 に書き足す
P95_LIMIT_MS = {5_000: 100.0, 20_000: 500.0}


async def find_ranking_mismatches(
    queries: Sequence[str],
    *,
    reference: Ranker,
    candidate: Ranker,
) -> list[str]:
    """2 つの ranker の順位が食い違った質問を、渡した順に返す。

    keyword 検索の方式を測る前に、測る対象が、基準にした方式と同じ順位を返すことを
    確かめるために使う。違えば、測った時間は、別の処理の時間になる。たとえば `stored_terms`
    は、`tokenize_sudachi` を渡した `rank_capture_by_keyword` と、質問ごとに同じ順位を
    返す必要がある。

    順位は、capture_id の並びが完全に等しいときだけ、同じとみなす。順位の入れ替わりも、
    件数の違い(片方だけが、ある記録を返す)も、食い違いにする。同点の並び(capture_id の
    昇順)も、仕様の一部なので、比べる。

    食い違いがあっても、途中で止めない。全質問を比べて、食い違った質問を、すべて返す。
    1 本だけ直しても、次の質問で、また止まるのを避けるため。

    Args:
        queries: 比べる質問。基準 5 の測定では、10 本以上。
        reference: 基準にする ranker。質問から、順位の高い順の capture_id を返す。
        candidate: 測る対象の ranker。`reference` と同じ形。

    Returns:
        順位が食い違った質問。`queries` で渡した順。食い違いが無ければ空のリスト。
    """

    result: list[str] = []
    for query in queries:
        reference_ranking = await reference(query)
        candidate_ranking = await candidate(query)
        if reference_ranking != candidate_ranking:
            result.append(query)
    return result


def is_within_p95_limit(document_count: int, p95_ms: float) -> bool:
    """keyword 検索の p95 が、その件数の上限に収まっているかを返す。

    基準 5(docs/architecture/36-keyword-search-evaluation-criteria.md)の判定。上限は、
    件数ごとに違う(`P95_LIMIT_MS`)。上限と等しい場合は、収まっているとする。基準が
    「以下」と書いているため。

    表の文字列(`pass` と `FAIL`)にはしない。表示の都合は、呼び出し側が持つ。bool で返せば、
    1 行でも超えたら終了コードを変える、といった使い方もできる。

    Args:
        document_count: 測った文書の件数。`P95_LIMIT_MS` にある件数だけ。
        p95_ms: その件数で測った、1 回の検索の p95(ミリ秒)。

    Returns:
        p95 が上限以下なら True、超えていれば False。

    Raises:
        ValueError: `P95_LIMIT_MS` に無い件数を渡したとき。上限の無い件数を、黙って通す
            (または落とす)と、測っていない基準を、通ったことにしてしまうため。
    """

    limit = P95_LIMIT_MS.get(document_count)
    if limit is None:
        raise ValueError(f"no p95 limit for {document_count} documents")
    return p95_ms <= limit
