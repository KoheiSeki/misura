"""Capture の機能の中で共有する、取りうる値と上限。

types、policies、service のどれからも import できるよう、misura.ai.classification 以外は
import しない。import し合って循環しないようにするため。category は分類器の出力の
約束なので misura.ai.classification に置き、ここでは route を作るのに使う。
"""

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

CAPTURE_TERMS_TOKENIZER_VERSION = "sudachi-a-20261015"
