from collections.abc import Callable
from typing import Any

LogReader = Callable[[], list[dict[str, Any]]]
