from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from functools import partial
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import URL, make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from misura.ai.tokens import tokenize_sudachi
from misura.evals.constants import EVAL_USER_ID
from misura.modules.captures.search import SearchDocument, Tokenizer, rank_capture_by_keyword

if TYPE_CHECKING:
    pass

KEYWORD_METHODS: tuple[str, ...] = ("tfidf", "pgroonga", "sudachi")


KeywordRanker = Callable[[str], Awaitable[list[UUID]]]
KeywordRankerFactory = Callable[
    [Sequence[SearchDocument]],
    AbstractAsyncContextManager[KeywordRanker],
]


def build_keyword_ranker_factory(method: str, *, database_url: str) -> KeywordRankerFactory | None:
    """--keyword-method の名前から、run_search に渡す factory を作る。

    tfidf は None を返す。None のとき、run_search は、本番の関数をそのまま使う。
    評価が本番の hybrid を測る性質を、保つため。

    Args:
        method: `KEYWORD_METHODS` のどれか。
        database_url: pgroonga の使い捨てのデータベースを作る接続先。他の方式では使わない。

    Returns:
        factory。tfidf は None。

    Raises:
        ValueError: `method` が `KEYWORD_METHODS` に無いとき。
    """

    if method == "tfidf":
        return None
    if method == "sudachi":
        return sudachi_ranker_factory()
    if method == "pgroonga":
        return pgroonga_ranker_factory(database_url)
    raise ValueError(f"unknown keyword method: {method}")


def sudachi_ranker_factory() -> KeywordRankerFactory:
    """形態素解析(sudachi)で語を分ける、keyword 検索の factory を返す(D の方式)。

    語の分け方だけを `tokenize_sudachi` にして、点の付け方は A(現状の TF-IDF)と同じに
    する。「牛乳を買う」が「牛乳」「を」「買」「う」に割れる問題や、「歯医者」と「医者」、
    「振込」と「振込み」が一致しない問題に、分け方の違いだけで効くかを測るため。

    辞書は、最初に語を分けるときに読み込む。`require_sudachi()` を、CLI が先に呼ぶので、
    入っていないことは、embedding を作る前に分かる。この関数自体は、sudachi を確かめない。

    Returns:
        `run_search` の `keyword_ranker_factory` に渡せる factory。
    """

    return _ranker_factory_with_tokenizer(tokenize_sudachi)


def pgroonga_ranker_factory(database_url: str) -> KeywordRankerFactory:
    """pgroonga で keyword 検索する factory を返す(C の方式)。

    factory を開くたびに、`open_pgroonga_keyword_ranker` が使い捨てのデータベースを作り、
    文書を入れて索引を作る。閉じると、データベースを削除する。語の分けと、点の付け方は、
    pgroonga の既定(2 つ組、`pgroonga_score`)に任せる。A と D は Python で語に分けて
    TF-IDF で点を付けるので、C だけは、分け方も点の付け方も違う。

    この関数自体は、データベースに接続しない。接続と作成は、factory を開いたときに起きる。
    接続先が使えないことは、CLI が、先に `database_url` の有無だけを確かめる。接続できるか
    と、pgroonga が入っているかは、開くまで分からない。

    Args:
        database_url: 使い捨てのデータベースを作る、接続先のサーバーの URL。
            既存のデータベースには書かず、同じサーバーに別のデータベースを作る。

    Returns:
        `run_search` の `keyword_ranker_factory` に渡せる factory。
    """

    return partial(open_pgroonga_keyword_ranker, database_url)


@asynccontextmanager
async def open_pgroonga_keyword_ranker(
    database_url: str, documents: Sequence[SearchDocument]
) -> AsyncIterator[KeywordRanker]:
    """文書を使い捨てのデータベースに入れ、pgroonga で keyword 検索するランカーを返す(C の方式)。

    評価のためだけに使う。pgroonga の拡張は、スキーマではなく、データベース単位で有効に
    なる。開発用のデータベースに、拡張と表を残さないため、`eval_pgroonga_<ランダム>` という
    名前のデータベースを新しく作り、そこで、拡張、表、索引を作る。使い終わったら、
    正常でも例外でも、データベースごと削除する。名前にランダムを含めるので、同時に 2 つ
    開いても、衝突しない。

    ランカーは、質問を空白(全角を含む)で区切った語にして、そのどれかを含む行を探す(`&@|`)。
    語が 1 つのときも、同じ。語は、完全一致ではなく、本文に含まれる連なりとして探し、それぞれの
    語は、句として扱う(「歯医者の」は、「明日の10時に歯医者」に当たらない)。分け方と正規化は、
    pgroonga の既定(2 つ組)のままで、設定を変えない。このため、字が重なるだけの別の語にも
    当たる(「京都」は「東京都」に当たり、「医者」は「歯医者」に当たる)。
    並びは、一致した語の数(`pgroonga_score`)の降順で、同点は `capture_id` の昇順。
    質問は、すべてバインド変数で渡すので、引用符や括弧を含んでも、SQL と検索の構文を壊さない。

    Args:
        database_url: 開発用のデータベースの URL(`postgresql+asyncpg://...`)。データベースを
            作る権限と、拡張を作る権限が要る(ローカルの Supabase の `postgres` で足りる)。
            同じサーバーに、使い捨てのデータベースを作る。この URL のデータベースは、変えない。
        documents: 検索の対象にする文書。使うのは、`capture_id` と `text` だけ。

    Yields:
        質問から `capture_id` を、順位の高い順に返す関数。空白だけの質問と、見つからない質問は、
        空のリストを返す。

    Raises:
        OSError: データベースに接続できないとき。
        sqlalchemy.exc.DBAPIError: データベースか拡張を作れないとき。pgroonga が使えない
            データベースも、ここに含まれる。
    """

    async with _scratch_database(database_url) as scratch_url:
        scratch_engine = create_async_engine(scratch_url)
        try:
            async with scratch_engine.begin() as connection:
                await connection.execute(text("create extension pgroonga"))
                await connection.execute(
                    text("create table docs (capture_id uuid primary key, body text)")
                )
                if documents:
                    await connection.execute(
                        text("insert into docs (capture_id, body) values (:capture_id, :text)"),
                        [{"capture_id": doc.capture_id, "text": doc.text} for doc in documents],
                    )
                await connection.execute(
                    text("create index ix_docs_body on docs using pgroonga (body)")
                )
            yield partial(_rank_by_pgroonga, scratch_engine)
        finally:
            await scratch_engine.dispose()


@asynccontextmanager
async def _scratch_database(database_url: str) -> AsyncIterator[URL]:
    name = f"eval_pgroonga_{uuid4().hex[:12]}"
    admin_engine = create_async_engine(database_url, isolation_level="AUTOCOMMIT")
    try:
        async with admin_engine.connect() as connection:
            await connection.execute(text(f'create database "{name}"'))
        try:
            yield make_url(database_url).set(database=name)
        finally:
            async with admin_engine.connect() as connection:
                await connection.execute(text(f'drop database if exists "{name}" with (force)'))
    finally:
        await admin_engine.dispose()


async def _rank_by_pgroonga(engine: AsyncEngine, query: str) -> list[UUID]:
    """使い捨てのデータベースで、質問に当たる capture_id を、順位の高い順に返す。"""

    terms = _split_terms(query)
    if not terms:
        return []

    async with engine.connect() as connection:
        result = await connection.execute(
            text(
                "select capture_id from docs where body &@| cast(:terms as text[]) "
                "order by pgroonga_score(tableoid, ctid) desc, capture_id asc"
            ),
            {"terms": terms},
        )
        return [row[0] for row in result]


def _ranker_factory_with_tokenizer(tokenize: Tokenizer) -> KeywordRankerFactory:
    """語の分け方だけを差し替えた、TF-IDF の keyword 検索の factory を作る。

    順位の付け方は、本番の `rank_capture_by_keyword` に任せる。点の付け方(TF-IDF)、他人の
    行の除外、完了した行の絞り込みを、別に書き直さない。方式どうしの差が、語の分け方
    だけになるようにして、評価の結果を、分け方の違いとして読めるようにするため。

    factory が返す context manager は、後片付けをしない。DB のような資源を使わないが、
    `run_search` が、他の方式(pgroonga)と同じ `async with` で扱えるように、形をそろえる。

    Args:
        tokenize: 本文と質問の両方を分ける関数。両方に同じ関数を使わないと、語が一致しない。

    Returns:
        文書を受け取り、質問から capture_id の順位を返す ranker を、`async with` で渡す
        factory。ranker は、渡された文書の中だけを検索し、所有者は `EVAL_USER_ID` として扱う。
    """

    @asynccontextmanager
    async def open_ranker(documents: Sequence[SearchDocument]) -> AsyncIterator[KeywordRanker]:
        async def rank(query: str) -> list[UUID]:
            return rank_capture_by_keyword(
                documents, user_id=EVAL_USER_ID, query=query, tokenize=tokenize
            )

        yield rank

    return open_ranker


def _split_terms(query: str) -> list[str]:
    """質問を、空白(全角を含む)で区切った語にする。"""

    return query.split()
