from collections.abc import Sequence
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from misura.core.config import get_settings
from misura.evals.constants import EVAL_USER_ID
from misura.evals.keyword_methods import open_pgroonga_keyword_ranker
from misura.modules.captures.constants import CAPTURE_STATUS_COMPLETED
from misura.modules.captures.search import SearchDocument

pytestmark = pytest.mark.integration

_DATABASE_PREFIX = "eval_pgroonga_"


def _document(number: int, body: str) -> SearchDocument:
    return SearchDocument(
        capture_id=UUID(int=number),
        user_id=EVAL_USER_ID,
        status=CAPTURE_STATUS_COMPLETED,
        text=body,
        embedding=None,
    )


_DOCUMENTS: Sequence[SearchDocument] = (
    _document(1, "歯医者の予約"),
    _document(2, "医者に相談"),
    _document(3, "牛乳を買う"),
    _document(4, "東京都の手続き"),
    _document(5, "京都の宿を予約する"),
    _document(6, "明日の10時に歯医者"),
)


@pytest.fixture
async def database_url() -> str:
    url = get_settings().database_url
    if not url:
        pytest.skip("MISURA_DATABASE_URL is not set")
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            row = await connection.execute(
                text("select 1 from pg_available_extensions where name = 'pgroonga'")
            )
            if row.first() is None:
                pytest.skip("the pgroonga extension is not available in this database")
    except OSError:
        pytest.skip("the local database is not reachable")
    finally:
        await engine.dispose()
    return url


async def _leftover_databases(url: str) -> list[str]:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text("select datname from pg_database where datname like :p"),
                {"p": f"{_DATABASE_PREFIX}%"},
            )
            return [row[0] for row in rows]
    finally:
        await engine.dispose()


async def test_a_part_of_a_compound_matches_and_ties_follow_the_capture_id(
    database_url: str,
) -> None:
    async with open_pgroonga_keyword_ranker(database_url, _DOCUMENTS) as rank:
        # 「医者」は、「歯医者」の一部にも当たる。点が同じなので、capture_id の昇順
        assert await rank("医者") == [UUID(int=1), UUID(int=2), UUID(int=6)]
        assert await rank("牛乳を") == [UUID(int=3)]


async def test_a_single_keyword_is_a_phrase_and_the_look_alikes_match(
    database_url: str,
) -> None:
    async with open_pgroonga_keyword_ranker(database_url, _DOCUMENTS) as rank:
        # 36 の仕様(`&@`): 1 つの語は、句として探す。「歯医者の」は、「歯医者の予約」だけに当たる
        assert await rank("歯医者の") == [UUID(int=1)]
        # 2 つ組なので、「京都」は、「東京都」にも当たる(偽陽性)
        assert await rank("京都") == [UUID(int=4), UUID(int=5)]


async def test_words_separated_by_spaces_are_ored_and_scored_by_how_many_match(
    database_url: str,
) -> None:
    async with open_pgroonga_keyword_ranker(database_url, _DOCUMENTS) as rank:
        # 「歯医者」と「の」の両方を含む行(1 と 6)が先。どちらか一方の行が、あとに続く
        ranked = await rank("歯医者 の")

        assert ranked[:2] == [UUID(int=1), UUID(int=6)]
        assert set(ranked[2:]) == {UUID(int=4), UUID(int=5)}


async def test_queries_without_a_term_or_with_special_characters_are_safe(
    database_url: str,
) -> None:
    async with open_pgroonga_keyword_ranker(database_url, _DOCUMENTS) as rank:
        assert await rank("   ") == []
        assert await rank("") == []
        # 引用符、括弧、バックスラッシュが入っても、SQL と検索の構文を壊さない
        assert await rank('it\'s "x" (a) \\ OR') == []
        assert await rank("見つからない語") == []


async def test_an_empty_corpus_returns_no_hits(database_url: str) -> None:
    async with open_pgroonga_keyword_ranker(database_url, []) as rank:
        assert await rank("医者") == []


async def test_the_scratch_database_is_dropped_after_use_and_after_an_error(
    database_url: str,
) -> None:
    # 拡張(pgroonga)は、データベース単位で有効になる。開発用のデータベースに残さないため、
    # 使い捨てのデータベースを作り、終わったら、データベースごと削除する
    before = await _leftover_databases(database_url)

    async with open_pgroonga_keyword_ranker(database_url, _DOCUMENTS) as rank:
        assert len(await _leftover_databases(database_url)) == len(before) + 1
        await rank("医者")
    assert await _leftover_databases(database_url) == before

    with pytest.raises(RuntimeError, match="boom"):
        async with open_pgroonga_keyword_ranker(database_url, _DOCUMENTS):
            raise RuntimeError("boom")
    assert await _leftover_databases(database_url) == before


async def test_the_development_database_is_left_untouched(database_url: str) -> None:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            before = (
                await connection.execute(text("select count(*) from pg_extension"))
            ).scalar_one()
        async with open_pgroonga_keyword_ranker(database_url, _DOCUMENTS) as rank:
            await rank("医者")
        async with engine.connect() as connection:
            after = (
                await connection.execute(text("select count(*) from pg_extension"))
            ).scalar_one()
    finally:
        await engine.dispose()

    assert after == before


async def test_two_runs_at_once_do_not_share_a_database(database_url: str) -> None:
    async with open_pgroonga_keyword_ranker(database_url, _DOCUMENTS[:1]) as first:
        async with open_pgroonga_keyword_ranker(database_url, _DOCUMENTS[1:2]) as second:
            assert await first("医者") == [UUID(int=1)]
            assert await second("医者") == [UUID(int=2)]


async def test_the_mecab_tokenizer_splits_words_instead_of_character_pairs(
    database_url: str,
) -> None:
    async with open_pgroonga_keyword_ranker(
        database_url, _DOCUMENTS, tokenizer="TokenMecab"
    ) as rank:
        # 形態素解析なので、「京都」は、「東京都」(東京 + 都)に当たらない。
        # 2 つ組(既定)の偽陽性が消える
        assert await rank("京都") == [UUID(int=5)]
        # 「歯医者」は 1 語として分かれるので、「医者」は、「歯医者」に当たらない
        assert await rank("医者") == [UUID(int=2)]
        # 助詞を含む質問は、語に分かれて、当たる
        assert await rank("牛乳を") == [UUID(int=3)]


async def test_the_default_tokenizer_is_unchanged_when_none_is_given(
    database_url: str,
) -> None:
    async with open_pgroonga_keyword_ranker(database_url, _DOCUMENTS, tokenizer=None) as rank:
        assert await rank("京都") == [UUID(int=4), UUID(int=5)]
