# 56. 実装ガイド: 処理の滞りの検知

作成: 2027-01-01。ブランチ: `feat/pipeline-health`

## 1. 何を作るか

worker や Redis が静かに止まると、エラーは出ず、Sentry にも何も届かない。api は動くので、記録は保存されるが、整理されないまま溜まる。これに気づけるようにする。

| 見るもの | 気づけること | 見る側 |
|---|---|---|
| `GET /health/pipeline`(新設) | 配送の遅れ、整理が終わらない Capture、api と DB の停止 | Sentry の uptime monitor |
| `recover_stalled_work` からの連絡(check-in) | worker の停止。溜まっている記録が無くても分かる | Sentry の cron monitor |

`/health/pipeline` は、Render の health check には使わない。api を再起動しても、滞りは直らないため。

### `/health/pipeline` の応答

| 状態 | 応答 |
|---|---|
| 正常 | 200 `{"status": "ok", "oldestPendingSeconds": 0, "stalledCaptures": 0}` |
| 滞っている | 503 `{"status": "stalled", "oldestPendingSeconds": 360, "stalledCaptures": 0}` |
| DB に届かない | 503。`/health/ready` と同じ本文 |

次のどちらかで、「滞っている」とする。

| 条件 | 値の理由 |
|---|---|
| 配送の予定(`available_at`)を 5 分過ぎた outbox がある | relay は 5 秒ごとに動く。worker の入れ替えで少し止まっても、5 分は超えない見込み |
| 20 分より前から `pending` か `processing` のままの Capture がある | `recover_stalled_work` が、止まって 10 分たった行を、5 分ごとに拾う。自動で直る途中のものは、知らせない |

## 2. 設計で気をつけること

- **遅れは、`created_at` ではなく `available_at` から測る。** 月の上限で止めた記録の outbox は、来月 1 日まで `pending` のまま待つのが正しい。`on_hold` の Capture も数えない
- **`pending` の Capture も数える。** これまでの設計(39、40)は `processing` だけだった。配送した後に Redis が job を失うと、Capture は `pending`、outbox は `published` で残り、`processing` の件数にも outbox の遅れにも出ない。`recover_stalled_work` も拾わない(5 を参照)
- **DB の関数で、集計した値だけを読む。** api のロールは RLS で利用者の行しか見えず、利用者の居ない監視の呼び出しでは 0 件になる。`security definer` の関数は所有者の権限で動くので、全員の分を数えられる。返すのは秒数と件数だけ。api に RLS を迂回するロールを渡すより、見える範囲が狭い
- **check-in は、SDK の標準機能(`monitor_cron_jobs`)を使う。** 予定(5 分ごと)も SDK が Sentry に送り、監視は最初の連絡で自動で作られる
- **連絡するのは `recover_stalled_work` だけ。** 無料の枠は監視 1 つなので、`run_daily_digest` は外す。以前の案の `relay_outbox_events` は使えない。5 秒ごとに動くが、Sentry の予定は 1 分が最短で、SDK も対象にしない
- **手元の worker は連絡しない。** 毎日止めるので、そのたびに「途切れた」と知らされる。`MISURA_ENVIRONMENT` が `local`(既定)なら送らない

## 3. 直す場所

docstring は、実装のあとにまとめて足す。

### 3-1. migration

```bash
supabase migration new pipeline_backlog
```

```sql
-- 全利用者の処理の滞りを、集計した値だけで返す。
--
-- api のロールは RLS で自分の行しか見えないので、所有者の権限で動かす(security definer)。
-- 返すのは秒数と件数だけで、利用者や記録の内容は返さない。
create function app.pipeline_backlog(stalled_after interval)
returns table (oldest_pending_seconds double precision, stalled_captures bigint)
language sql
stable
security definer
set search_path = ''
as $$
  select
    coalesce(
      (
        select extract(epoch from now() - min(available_at))
        from app.outbox_events
        where status = 'pending' and available_at <= now()
      ),
      0
    )::double precision,
    (
      select count(*)
      from app.captures
      where status in ('pending', 'processing') and updated_at < now() - stalled_after
    );
$$;

revoke all on function app.pipeline_backlog(interval) from public, anon, authenticated;
grant execute on function app.pipeline_backlog(interval) to misura_runtime;
```

- `revoke` は必要。Postgres の関数は、作ると、誰でも呼べる
- `search_path = ''` は、所有者の権限で、別の schema の同じ名前の表を読まされないため
- `captures` に索引は足さない。10 万行で約 32 ms だった(ローカル)

```bash
supabase migration up
```

### 3-2. `api/health.py`

import に足す。

```python
from dataclasses import dataclass
from datetime import timedelta
```

`DATABASE_CHECK_TIMEOUT_SECONDS` の下に足す。

```python
OUTBOX_DELAY_LIMIT = timedelta(minutes=5)
CAPTURE_STALLED_AFTER = timedelta(minutes=20)


@dataclass(frozen=True)
class PipelineBacklog:
    oldest_pending_seconds: float
    stalled_captures: int

    @property
    def is_stalled(self) -> bool:
        return (
            self.oldest_pending_seconds > OUTBOX_DELAY_LIMIT.total_seconds()
            or self.stalled_captures > 0
        )
```

`get_health_ready` の失敗の応答を関数に出し、`/pipeline` でも使う。

```python
    try:
        await check_database()
    except Exception:
        return _database_unavailable()
    return JSONResponse({"status": "ok", "checks": {"database": "ok"}})


@router.get("/pipeline")
async def get_health_pipeline() -> JSONResponse:
    try:
        backlog = await read_pipeline_backlog()
    except Exception:
        return _database_unavailable()
    numbers = {
        "oldestPendingSeconds": round(backlog.oldest_pending_seconds),
        "stalledCaptures": backlog.stalled_captures,
    }
    if backlog.is_stalled:
        logger.warning(
            "pipeline_stalled",
            oldest_pending_seconds=numbers["oldestPendingSeconds"],
            stalled_captures=numbers["stalledCaptures"],
        )
        return JSONResponse(
            status_code=HTTP_503_SERVICE_UNAVAILABLE, content={"status": "stalled", **numbers}
        )
    return JSONResponse({"status": "ok", **numbers})


def _database_unavailable() -> JSONResponse:
    # 認証の無い経路なので、理由は本文に出さず、ログにだけ残す
    logger.warning("database_check_failed", exc_info=True)
    return JSONResponse(
        status_code=HTTP_503_SERVICE_UNAVAILABLE,
        content={"status": "unavailable", "checks": {"database": "unavailable"}},
    )
```

ファイルの最後に足す。

```python
async def read_pipeline_backlog() -> PipelineBacklog:
    async with asyncio.timeout(DATABASE_CHECK_TIMEOUT_SECONDS):
        async with get_engine().connect() as conn:
            result = await conn.execute(
                text(
                    "select oldest_pending_seconds, stalled_captures "
                    "from app.pipeline_backlog(:stalled_after)"
                ),
                {"stalled_after": CAPTURE_STALLED_AFTER},
            )
            row = result.one()
    return PipelineBacklog(
        oldest_pending_seconds=row.oldest_pending_seconds,
        stalled_captures=row.stalled_captures,
    )
```

### 3-3. `core/error_reporting.py`

引数を足す。

```python
def configure_error_reporting(
    *,
    service: str,
    excluded_jobs: Collection[str] = (),
    exclude_cron_jobs: Collection[str] = (),
) -> None:
```

`integrations` の `ArqIntegration()` を置き換える。

```python
            ArqIntegration(
                monitor_cron_jobs=settings.environment != "local",
                exclude_cron_jobs=list(exclude_cron_jobs),
            ),
```

### 3-4. `jobs/main.py`

```python
configure_error_reporting(
    service="worker",
    excluded_jobs={RELAY_OUTBOX_EVENTS_JOB_NAME},
    exclude_cron_jobs={RUN_DAILY_DIGEST_JOB_NAME},
)
```

定期実行を増やすときは、ここにも足す。足さないと、2 つ目の監視が作られ、無料の枠を超える。

## 4. Sentry の設定(デプロイのとき)

外から届く URL が要るので、今は作らない。どちらの監視も、無料の枠は 1 つ。

| 監視 | 作り方 | 設定 |
|---|---|---|
| uptime | Monitors の画面で作る | URL は `https://<api>/health/pipeline`、5 分ごと、3 回続けて失敗したら知らせる(既定) |
| cron | worker の最初の連絡で、自動で作られる | 作られた後に、画面で、待つ時間(check-in margin)を 5 分、知らせるまでの失敗を 2 回にする |

- cron の設定を変える理由: 待つ時間の既定は 1 分。worker の入れ替えが 5 分ごとの時刻に重なると、1 回抜けただけで知らされるおそれがある。SDK が毎回送るのは予定と timezone だけなので、画面で変えた値は上書きされない(Sentry の公開コードで確認)
- Sentry は、エラーの多いホスト名に、uptime monitor を自動で作ることがある。先に枠を使われていたら、消してから作る
- どちらも、メールの通知(Alert)につながっているかを確かめる

## 5. 残る課題

- **配送の後に失われた job は、自動では直らない。** Redis が空になると、`pending` の Capture が残る。この PR で気づけるようになるが、直すには、`recover_stalled_captures` の対象に「配送待ちの outbox が無い、古い `pending`」を足す必要がある。別の PR で行う([57](./57-guide-recover-lost-captures.md))。本番の前の試験(40 の 3-2)は、これが無いと通らない見込み
- digest の滞りは数えない。止まった行には、`recover_stalled_work` が outbox を足し直す。worker が止まっていれば、cron monitor で分かる

## 6. 確認

```bash
cd apps/api
uv run ruff check . && uv run ruff format --check .
uv run pytest -m "not integration"
# 本物の AI を呼ぶテストを除く
uv run pytest -m integration --ignore-glob='*_live.py'
```

実機では、worker を止めて記録を 1 件作り、5 分たつと 503、worker を動かすと 200 に戻ることを見る(戻すと、本物の AI を呼ぶ)。

```bash
curl -i http://localhost:8000/health/pipeline
```

### 完了の条件

- [ ] 配送が 5 分を超えて遅れると、503 になる
- [ ] 20 分より前から整理が終わらない Capture があると、503 になる
- [ ] 来月まで待つ outbox と `on_hold` は、異常にならない
- [ ] api のロールで呼べて、ブラウザのロール(`anon`、`authenticated`)では呼べない
- [ ] `recover_stalled_work` だけが、Sentry に連絡する。手元では連絡しない
- [ ] (デプロイのとき)2 つの監視を設定し、通知のメールが届く
