import asyncio
import time
from dataclasses import dataclass, field
from math import ceil
from uuid import UUID

import structlog
from limits import RateLimitItem, parse_many
from limits.aio.storage import RedisStorage, Storage
from limits.aio.strategies import MovingWindowRateLimiter

from misura.core.errors import RateLimitExceededError

logger = structlog.get_logger(__name__)

_RATE_LIMIT_TIMEOUT_SECONDS = 0.3


@dataclass(frozen=True, slots=True)
class RateLimit:
    """利用者ごとの回数の上限を、名前と、時間の窓の並びで表す。

    窓は `"10/minute"` の形の文字列で、`("10/minute", "200/hour")` のように、複数を並べられる。
    すべての窓を通ったときだけ、要求を通す。作るときに窓を検証し、解析した結果を持つ。
    `RateLimiter.check` は、Redis が使えないときに、例外を受けて要求を通す(fail-open)ので、
    窓の誤りが、リクエストのときに見つかると、上限が気づかれずに効かなくなる。それを防ぐため。

    Attributes:
        name: 規則の名前。カウンターのキーとログの `rule` になる。同じ名前の規則は、カウンターを
            共有するので、規則ごとに違う名前にする。
        windows: 窓の文字列の並び。1 つの文字列に、上限は 1 つだけ書く。
        parsed_windows: `windows` を解析した結果。作るときに自動で入る。引数には渡せない。
    """

    name: str
    windows: tuple[str, ...]
    parsed_windows: tuple[RateLimitItem, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """名前と窓を検証し、窓を解析した結果を持つ。

        frozen のため、解析した結果は `object.__setattr__` で入れる。

        Raises:
            ValueError: 名前が空、窓が空、窓が解析できない、1 つの窓に上限が 2 つ以上ある、
                または上限が 1 回未満のとき。
        """

        if not self.name.strip():
            raise ValueError("rate limit name must not be empty")
        if not self.windows:
            raise ValueError(f"rate limit {self.name!r} needs at least one window")
        parsed = tuple(self._parse_window(window) for window in self.windows)
        object.__setattr__(self, "parsed_windows", parsed)

    def _parse_window(self, window: str) -> RateLimitItem:
        """窓の文字列を、1 つの上限として解析する。

        `limits.parse` は、`"10/minute;5/hour"` の 2 つ目を黙って捨て、`"0/minute"` も通す。
        どちらも、上限が気づかれずに変わる設定の誤りなので、ここで弾く。

        Args:
            window: `"10/minute"` の形の文字列。

        Returns:
            解析した上限。

        Raises:
            ValueError: 解析できない、上限が 1 つでない、または 1 回未満のとき。
        """

        try:
            items = parse_many(window)
        except ValueError as error:
            raise ValueError(
                f"rate limit {self.name!r}: window {window!r} is invalid: {error}"
            ) from error
        if len(items) != 1:
            raise ValueError(
                f"rate limit {self.name!r}: window {window!r} must hold exactly one limit, "
                "like '10/minute'"
            )
        if items[0].amount < 1:
            raise ValueError(
                f"rate limit {self.name!r}: window {window!r} must allow at least 1 request"
            )
        return items[0]


class RateLimiter:
    """利用者ごとの回数を、保存先に記録して数え、上限を超えた要求を拒否する。

    直近の窓の中の要求を、1 件ずつの時刻で数える(moving window)。固定の区切りで数える方式は、
    窓の境目で、倍の回数が通ってしまうため。上限は、安全のための仕組みなので、保存先が
    使えないときは、要求を通す(fail-open)。止めると、保存先の障害で、書き込み全体が止まる。

    Args:
        storage: 数えた記録の保存先。本番は Redis。
    """

    def __init__(self, storage: Storage) -> None:
        self._limiter = MovingWindowRateLimiter(storage)

    async def check(self, rule: RateLimit, user_id: UUID) -> None:
        """要求を数え、規則の上限を超えていれば拒否する。

        すべての窓を、数えずに調べ、すべて通ったときだけ、すべての窓に記録する。1 つの窓が
        拒否した要求を、ほかの窓に記録すると、通っていない要求が回数に入ってしまうため。
        複数の窓が拒否したときは、いちばん長い待ち時間を返す。短いほうを返すと、その時間の後の
        再送が、長いほうの窓で、また拒否される。

        保存先の失敗と、`_RATE_LIMIT_TIMEOUT_SECONDS`(0.3 秒)を超える遅れは、要求を通し、
        `rate_limit_unavailable` を記録する。例外のメッセージは、接続 URL を含みうるので、
        記録しない。

        Args:
            rule: 適用する規則。
            user_id: 数える利用者。

        Raises:
            RateLimitExceededError: いずれかの窓の上限を超えたとき。`retry_after_seconds` に、
                すべての窓のうち、いちばん長い待ち秒数が入る。
        """

        key = (rule.name, str(user_id))

        try:
            async with asyncio.timeout(_RATE_LIMIT_TIMEOUT_SECONDS):
                retry_afters: list[int] = []
                for parsed in rule.parsed_windows:
                    # 直近の件数 + 1 > 上限
                    if not await self._limiter.test(parsed, *key):
                        stats = await self._limiter.get_window_stats(parsed, *key)
                        retry_afters.append(max(1, ceil(stats.reset_time - time.time())))
                if retry_afters:
                    retry_after = max(retry_afters)
                    logger.warning(
                        "rate_limit_exceeded",
                        rule=rule.name,
                        user_id=str(user_id),
                        retry_after_seconds=retry_after,
                    )
                    raise RateLimitExceededError(retry_after_seconds=retry_after)

                for parsed in rule.parsed_windows:
                    await self._limiter.hit(parsed, *key)
        except RateLimitExceededError:
            raise
        except Exception as error:
            logger.error("rate_limit_unavailable", rule=rule.name, error_type=type(error).__name__)

    @classmethod
    def from_redis_url(cls, redis_url: str) -> RateLimiter:
        """Redis の URL から、保存先を作って、RateLimiter を作る。

        作るだけでは接続しない。最初の `check` で接続するので、Redis が止まっていても、
        アプリの起動は止まらない。

        Args:
            redis_url: 接続先の `redis://` の URL。

        Returns:
            Redis を保存先にした RateLimiter。
        """

        return cls(RedisStorage(redis_url, implementation="redispy", key_prefix="misura:ratelimit"))
