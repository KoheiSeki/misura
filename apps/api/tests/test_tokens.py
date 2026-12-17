import tomllib
from pathlib import Path

import pytest

from misura.ai.tokens import tokenize_sudachi, tokenize_text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("牛乳を買う", ["牛乳", "を", "買", "う"]),
        ("ランチ 1200 円", ["ランチ", "1200", "円"]),
        ("コーヒーを飲む", ["コーヒー", "を", "飲", "む"]),
        ("", []),
        ("!?、。", []),
    ],
    ids=["hiragana_and_kanji", "katakana_and_digits", "long_vowel_mark", "empty", "symbols_only"],
)
def test_tokenize_text_keeps_the_existing_splits(text: str, expected: list[str]) -> None:
    # 正規化を足しても、日本語の語の分け方は変えない。保存済みの結果と順位が変わらないように
    assert tokenize_text(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ﾗﾝﾁ", ["ランチ"]),
        ("ﾊﾞｽ", ["バス"]),
    ],
    ids=["plain", "voiced_mark"],
)
def test_tokenize_text_folds_half_width_katakana(text: str, expected: list[str]) -> None:
    # 濁点つきの半角カナは、2 文字が 1 文字の全角カナにまとまる
    assert tokenize_text(text) == expected


# 全角の文字は、ruff の RUF001 に引っかかるので、コードポイントで書く
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("\uff11\uff12\uff10\uff10円", ["1200", "円"]),
        ("\uff33\uff35\uff29\uff23\uff21", ["suica"]),
    ],
    ids=["digits", "letters"],
)
def test_tokenize_text_folds_full_width_digits_and_letters(text: str, expected: list[str]) -> None:
    assert tokenize_text(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Suicaに3000円チャージ", ["suica", "に", "3000", "円", "チャージ"]),
        ("SUICA", ["suica"]),
        ("suica", ["suica"]),
    ],
    ids=["mixed_with_japanese", "upper_case", "lower_case"],
)
def test_tokenize_text_makes_latin_words_searchable(text: str, expected: list[str]) -> None:
    # 大文字と小文字は同じ語にする。英字を語にしないと、英字だけの検索語は何にも一致しない
    assert tokenize_text(text) == expected


def test_tokenize_text_splits_a_hyphenated_word() -> None:
    # 既知の限界: ハイフンで 2 語に分かれるので、「wifi」とは一致しない
    assert tokenize_text("Wi-Fi のパスワード") == ["wi", "fi", "の", "パスワード"]


def test_sudachi_drops_particles_and_keeps_the_words() -> None:
    assert tokenize_sudachi("牛乳を買う") == ["牛乳", "買う"]
    assert tokenize_sudachi("歯医者の予約") == ["歯", "医者", "予約"]


def test_sudachi_splits_a_compound_so_that_a_part_matches() -> None:
    # 「医者」で「歯医者」に当たる(A の分け方では、別の語)。「京都」は「東京都」に当たらない
    assert "医者" in tokenize_sudachi("歯医者の予約")
    assert "京都" not in tokenize_sudachi("東京都の手続き")
    assert tokenize_sudachi("東京都") == ["東京", "都"]


def test_sudachi_uses_the_base_form_and_the_normalized_spelling() -> None:
    assert tokenize_sudachi("書いた") == ["書く"]
    assert tokenize_sudachi("振込み") == tokenize_sudachi("振り込み")
    assert tokenize_sudachi("打合せ") == tokenize_sudachi("打ち合わせ")
    assert tokenize_sudachi("サーバ") == tokenize_sudachi("サーバー")


def test_sudachi_normalizes_width_and_case_like_the_current_method() -> None:
    assert tokenize_sudachi("ﾗﾝﾁ") == ["ランチ"]
    assert tokenize_sudachi("Wi-Fi") == ["wi-fi"]


def test_sudachi_keeps_numbers_and_drops_spaces_and_symbols() -> None:
    assert tokenize_sudachi("ランチ 1200 円") == ["ランチ", "1200", "円"]
    assert tokenize_sudachi("!!! ???") == []
    assert tokenize_sudachi("") == []


def test_sudachi_is_a_production_dependency() -> None:
    # 語を書き込み時に求めて保存するので、API と worker が、辞書を読む。評価専用ではない
    pyproject = tomllib.loads(
        (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    )

    main = " ".join(pyproject["project"]["dependencies"]).lower()

    assert "sudachipy" in main
    assert "sudachidict-core==" in main  # 辞書の版を固定する(分け方が、版で変わるため)
