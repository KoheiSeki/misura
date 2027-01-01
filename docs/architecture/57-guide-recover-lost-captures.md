# 57. 実装ガイド: 失われた job の回復

作成: 2027-01-01。ブランチ: `fix/recover-lost-pending-captures`

## 1. 何を直すか

配送した後に Redis が job を失うと、Capture が `pending` のまま残り、自動では直らない([56](./56-guide-pipeline-health.md) の 5)。`recover_stalled_work` が拾うようにする。

| Redis が空になったときの、Capture の状態 | 今 | 直した後 |
|---|---|---|
| 配送の前(`pending`、outbox も `pending`) | relay が配送する | 同じ |
| 配送した後、始まる前(`pending`、outbox は `published`) | **残る** | 10 分から 15 分で、やり直す |
| 失敗して、再試行を待つ間(`pending`、outbox は `published`) | **残る** | 10 分から 15 分で、やり直す |
| AI の処理中(`processing`) | worker が生きていれば、そのまま終わる。落ちたら、回復が拾う | 同じ |
| 月の上限で停止(`on_hold`) | 来月の予約が DB にある | 同じ |

## 2. 設計で気をつけること

- **配送待ちの outbox がある `pending` は、拾わない。** relay が届ければ処理される。worker が長く止まった後に、予約を重ねないため。digest の回復(`requeue_stalled_reports`)と同じ条件
- **世代は、`processing` の行と同じく 1 進める。** job が失われたのではなく、順番を 10 分以上待っていただけのこともある。世代を進めれば、古い job は何もせずに終わり、AI を 2 回呼ばない
- **更新は 1 回のまま。** 2 つの状態を 1 つの `UPDATE` の条件で選ぶ。migration と索引は要らない。Capture 10 万件(`pending` は 100 件)で、対象を選ぶ問い合わせは約 28 ms だった(ローカル)

## 3. 直す場所

`modules/captures/repository.py` だけ。docstring は、実装のあとにまとめて直す。

import に、`and_` と `OUTBOX_STATUS_PENDING` を足す。

```python
from sqlalchemy import and_, delete, func, insert, or_, select, tuple_, update
```

```python
from misura.modules.outbox.constants import OUTBOX_STATUS_PENDING
```

`recover_stalled_captures` の `stmt` の条件を変える。`.values(...)` から後は、そのまま。

```python
        undelivered = (
            select(OutboxModel.id)
            .where(
                OutboxModel.aggregate_id == CaptureModel.id,
                OutboxModel.status == OUTBOX_STATUS_PENDING,
            )
            .exists()
        )
        stmt = (
            update(CaptureModel)
            .where(
                CaptureModel.updated_at < stalled_before,
                or_(
                    CaptureModel.status == CAPTURE_STATUS_PROCESSING,
                    and_(CaptureModel.status == CAPTURE_STATUS_PENDING, ~undelivered),
                ),
            )
```

## 4. 残る課題

- **回復を何度も繰り返す Capture は、`/health/pipeline` に出ない。** 回復が `updated_at` を今にするので、20 分に届かない。`processing` の行には、前からある動き。繰り返していることは、`stalled_work_recovered` のログでしか分からない。起きるのは、job が毎回失われるか、処理の途中で worker が毎回落ちるとき。本番で見えたら、回数を数えて止める案を考える
- **Redis を空にする試験([40](./40-second-opinion-response.md) の 3-2)は、ステージングで行う**

## 5. 確認

`apps/api` で実行する。

```bash
uv run ruff check . && uv run ruff format --check .
uv run pytest
# 本物の AI を呼ぶテストを除く
uv run pytest -m integration --ignore-glob='*_live.py'
```

### 完了の条件

- [ ] 配送済みで、10 分より前から `pending` の Capture が、次の世代でやり直される
- [ ] 配送待ちの outbox がある `pending` と、10 分たっていない `pending` は、変わらない
- [ ] `on_hold` は、変わらない
