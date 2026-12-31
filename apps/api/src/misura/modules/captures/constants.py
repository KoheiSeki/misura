"""Capture の機能の中で共有する、取りうる値と上限。

types、policies、service のどれからも import できるよう、misura.ai.classification 以外は
import しない。import し合って循環しないようにするため。category は分類器の出力の
約束なので misura.ai.classification に置き、ここでは route を作るのに使う。
"""

from datetime import timedelta
from typing import Literal, get_args

from misura.ai.classification import (
    CAPTURE_CATEGORY_EXPENSE,
    CAPTURE_CATEGORY_REMINDER,
    CAPTURE_CATEGORY_SHOPPING,
)

CAPTURE_AGGREGATE_TYPE = "capture"
CAPTURE_PROCESSING_REQUESTED = "capture.processing_requested"

CAPTURE_STATUS_PENDING = "pending"
CAPTURE_STATUS_PROCESSING = "processing"
CAPTURE_STATUS_COMPLETED = "completed"
CAPTURE_STATUS_FAILED = "failed"
# AI の月の上限に達したので、翌月まで処理を止めている状態。pending と分けるのは、画面が
# pending を処理中と見なして、確認し続けるため
CAPTURE_STATUS_ON_HOLD = "on_hold"

CAPTURE_PROCESSING_MAX_ATTEMPTS = 3

# route は、確信度が閾値以上なら category そのもの、未満なら clarify になる
CAPTURE_ROUTE_SHOPPING = CAPTURE_CATEGORY_SHOPPING
CAPTURE_ROUTE_REMINDER = CAPTURE_CATEGORY_REMINDER
CAPTURE_ROUTE_EXPENSE = CAPTURE_CATEGORY_EXPENSE
CAPTURE_ROUTE_CLARIFY = "clarify"

CAPTURE_SCENARIO_STATUS_PROPOSED = "proposed"
CAPTURE_SCENARIO_STATUS_ACCEPTED = "accepted"
CAPTURE_SCENARIO_ROUTES = frozenset(
    {CAPTURE_ROUTE_SHOPPING, CAPTURE_ROUTE_REMINDER, CAPTURE_ROUTE_EXPENSE}
)

CAPTURE_SEARCH_MODE_KEYWORD = "keyword"
CAPTURE_SEARCH_MODE_SEMANTIC = "semantic"
CAPTURE_SEARCH_MODE_HYBRID = "hybrid"
# mode を指定しない検索の方式。固有名詞を拾えない危険を避けるため hybrid にする
CAPTURE_SEARCH_MODE_DEFAULT = CAPTURE_SEARCH_MODE_HYBRID
# hybrid の RRF の定数と、keyword の重み。固有名詞を足した評価データ(v2)で、あらかじめ決めた
# 基準に沿って選んだ値。理由と数字は docs/architecture/30-week10-5-evaluation-and-hybrid-search.md
HYBRID_RRF_K = 10
HYBRID_KEYWORD_WEIGHT = 0.25
CAPTURE_SEARCH_LIMIT = 20

TODAY_MAX_LIMIT = 20
TODAY_DEFAULT_LIMIT = 5


CaptureSearchMode = Literal["keyword", "semantic", "hybrid"]
CAPTURE_SEARCH_MODES: tuple[str, ...] = get_args(CaptureSearchMode)

# 保存する語の分け方の版。`capture_term_sets.tokenizer_version` に書き、語の表が今の分け方で
# 作られたかの判定(`count_captures_without_current_terms`)に使う。分け方か辞書
# (`sudachidict-core`)を変えたら、上げる。辞書の版を含めておけば、辞書だけ上げて、これを
# 直し忘れたとき、テストが落ちる
CAPTURE_TERMS_TOKENIZER_VERSION = "sudachi-a-20261015"

# keyword 検索の実装(設定 `MISURA_KEYWORD_SEARCH_BACKEND`)。`scan` は、検索のたびに全件の
# 本文を語に分ける今の方式で、既定。`stored_terms` は、書き込み時に保存した語を引く方式。
# 語の表が最新でない行が残っている間は、`stored_terms` を選んでいても `scan` を使う
CAPTURE_KEYWORD_BACKEND_SCAN = "scan"
CAPTURE_KEYWORD_BACKEND_STORED_TERMS = "stored_terms"
# `stored_terms` のときの hybrid の keyword の重み。v4 と v5 の評価から、結果を見た後の改訂
# (改訂 4)で選び、D2 を採用する決定の一部として記録した値
# (docs/architecture/30-week10-5-evaluation-and-hybrid-search.md)。`scan` の重みは、事前登録の
# 規則の結果(現行のまま)の `HYBRID_KEYWORD_WEIGHT`。`scan` のときの挙動を変えず、`stored_terms`
# の採用を取りやめても、元に戻せるように、方式ごとに持つ。`scan` を外すときに、1 つにする
HYBRID_KEYWORD_WEIGHT_STORED_TERMS = 0.75
# 語の表が最新かどうかの判定(`StoredTermsReadiness`)を、使い回す時間。判定は、完了した行の
# 件数に比例して重い問い合わせなので、検索のたびには走らせない。長くすると、語の表が
# 最新でなくなった(辞書の更新など)ことに気づくのが遅れる。60 秒は、その遅れを許せる
# 長さとして選んだ(docs/architecture/37-stored-terms-keyword-search.md)。
STORED_TERMS_READINESS_TTL = timedelta(seconds=60)

CAPTURE_MESSAGE_ROLE_ASSISTANT = "assistant"
CAPTURE_MESSAGE_ROLE_USER = "user"

# DB の制約 ck_capture_scenarios__title と同じ値。変えるときは、migration も一緒に変える
CAPTURE_SCENARIO_TITLE_MAX_LENGTH = 200
