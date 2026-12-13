import importlib
import unicodedata
from functools import cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sudachipy import Tokenizer as SudachiTokenizer

KEYWORD_METHODS: tuple[str, ...] = ("tfidf", "pgroonga", "sudachi")

_SUDACHI_MODULES = ("sudachipy", "sudachidict_core")
_DROPPED_PARTS_OF_SPEECH = frozenset({"助詞", "助動詞", "記号", "補助記号", "空白"})


class SudachiUnavailableError(RuntimeError):
    """形態素解析(`sudachipy` と辞書)が使えないことを表す。

    D の方式(`--keyword-method sudachi`)を測るときだけ、必要になる。評価専用の依存
    (`eval` グループ)に入れていて、本番の依存と、CI の既定の依存には入れないため、
    入れていない環境が、普通にある。そのため、`ImportError` を、そのまま見せず、入れ方を
    含む、分かりやすい失敗にする。

    評価の CLI は、何かを読む前に `require_sudachi` で確かめ、この例外を、使い方の
    誤り(終了コード 2)として扱う。
    """


def tokenize_sudachi(text: str) -> list[str]:
    """本文か検索語を、形態素解析で、検索に使う語に分ける(D の方式)。

    A の `tokenize_text` と同じ前処理(NFKC の正規化と casefold)をかけてから、`sudachipy`
    で、最も短い単位(`SplitMode.A`)に分ける。前処理をそろえるのは、半角カナや全角の
    英数字が A と同じ語になるようにして、語の分け方の違いだけを比べるため。

    語は、辞書の基本形(`normalized_form`)にそろえる。活用(「書いた」は「書く」)と
    表記のゆれ(「振込み」は「振り込み」、「サーバ」は「サーバー」)を、同じ語として
    扱うため。最も短い単位に分けるので、複合語の一部で探せる(「歯医者」は「歯」と
    「医者」)。一方、「東京都」は「東京」と「都」に分かれ、「京都」には一致しない。

    助詞、助動詞、記号、空白は、語にしない。「牛乳を買う」の「を」のような助詞が、語の
    重なりとして数えられるのを避けるため。数字と英字は、そのまま語になる(`Wi-Fi` は
    `wi-fi`)。

    評価専用。辞書が約 77 MB あり、評価専用の依存(`eval` グループ)に入れているため、
    本番の検索からは呼ばない。

    Args:
        text: 本文か検索語。

    Returns:
        語の列。出た順。語が 1 つも無ければ空のリスト。

    Raises:
        SudachiUnavailableError: `sudachipy` か辞書が入っていないとき。
    """

    normalize = unicodedata.normalize("NFKC", text).casefold()
    tokens = []
    for morpheme in _sudachi_tokenizer().tokenize(normalize):
        if morpheme.part_of_speech()[0] not in _DROPPED_PARTS_OF_SPEECH:
            tokens.append(morpheme.normalized_form().casefold())
    return tokens


def require_sudachi() -> None:
    """`sudachipy` と辞書が入っているかを確かめる。

    CLI が、何かを読む前に呼ぶ。入っていないと、評価の途中(文書の embedding を作ったあと)
    で失敗して、API の費用が無駄になるため。

    Raises:
        SudachiUnavailableError: `sudachipy` か `sudachidict_core` が、import できないとき。
            入れ方(`uv sync --project apps/api --group eval`)を、メッセージに含める。
    """

    for module in _SUDACHI_MODULES:
        try:
            importlib.import_module(module)
        except ImportError as error:
            raise SudachiUnavailableError(
                "sudachipy and sudachidict-core are required for --keyword-method sudachi; "
                "install them with `uv sync --project apps/api --group eval`"
            ) from error


@cache
def _sudachi_tokenizer() -> SudachiTokenizer:
    """最も短い単位(`SplitMode.A`)で分ける解析器を、1 回だけ作る。"""

    require_sudachi()
    from sudachipy import Dictionary, SplitMode

    return Dictionary().tokenizer(SplitMode.A)
