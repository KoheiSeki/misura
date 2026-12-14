import sys
import tomllib
from pathlib import Path

import pytest

from misura.evals.keyword_methods import (
    KEYWORD_METHODS,
    SudachiUnavailableError,
    build_keyword_ranker_factory,
    open_pgroonga_keyword_ranker,
    require_sudachi,
    tokenize_sudachi,
)

_UNUSED_DATABASE_URL = "postgresql+asyncpg://nobody:nobody@127.0.0.1:1/none"


def test_the_keyword_methods_are_the_current_one_and_the_candidates() -> None:
    assert KEYWORD_METHODS == ("tfidf", "pgroonga", "pgroonga-mecab", "sudachi")


def test_tfidf_uses_the_production_path_and_the_candidates_get_a_factory() -> None:
    # tfidf は None。None のとき、run_search は、本番の関数をそのまま使う
    assert build_keyword_ranker_factory("tfidf", database_url=_UNUSED_DATABASE_URL) is None
    for method in ("pgroonga", "pgroonga-mecab", "sudachi"):
        assert callable(build_keyword_ranker_factory(method, database_url=_UNUSED_DATABASE_URL))


def test_an_unknown_keyword_method_is_an_error_not_a_silent_tfidf() -> None:
    with pytest.raises(ValueError, match="bigram"):
        build_keyword_ranker_factory("bigram", database_url=_UNUSED_DATABASE_URL)


async def test_an_unknown_pgroonga_tokenizer_is_rejected_before_touching_the_database() -> None:
    # tokenizer は、索引の DDL に文字列として入る(バインド変数にできない)。許す名前だけを通し、
    # 接続する前に、例外にする。接続先は、つながらない値にしているので、
    # 接続しようとすれば、別の例外になる
    with pytest.raises(ValueError, match="tokenizer"):
        async with open_pgroonga_keyword_ranker(
            _UNUSED_DATABASE_URL, [], tokenizer="TokenBigram'); drop table docs; --"
        ):
            pass


def test_sudachi_is_an_evaluation_only_dependency() -> None:
    # 採用が決まるまで、本番の依存には、入れない(辞書が約 70 MB あるため)
    pyproject = tomllib.loads(
        (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    )

    main = " ".join(pyproject["project"]["dependencies"]).lower()
    evals = " ".join(pyproject["dependency-groups"]["eval"]).lower()
    dev = " ".join(pyproject["dependency-groups"]["dev"]).lower()

    assert "sudachi" not in main
    assert "sudachi" not in dev
    assert "sudachipy" in evals
    assert "sudachidict-core" in evals


def test_require_sudachi_names_the_command_that_installs_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "sudachipy", None)

    with pytest.raises(SudachiUnavailableError, match="--group eval"):
        require_sudachi()


# 以下は、評価用の依存(`uv sync --group eval`)が入っているときだけ動く
@pytest.fixture
def sudachi() -> None:
    pytest.importorskip("sudachipy")
    pytest.importorskip("sudachidict_core")


def test_sudachi_drops_particles_and_keeps_the_words(sudachi: None) -> None:
    assert tokenize_sudachi("牛乳を買う") == ["牛乳", "買う"]
    assert tokenize_sudachi("歯医者の予約") == ["歯", "医者", "予約"]


def test_sudachi_splits_a_compound_so_that_a_part_matches(sudachi: None) -> None:
    # 「医者」で「歯医者」に当たる(A の分け方では、別の語)。「京都」は「東京都」に当たらない
    assert "医者" in tokenize_sudachi("歯医者の予約")
    assert "京都" not in tokenize_sudachi("東京都の手続き")
    assert tokenize_sudachi("東京都") == ["東京", "都"]


def test_sudachi_uses_the_base_form_and_the_normalized_spelling(sudachi: None) -> None:
    assert tokenize_sudachi("書いた") == ["書く"]
    assert tokenize_sudachi("振込み") == tokenize_sudachi("振り込み")
    assert tokenize_sudachi("打合せ") == tokenize_sudachi("打ち合わせ")
    assert tokenize_sudachi("サーバ") == tokenize_sudachi("サーバー")


def test_sudachi_normalizes_width_and_case_like_the_current_method(sudachi: None) -> None:
    assert tokenize_sudachi("ﾗﾝﾁ") == ["ランチ"]
    assert tokenize_sudachi("Wi-Fi") == ["wi-fi"]


def test_sudachi_keeps_numbers_and_drops_spaces_and_symbols(sudachi: None) -> None:
    assert tokenize_sudachi("ランチ 1200 円") == ["ランチ", "1200", "円"]
    assert tokenize_sudachi("!!! ???") == []
    assert tokenize_sudachi("") == []
