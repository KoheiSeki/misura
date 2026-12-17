"""検索のために、本文と検索語を語に分ける。

keyword 検索(`misura.modules.captures.search`)と、fake の embedder が、同じ分け方を使う。
"""

import re
import unicodedata
from functools import cache

from sudachipy.sudachipy import Tokenizer

_TOKEN_PATTERN = re.compile(r"[ぁ-ん]+|[ァ-ヶー]+|[一-龯]+|[a-z]+|\d+")

_DROPPED_PARTS_OF_SPEECH = frozenset({"助詞", "助動詞", "記号", "補助記号", "空白"})


def tokenize_text(text: str) -> list[str]:
    """本文か検索語を、検索に使う語に分ける。

    分ける前に、表記をそろえる(NFKC 正規化と casefold)。半角カナ(`ﾗﾝﾁ`)、全角の数字と
    英字、英字の大文字と小文字は、見た目が違っても同じ語にしたいため。そろえないと、
    「ランチ」で `ﾗﾝﾁ` が、「suica」で `Suica` が見つからない。
    本文と検索語の両方を、この関数で分けるので、両方に同じそろえ方がかかる。

    語は、ひらがな、カタカナ(長音を含む)、漢字、英字(a から z)、数字の、それぞれの
    連なり。形態素解析はしないので、「牛乳を買う」は「牛乳」「を」「買」「う」になる。
    記号と空白は、語にならない。

    次のものは、そろえても一致しない。semantic 検索が受け持つ。
    読みと漢字(`ぎゅうにゅう` と `牛乳`)、ひらがなとカタカナ(`こーひー` と
    `コーヒー`)、別の言葉(`スイカ` と `Suica`、`珈琲` と `コーヒー`)。ハイフンで分かれる語
    (`Wi-Fi` は `wi` と `fi` になり、`wifi` とは一致しない)。漢字の連なりが 1 語に
    なること(`医者` と `歯医者` は別の語)。

    Args:
        text: 本文か検索語。

    Returns:
        語の列。出た順。語が 1 つも無ければ空のリスト。
    """

    return _TOKEN_PATTERN.findall(unicodedata.normalize("NFKC", text).casefold())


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


@cache
def _sudachi_tokenizer() -> Tokenizer:
    """最も短い単位(`SplitMode.A`)で分ける解析器を、1 回だけ作る。"""

    from sudachipy import Dictionary, SplitMode

    return Dictionary().tokenizer(SplitMode.A)
