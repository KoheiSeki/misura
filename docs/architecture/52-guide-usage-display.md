# 52. 実装ガイド: AI 使用量の表示

作成: 2026-12-31。ブランチ: `feat/usage-display`

## 1. 何を作るか

設定の「使用量」の画面に、今月 AI を使った回数を出す。記録は [50](./50-guide-ai-usage.md) で済んでいて、この PR は読むだけ。migration は無い。

2026-12-31 に決めたこと:

- 月の上限は、全員同じ 3,000 回。サーバーの設定に置く
- 上限に達したら、記録の整理だけを止め、翌月 1 日に自動で整理する。**止める処理は、次の PR `feat/usage-limit` で作る**(5 節)
- この PR では、上限に達しても何も止まらない。だから「上限に達しました」の文は、まだ出さない

## 2. API

`GET /api/v1/usage`

```json
{
  "data": {
    "periodStart": "2026-12-01",
    "limit": 3000,
    "totalCount": 4,
    "captureCount": 3,
    "digestCount": 0,
    "searchCount": 1
  }
}
```

| 項目 | 数えるもの(`operation`) |
|---|---|
| `captureCount`(記録の整理) | `classify`、`clarify`、`extract_details`、`embed_document` |
| `digestCount`(ダイジェスト) | `review_summary` |
| `searchCount`(検索) | `embed_query` |

- **失敗した呼び出しも数える。** 33 の「回」は、表の 1 行
- **月の始まりは、利用者の timezone の 1 日 0 時。** 終わりは指定しない。未来の行は無いため
- **割合は返さない。** `totalCount` と `limit` から、画面が計算する
- **チャットは返さない。** まだ機能が無い。作るときに足す
- 集計は、画面を開くたびに行う。index `(user_id, created_at)` が効き、1 人の 1 か月は数千行なので、集計の表は作らない

## 3. 直す場所(`apps/api/src/misura`)

下の順に書く。docstring は、実装のあとにまとめて足す。

### 3-1. `core/config.py`

```python
from pydantic import Field, SecretStr

    ai_monthly_call_limit: int = Field(default=3000, ge=1)
```

環境変数は `MISURA_AI_MONTHLY_CALL_LIMIT`。0 以下は、割合を計算できないので、起動時に失敗させる。

### 3-2. `core/timezone.py`

```python
def local_month_start(now: datetime, *, timezone: str) -> date:
    return to_local(now, timezone=timezone).date().replace(day=1)
```

UTC の 12 月 31 日 15 時は、日本では 1 月 1 日 0 時なので、1 月 1 日を返す。

### 3-3. `modules/usage/types.py`(新規)

```python
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, slots=True)
class MonthlyUsage:
    period_start: date
    limit: int
    capture_count: int
    digest_count: int
    search_count: int

    @property
    def total_count(self) -> int:
        return self.capture_count + self.digest_count + self.search_count
```

### 3-4. `modules/usage/repository.py`(新規)

```python
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from misura.modules.usage.models import AiUsageEventModel


class UsageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def count_by_operation(self, user_id: UUID, *, since: datetime) -> dict[str, int]:
        stmt = (
            select(AiUsageEventModel.operation, func.count())
            .where(
                AiUsageEventModel.user_id == user_id,
                AiUsageEventModel.created_at >= since,
            )
            .group_by(AiUsageEventModel.operation)
        )
        rows = (await self._session.execute(stmt)).all()
        return {operation: count for operation, count in rows}
```

RLS でも自分の行だけになるが、ほかの repository と同じく `user_id` でも絞る。index を使うためにも要る。

### 3-5. `modules/usage/service.py`(新規)

```python
from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from misura.ai.usage import (
    AI_OPERATION_CLARIFY,
    AI_OPERATION_CLASSIFY,
    AI_OPERATION_EMBED_DOCUMENT,
    AI_OPERATION_EMBED_QUERY,
    AI_OPERATION_EXTRACT_DETAILS,
    AI_OPERATION_REVIEW_SUMMARY,
)
from misura.core.timezone import local_day_start, local_month_start, utc_now
from misura.modules.profiles.repository import ProfileRepository
from misura.modules.usage.repository import UsageRepository
from misura.modules.usage.types import MonthlyUsage

_CAPTURE_OPERATIONS = (
    AI_OPERATION_CLASSIFY,
    AI_OPERATION_CLARIFY,
    AI_OPERATION_EXTRACT_DETAILS,
    AI_OPERATION_EMBED_DOCUMENT,
)


class UsageService:
    def __init__(
        self,
        *,
        usage: UsageRepository,
        profiles: ProfileRepository,
        monthly_limit: int,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._usage = usage
        self._profiles = profiles
        self._monthly_limit = monthly_limit
        self._clock = clock

    async def get_monthly_usage(self, user_id: UUID) -> MonthlyUsage:
        timezone = await self._profiles.get_timezone(user_id)
        period_start = local_month_start(self._clock(), timezone=timezone)
        counts = await self._usage.count_by_operation(
            user_id, since=local_day_start(period_start, timezone=timezone)
        )
        return MonthlyUsage(
            period_start=period_start,
            limit=self._monthly_limit,
            capture_count=sum(counts.get(operation, 0) for operation in _CAPTURE_OPERATIONS),
            digest_count=counts.get(AI_OPERATION_REVIEW_SUMMARY, 0),
            search_count=counts.get(AI_OPERATION_EMBED_QUERY, 0),
        )
```

`monthly_limit` は、service の中で設定を読まず、router から渡す。service が、環境の設定を知らずに済む。

### 3-6. `modules/usage/schemas.py`(新規)

```python
from datetime import date

from misura.core.models import ApiModel


class MonthlyUsageResponse(ApiModel):
    period_start: date
    limit: int
    total_count: int
    capture_count: int
    digest_count: int
    search_count: int
```

### 3-7. `modules/usage/router.py`(新規)

```python
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from misura.api.dependencies import RateLimited, get_principal, get_user_session
from misura.api.openapi import problem_responses
from misura.api.rate_limits import DEFAULT
from misura.api.schemas import ApiResponse
from misura.auth.principal import Principal
from misura.core.config import get_settings
from misura.modules.profiles.repository import ProfileRepository
from misura.modules.usage.repository import UsageRepository
from misura.modules.usage.schemas import MonthlyUsageResponse
from misura.modules.usage.service import UsageService

router = APIRouter(prefix="/usage", tags=["usage"])


def _get_usage_service(session: AsyncSession = Depends(get_user_session)) -> UsageService:
    return UsageService(
        usage=UsageRepository(session=session),
        profiles=ProfileRepository(session=session),
        monthly_limit=get_settings().ai_monthly_call_limit,
    )


@router.get(
    "",
    operation_id="getMonthlyUsage",
    response_model=ApiResponse[MonthlyUsageResponse],
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    ),
    dependencies=[Depends(RateLimited(rule=DEFAULT))],
)
async def get_monthly_usage(
    principal: Principal = Depends(get_principal),
    service: UsageService = Depends(_get_usage_service),
):
    usage = await service.get_monthly_usage(principal.user_id)
    return ApiResponse(
        data=MonthlyUsageResponse(
            period_start=usage.period_start,
            limit=usage.limit,
            total_count=usage.total_count,
            capture_count=usage.capture_count,
            digest_count=usage.digest_count,
            search_count=usage.search_count,
        )
    )
```

### 3-8. `api/main.py`

```python
from misura.modules.usage.router import router as usage_router

    app.include_router(usage_router, prefix="/api/v1")
```

最後に `just openapi` で、OpenAPI と TypeScript の client を作り直す。

## 4. 画面(`apps/web`)

API の実装のあとに作る。見本は [33 の画面集](./33-week10-5-ui-screens.html) の「中 3. 使用量」。

```text
‹ 設定
使用量

今月 / 12月1日から
41%                         ← 明朝 36px
[████████░░░░░░░░░░░░]
1,240 回 / 上限 3,000 回

内訳
記録の整理    [██████████]  1,000
ダイジェスト  [          ]      4
検索          [██        ]    236
```

- 設定の一覧の「使用量」を、押せる行にする。右に「今月 41%」を出す。使用量を読めないときは、右の文字だけを省き、設定の画面は出す
- 割合は、小数を切り捨てる。1 回でも使っていれば「1% 未満」、100% を超えたら「100%」と出す。回数は、そのまま出す
- 内訳の棒は、いちばん多い項目を満杯にした、長さの比べ合い。上限との比ではない
- 見本の「上限に近づくと、通知」は、通知の機能がまだ無いので出さない

## 5. 次の PR(`feat/usage-limit`)で作ること

| 処理 | 上限に達したとき |
|---|---|
| 記録の保存 | 続ける |
| 記録の整理(返信、やり直しも) | 止めて、翌月 1 日に自動で行う |
| 週の振り返り | 作る。要約の文は、定型文(`SUMMARY_FALLBACK_TEXT`)にする |
| 検索 | 止めない。回数には数える |

- worker が、AI を呼ぶ前に今月の回数を数える。達していれば、記録を新しい状態 `on_hold`(未整理)にし、outbox に、`available_at` を翌月 1 日 0 時(利用者の timezone)にした行を足す。relay は、`available_at` を過ぎた行だけを配送するので、再開のための定期処理は要らない
- 状態を `pending` のままにしないのは、画面が処理中と見なして、確認し続けるため
- 数えるのは処理の始めの 1 回だけ。上限を数回超えることは許す
- 画面に「今月の上限に達しました。来月 1 日に戻ります」を出す

## 6. 確認

2026-12-31 に、3 節のコードを一時的に置いて確かめた。`src/` には残していない。

- ローカルの DB と RLS が効くロールで、合計 4 回(記録の整理 3、検索 1)が返った。行の無い利用者には 0 が返った
- ruff、ty、既存の単体テストが通った

2026-12-31 に、画面も実際に開いて確かめた。使用量の画面の回数と内訳が、`app.ai_usage_events` の行数と同じだった。

**注意:** 検索の画面(`/captures?q=...`)を開いたまま web のコードを変えると、`next dev` が画面を読み直し、そのたびに検索語の embedding を本物の API に送る。開発中は、検索の画面を開いたままにしない。

### 完了の条件

- [x] 月の境界(利用者の timezone)、内訳の対応、ほかの利用者の行を数えないことを、テストで確かめる
- [x] すべての `AiOperation` が、内訳のどれか 1 つに入ることを、テストで確かめる。処理の種類を足したときに、数え漏らさないため
- [x] 単体テスト、integration テスト、`ruff check`、`ruff format --check`、`ty check` が通る
- [x] 画面で、表の行数と同じ回数が出る
