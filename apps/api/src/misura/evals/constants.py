"""評価の道具 (misura.evals) の中で共有する、パスと tag。

他の file を import しない。datasets、report、classification、search、CLI の
どれからも import できるようにして、循環 import を避けるため。本番のコード (ai、modules) は
この file を import しない。本番が評価の道具に依存しないようにするため。
"""

from pathlib import Path
from uuid import UUID

REPO_ROOT = Path(__file__).resolve().parents[5]
EVALS_DIR = REPO_ROOT / "docs" / "ai" / "evals"
REPORTS_DIR = REPO_ROOT / "docs" / "ai" / "reports"

CLASSIFICATION_DATASET = EVALS_DIR / "capture-classification-v2.jsonl"
SEARCH_CORPUS = EVALS_DIR / "capture-search-corpus-v1.jsonl"
SEARCH_QUERIES = EVALS_DIR / "capture-search-queries-v1.jsonl"

# hybrid の既定の RRF の定数と、keyword の重み。過去のレポートと比べられるように、
# 評価の道具の既定は、重みを足す前の値のまま動かさない
DEFAULT_RRF_K = 60
DEFAULT_KEYWORD_WEIGHT = 1.0

# 正解に迷いがあるケースに付ける tag。このケースは指標の計算から外す
DISPUTED_TAG = "disputed"


# 評価では、利用者が 1 人だけ。順位付けの関数は所有者で絞り込むので、全部の文書に同じ
# 所有者を付ける
EVAL_USER_ID = UUID(int=1)
