from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

import structlog

from misura.core.timezone import utc_now

logger = structlog.get_logger(__name__)


class StoredTermsReadiness:
    """保存した語で keyword 検索してよいかの判定を、一定時間、覚えておく。

    「してよい」は、語の表が最新でない、完了した Capture が 0 件のとき。語が欠けた記録は、
    保存した語で検索すると見つからないので、1 件でも残っていれば、呼び出し側は `scan` を使う。

    判定の数え方は、完了した Capture の件数に比例して重い。検索のたびに数えず、`ttl` の間は、
    前の結果を使う。起動時に 1 回だけ数える方式と違い、あとで欠けた行が生じても、`ttl` のうちに
    気づき、起動し直さなくても、切り替わる。代わりに、最大 `ttl` の間は、古い判定を使う。

    プロセスで 1 つを作り、リクエストをまたいで共有する。`CaptureService` はリクエストごとに
    作られるので、サービスの中には、結果を覚えておけない。

    判定が変わったときだけ、ログを出す。毎回出すと、検索のたびにログが増える。
    """

    def __init__(self, *, ttl: timedelta, clock: Callable[[], datetime] = utc_now) -> None:
        """判定を覚えておく時間と、時刻の取得元を受け取る。

        Args:
            ttl: 判定を使い回す時間。経過したら、次の `is_ready` で数え直す。
            clock: 現在時刻の取得元。テストで、待たずに時間を進めるため、引数にしている。
        """

        self._ttl = ttl
        self._clock = clock
        self._checked_at: datetime | None = None  # 最後に数えた時刻
        self._ready: bool | None = None  # その時の結果

    async def is_ready(self, count_stale: Callable[[], Awaitable[int]]) -> bool:
        """保存した語で検索してよいかを返す。`ttl` の間は、前の結果を使う。

        `ttl` が過ぎていれば、`count_stale` を呼んで数え直す。数えた結果は、次の `ttl` の間、
        使い回す。`count_stale` が例外を上げたときは、結果を覚えず、そのまま上げる。DB の
        一時的な障害を、`ttl` の間、使い回さないため。

        Args:
            count_stale: 語の表が最新でない、完了した Capture の数を返す関数。通常は、
                `CaptureRepository.count_captures_without_current_terms` に、今の
                `CAPTURE_TERMS_TOKENIZER_VERSION` を渡したもの。

        Returns:
            数が 0 なら True。1 以上なら False。

        Raises:
            Exception: `count_stale` が上げた例外。
        """

        now = self._clock()
        # ttl 範囲内
        if (
            self._checked_at is not None
            and self._ready is not None
            and now - self._checked_at < self._ttl
        ):
            return self._ready

        # ttl 範囲外、もしくは初回取得
        stale_capture_count = await count_stale()
        ready = stale_capture_count == 0
        self._log_change(ready=ready, stale_capture_count=stale_capture_count)
        self._checked_at = now
        self._ready = ready
        return ready

    def _log_change(self, *, ready: bool, stale_capture_count: int) -> None:
        """前回の判定から変わったときだけ、ログを出す。"""

        if ready == self._ready:
            return
        if not ready:
            logger.warning("stored_terms_not_ready", stale_capture_count=stale_capture_count)
        elif self._ready is not None:
            logger.info("stored_terms_ready")
