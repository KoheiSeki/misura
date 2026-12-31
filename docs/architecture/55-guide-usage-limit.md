# 55. 実装ガイド: AI 使用量の上限での停止

作成: 2027-01-01。ブランチ: `feat/usage-limit`

## 1. 何を作るか

今月 AI を呼んだ回数が上限(`ai_monthly_call_limit`、3,000 回)に達したら、記録の整理を止め、翌月 1 日に自動で再開する。方針は [52 の 5](./52-guide-usage-display.md#5-次の-prfeatusage-limitで作ること) で決めたもの。

| 処理 | 上限に達したとき |
|---|---|
| 記録の保存 | 続ける |
| 記録の整理(返信、やり直しも) | 止めて、翌月 1 日に自動で行う |
| 週の振り返り | 作る。要約の文だけ、定型文にする |
| 検索 | 止めない。回数には数える |

## 2. 仕組み

```
job が記録を引き受ける(pending → processing)
  └ 今月の回数を数える
      ├ 上限より少ない → これまでどおり AI で整理する
      └ 上限に達した
          ├ 記録を on_hold にし、世代を 1 つ進める
          └ outbox に、その世代の行を足す(available_at = 翌月 1 日 0 時)
                └ 翌月、relay が配送 → job が on_hold の記録を引き受ける
```

- **数えるのは、引き受けた後、同じ transaction の中。** 重複した job は引き受けの時点で負けるので、止める処理が 2 回走らない。transaction を分けると、間で落ちたときに `processing` のまま残る
- **世代を進める。** 止める前の job が重複して届いても、世代が合わず、何もしない。やり直しや返信と同じ扱い
- **`CaptureService` は、使用量を知らない。** 数えて判断するのは job。service は「いつまで止めるか」だけを受け取る
- **回復(`recover_stalled_work`)は直さなくてよい。** `processing` の行だけを戻すので、`on_hold` には触れない

### `on_hold` の記録にできること

| 操作 | どうなるか |
|---|---|
| 本文の編集 | できる。翌月、新しい本文で整理する |
| 削除 | できる。待っている outbox の行も一緒に消える(今の実装のまま) |
| やり直し | できない(`failed` だけ)。翌月に自動で動くため |
| 返信 | できない(聞き返しを待つ `completed` だけ)。返信した直後に止まった記録も、返信の文は保存済みで、翌月に使う |

### 知っておくこと

- **設定で上限を上げても、すでに止めた記録は、翌月まで動かない。** 再開の時刻は、止めたときに決めるため
- 再試行(2 回目、3 回目)でも、始めに数える。1 回目の途中で上限に達したら、2 回目で止まる
- 上限を数回超えることがある(1 件の処理の途中では止めない)
- 整理が終わっていない記録は、検索に出ない。`pending` と同じ

## 3. 直す場所

docstring は、実装のあとにまとめて足す。

### 3-1. migration

`supabase migration new capture_on_hold` で作る。

```sql
alter table app.captures
  drop constraint ck_captures__status;

alter table app.captures
  add constraint ck_captures__status
  check (status in ('pending', 'processing', 'on_hold', 'completed', 'failed'));
```

`supabase migration up` で当てる。

### 3-2. `modules/captures/constants.py`

```python
CAPTURE_STATUS_ON_HOLD = "on_hold"
```

### 3-3. `core/timezone.py`

`timedelta` の import を足す。32 日足せば、どの月の 1 日からでも、必ず次の月に入る。

```python
def next_month_start(month_start: date) -> date:
    return (month_start + timedelta(days=32)).replace(day=1)
```

### 3-4. `modules/usage/types.py`

`MonthlyUsage` に、`period_start` の次のフィールドと、property を足す。

```python
    resets_at: datetime
```

```python
    @property
    def is_limit_reached(self) -> bool:
        return self.total_count >= self.limit
```

`resets_at` は、回数が 0 に戻る瞬間(翌月 1 日 0 時)。API の応答には足さない。

### 3-5. `modules/usage/service.py`

`get_monthly_usage` の `MonthlyUsage(...)` に足す。

```python
            resets_at=local_day_start(next_month_start(period_start), timezone=timezone),
```

### 3-6. `modules/usage/factory.py`(新規)と `router.py`

`UsageService` を組み立てる場所が、router と 2 つの job の 3 か所になるので、1 つにまとめる。

```python
def build_usage_service(session: AsyncSession) -> UsageService:
    return UsageService(
        usage=UsageRepository(session=session),
        profiles=ProfileRepository(session=session),
        monthly_limit=get_settings().ai_monthly_call_limit,
    )
```

`router.py` の `_get_usage_service` は、`return build_usage_service(session)` だけにし、使わなくなった import を消す。

### 3-7. `modules/captures/repository.py`

`update_capture` の条件に足す。

```python
                CaptureModel.status.in_(
                    [CAPTURE_STATUS_PENDING, CAPTURE_STATUS_ON_HOLD, CAPTURE_STATUS_FAILED]
                ),
```

`_processing_outbox` に、配送を始める時刻の引数を足す。省略すると、DB の既定値(`now()`)が入り、すぐに配送される。今の 4 か所の呼び出しは、変えなくてよい。

```python
def _processing_outbox(
    *,
    outbox_id: UUID,
    user_id: UUID,
    capture_id: UUID,
    processing_generation: int,
    available_at: datetime | None = None,
) -> OutboxModel:
    return OutboxModel(
        # 今の項目は、そのまま
        available_at=available_at,
    )
```

新しいメソッドを足す(`retry_failed_capture` の後)。

```python
    async def hold_capture(
        self, *, capture_id: UUID, processing_generation: int, until: datetime, outbox_id: UUID
    ) -> bool:
        stmt = (
            update(CaptureModel)
            .where(
                CaptureModel.id == capture_id,
                CaptureModel.status == CAPTURE_STATUS_PROCESSING,
                CaptureModel.processing_generation == processing_generation,
            )
            .values(
                status=CAPTURE_STATUS_ON_HOLD,
                processing_generation=CaptureModel.processing_generation + 1,
                updated_at=func.now(),
            )
            .returning(CaptureModel)
        )
        row = await self._session.scalar(stmt)
        if row is None:
            return False

        outbox = _processing_outbox(
            outbox_id=outbox_id,
            user_id=row.user_id,
            capture_id=row.id,
            processing_generation=row.processing_generation,
            available_at=until,
        )
        self._session.add(outbox)
        await self._session.flush()
        return True
```

### 3-8. `modules/captures/service.py`

`claim_capture` の `expected_statuses` に足す。

```python
            expected_statuses=(CAPTURE_STATUS_PENDING, CAPTURE_STATUS_ON_HOLD),
```

新しいメソッドを足す(`complete_capture` の前)。

```python
    async def hold_capture(self, capture_input: CaptureProcessingInput, *, until: datetime) -> None:
        await self._repository.hold_capture(
            capture_id=capture_input.capture_id,
            processing_generation=capture_input.processing_generation,
            until=until,
            outbox_id=uuid7(),
        )
```

`_FAILABLE` には足さない。止めた記録を `failed` にする場面が無いため。

### 3-9. `jobs/process_capture_job.py`

最初の transaction を直す。`recorder = ...` から後は、そのまま。

```python
            async with session_scope() as session:
                service = _service(session)
                claimed = await service.claim_capture(capture_id, processing_generation)
                if claimed is None:
                    return
                usage = await build_usage_service(session).get_monthly_usage(claimed.user_id)
                if usage.is_limit_reached:
                    await service.hold_capture(claimed, until=usage.resets_at)
                    return
```

### 3-10. `modules/digests/composer.py`

`DigestComposer.__init__` の `summarizer` を `ReviewSummarizer | None` にする。`compose` の、記録が 0 件の分岐の後に足す。

```python
        if self._summarizer is None:
            content = build_weekly_content(stats=review.stats, summary=SUMMARY_FALLBACK_TEXT)
            return DigestCompletion(content=content, summary_model=None)
```

### 3-11. `jobs/generate_digest_report_job.py`

`prepared` を読む transaction の最後で数え、上限なら要約器を渡さない。

```python
                if prepared is None:
                    return
                usage = await build_usage_service(session).get_monthly_usage(prepared.user_id)
            summarizer = (
                None
                if usage.is_limit_reached
                else build_review_summarizer(DbAiCallRecorder(prepared.user_id))
            )
            composer = DigestComposer(summarizer=summarizer)
```

## 4. 画面(`apps/web`)

- 記録の一覧と詳細に、`on_hold` の状態の文「来月 1 日に整理」を出す
- 使用量の画面に、上限に達したときの文「今月の上限に達しました。来月 1 日に戻ります」を出す
- `on_hold` の間は、状態を確認し続けない

## 5. 確認

```bash
cd apps/api
uv run ruff check . && uv run ruff format --check .
uv run pytest -m "not integration"
# 本物の AI を呼ぶテストを除く
uv run pytest -m integration --ignore-glob='*_live.py'
```

### 完了の条件

- [x] 上限に達すると、AI を呼ばずに `on_hold` になる
- [x] 翌月 1 日 0 時(利用者の timezone)まで、relay が配送しない
- [x] 翌月の job で、`completed` になる
- [x] 止まっている間も、本文の編集と削除ができる
- [x] 上限でも、週の振り返りができる
