# ガイド: トランザクション境界の見直し(着手順序 2b2)

2026-12-22。ブランチは `refactor/short-capture-transactions`。**2026-12-24 に、capture と digest の実装を終えた**(実際の worker での確認と、PR は、これから)。[38](./38-production-infrastructure.md) の着手順序の 2b2 にあたる。このガイドは、**背景、技術の説明、設計、作業の手順、確認すること**をまとめる。`src/` は、これまでどおり、あなたが書く。私は、RED のテストと、計画、レビューを出す。ガイドの形は、[テンプレート](../templates/guide-template.md)に従う。

この内容は、もとは [41](./41-guide-db-connection-for-pooler.md) の 3-6 に書いた。別の PR になる作業なので、専用のガイドに移し、コードを読み直して、設計を具体にした。

## 0. このガイドの読み方

- **1 と 2 は、背景と技術の説明。** 作業の前に、読む。
- **3 が、設計。** 状態の遷移、3 つのトランザクション、失敗したときの動き、digest の扱い。
- **4 が、作業の手順とテスト。** 5 は、完了のチェックリスト。6 は、つまずいたときの症状。7 は、用語集。
- 確かめていないことは、「未確認」と書く。**41 の 8 節(E4 と E5)の実験の結果は、9 節に移した。**
- **訂正:** 41 の 3-6 は、digest の job を「capture と同じ形」と書いていた。コードを読み直すと、**digest は、状態が違い、問題の半分(復旧が効かないこと)は、当てはまらない**。3-7 に、正しい内容を書く。

## 1. 背景

### 1-1. なぜ、この作業をするのか

- **Capture が、`pending` のまま、誰にも拾われなくなる場合がある。** Redis が空になる(Render の Free の Key Value は、再起動で消える。38 の 4-3)と、job が失われる。復旧の仕組み(`recover_stalled_work`)は、`processing` のまま止まった行だけを拾う。ところが、今の実装では、`processing` が、他から見えない。結果として、Capture は `pending`、outbox は `published` のまま、永久に残る(1-3 の問題 2)。
- **AI の待ちの間、DB の接続と行ロックを握り続ける。** 1 つの job で数秒から数十秒。worker の同時実行が増えると、アプリ側のプール(1 プロセス最大 5 本)を使い切り、api の問い合わせまで待たされる(問題 1)。
- **38、39、40 に書いた「Redis が空になっても、10 分後に拾い直される」は、今の実装では成り立たない**(3 つの文書に、訂正を入れた)。この作業で、成り立つようにする。
- **RLS(2c)の前に入れる。** RLS は、トランザクションごとに `set_config('app.user_id', …, true)` を呼ぶ。短く、整ったトランザクションの上で、ロールを分けるほうが、確かめやすい。

### 1-2. 今の実装(コードで確認した)

| ファイル | 内容 |
| --- | --- |
| `jobs/process_capture_job.py` | `session_scope()` を **1 回**開き、`CaptureService.process_capture` を呼ぶ。失敗したら、最終試行でなければ `Retry`(指数バックオフ)。最終試行は、**別の** `session_scope()` で `mark_processing_failed` を呼び、例外を再送出する |
| `modules/captures/service.py` の `process_capture` | 次の順で、1 つのトランザクションの中で実行する。(1) `get_by_capture_id` で読む。世代が違う、または `completed` か `failed` なら戻る。(2) `update_processing_status`(`pending` から `processing`。条件つき更新)。(3) 分類(Jev)。(4) 確認質問の生成(LLM。route が確認のときだけ)。(5) タイムゾーンの取得(リマインダーのときだけ)。(6) シナリオの組み立て(DB を使わない)。(7) embedding(同じ本文の embedding が保存済みなら、作らない。有無の確認は DB)。(8) `complete_capture_classification`(`processing` で、世代が一致するときだけ `completed`)。(9) `save_capture_terms` |
| `modules/captures/service.py` の `mark_processing_failed` | `update_processing_status` を、**期待する状態 `pending`** から `failed` へ。世代が一致するときだけ |
| `modules/captures/repository.py` の `update_processing_status` | `UPDATE … WHERE id = … AND status = 期待 AND processing_generation = … RETURNING id`。更新したら `True` |
| `modules/captures/repository.py` の `recover_stalled_captures` | `status = processing` で `updated_at < stalled_before` の行を、`pending` に戻し、`processing_generation` を 1 増やし、その世代の outbox を足す |
| `jobs/recover_stalled_work.py` | arq の cron(5 分ごと)。`STALLED_AFTER = 10 分`。capture の回復と、digest の再依頼を、1 つの session で行う |
| `jobs/generate_digest_report_job.py` と `modules/digests/service.py` の `generate_report` | `session_scope()` を 1 回開き、行を読み、中身を作り、`complete_report`。**weekly は、中で LLM(要約)を呼ぶ。daily は、LLM を使わない**。digest の状態は `pending`、`ready`、`failed` だけで、`processing` が無い |
| `modules/digests/repository.py` の `requeue_stalled_reports` | `pending` のまま `STALLED_AFTER` より古い行に、未配送の outbox が無ければ、outbox を足す。世代は無く、状態も変えない |
| `db/session.py` | `session_scope()`: 正常に終われば `commit`、例外なら `rollback`。サービスとリポジトリは `commit` しない(`flush` まで)。**この約束は、保つ** |

### 1-3. 問題の整理

**問題 1: AI の待ちの間、接続と行ロックを握り続ける。**
`process_capture` の (2) で行ロックを取り、(8) の commit まで、握る。(3) から (7) の外部 API の待ちが、その間に入る。SQLAlchemy の `AsyncSession` は、最初の SQL で接続を借り(autobegin)、commit まで返さない(2-1)。ローカルで測ると、50 個の job(各 2 秒の待ち)で、待ちをトランザクションの中に置くと 6.8 秒、外に置くと 3.5 秒だった(9 節の E4)。

**問題 2: `recover_stalled_work` が、capture には効かない(重要)。**
`recover_stalled_captures` は `processing` の行だけを拾う。ところが、`processing` への更新は、(2) で行うのに、commit は (8) のあと。他の接続からは、更新前の `pending` に見える。worker が途中で落ちると、rollback されて `pending` に戻る。**`processing` のまま残ることは、無い。** arq の job が Redis に残っていれば、arq が同じ job を再実行する(arq のソースで確認した: job は、完了するまでキューに残り、実行中の印は、時間で消える)。しかし、Redis が空になると、job が失われ、誰も拾わない。本物の `process_capture` を動かして確かめた(9 節の E5): 分類の最中に、別の接続から見えた状態は `pending`。worker の接続は `idle in transaction` で、直前の文は、行ロックを取る `UPDATE`。

**問題 3: 設計を変えると、`mark_processing_failed` が、動かなくなる。**
今の `mark_processing_failed` は、期待する状態が `pending`。今は、失敗すると rollback で `pending` に戻るので、これで動く。トランザクションを分けると、失敗したときの状態は `processing` なので、`pending` を期待する更新は、何も更新しない。**`processing` からも `failed` にできるように、直す必要がある**(3-4。最終試行で claim 自体が失敗したときは、`pending` のままなので、`pending` からも `failed` にできるようにする)。

## 2. 技術の説明

### 2-1. トランザクションと、AsyncSession の autobegin

- **トランザクション:** 複数の SQL を、「全部成功するか、全部無かったことになるか」の単位にする仕組み。`commit` で確定し、`rollback` で取り消す。
- **見え方:** PostgreSQL の既定(READ COMMITTED)では、**commit されるまで、他の接続からは、変更が見えない**。トランザクションの中の本人からは、見える。
- **行ロック:** `UPDATE` した行は、commit か rollback まで、他の接続の `UPDATE` を待たせる。長いトランザクションは、ロックを長く握る。
- **autobegin:** SQLAlchemy の `AsyncSession` は、最初の SQL で、プールから接続を借り、トランザクションを自動で始める。`commit`、`rollback`、`close` まで、接続を返さない。AI の呼び出しが、この間に入ると、その待ち時間、接続が遊ぶ。

試せる例(2 つの接続で):

```sql
-- 接続 A
begin; update app.captures set status = 'processing' where id = '…';
-- 接続 B(A の commit 前)
select status from app.captures where id = '…';   -- 'pending'(更新前の値が見える)
```

### 2-2. 条件つき更新(CAS)と、claim

- **CAS(compare-and-set):** 「状態が期待どおりのときだけ、更新する」。SQL では `UPDATE … WHERE status = 'pending' … RETURNING id`。更新した行があれば成功、無ければ、他の誰かが先に進めた。
- **claim:** CAS で、仕事の所有権を取ること。複数の job が同じ Capture に届いても(at-least-once。2-4)、`pending` から `processing` に進めるのは、1 つだけ。残りは、何もせずに戻る。
- **このプロジェクトでは:** `update_processing_status` が CAS。重複の防止は、今も、この仕組みが担う。変わるのは、**claim を、すぐ commit する**こと。commit すれば、他の job と、回復の仕組みから、`processing` が見える。

### 2-3. 世代(processing_generation)

- Capture は、`processing_generation`(整数)を持つ。job の引数にも、同じ世代が入る。
- **古い世代の job の書き込みを、無効にする**ための仕組み。更新の条件に、世代を入れる。
- 回復(`recover_stalled_captures`)と、利用者の再試行(`retry_failed_capture`)が、世代を 1 増やして、新しい job を予約する。止まったと見なした job が、実は遅れて動いていても、世代が合わず、何も変えない。

### 2-4. arq の再試行と、at-least-once

- **at-least-once:** 「少なくとも 1 回は届く」。同じ job が、2 回以上届くことがある。届かないことは、Redis が空になる場合を除いて、無い。
- arq の job は、完了するまで Redis にある。実行中は、`in_progress` の印が付き、**時間で消える**。消えると、別の worker が拾い、`job_try` が増える。`max_tries` を超えると、実行されない。
- `Retry(defer=秒)` を送出すると、arq が、その秒数のあとに、同じ job をもう一度実行する。
- **Redis が空になると、job は失われる。** DB に残るのは、outbox の行(`published`)と、Capture(`pending`)だけ。

### 2-5. outbox と、回復の役割

- **outbox:** 「あとで job にする」予約を、DB の行として、業務の更新と同じトランザクションで書く。別の job(relay)が、5 秒ごとに、未配送の行を Redis に載せる。DB が真実で、Redis は配送の手段。
- **回復(`recover_stalled_work`):** worker が落ちる、job が失われるなどで、止まった仕事を、DB の状態を見て、拾い直す。**拾えるのは、状態が DB に見えているものだけ。** そのため、`processing` を commit して見せることが、回復の前提になる。

### 2-6. 外部の呼び出しを、トランザクションの外に置く

- 外部 API(AI)は、遅く、失敗しうる。**トランザクションの中に置くと、その間、接続とロックを握り、失敗すると、rollback で、それまでの更新も失う。**
- 外に出すと、**途中の状態**(`processing`)が、commit されて残る。そのため、失敗したときの**後始末**(`pending` に戻す、`failed` にする)を、設計する必要がある(3-3)。
- このパターンは、「トランザクションを短く保つ」「外部の呼び出しは、トランザクションの外」という、一般的な原則。補償(後始末)は、サーガの考え方に近い。

## 3. 設計

### 3-1. 状態の遷移

```
                  claim(tx1)                     complete(tx2)
   pending ───────────────────▶ processing ───────────────────▶ completed
     ▲                              │  │
     │  release(失敗、非最終。同じ世代)│  │ 最終試行の失敗
     └──────────────────────────────┘  └──────────────▶ failed
     ▲                              │
     │  recover(10 分、世代 +1、outbox 追加)
     └──────────────────────────────┘
```

- **claim:** `pending` から `processing`(同じ世代。CAS)。commit する。
- **complete:** `processing` から `completed`(世代が一致するときだけ)。
- **release:** 失敗して、再試行が残っているときだけ、`processing` から `pending`(**同じ世代**)。arq の再試行が、また claim できるようにする。
- **fail:** 最終試行の失敗で、`processing` から `failed`。
- **recover:** worker が落ちて、`processing` のまま `STALLED_AFTER` が過ぎた行を、世代 +1 の `pending` に戻し、outbox を足す(今のコードのまま)。

### 3-2. 3 つのトランザクション(capture)

```
tx1: claim     pending → processing を commit
               あわせて、AI の入力を読む: raw_text、user_id、
               timezone、同じ本文の embedding の有無
(外部 API: 接続なし、ロックなし)
  分類 → 確認質問(必要なとき)→ シナリオの組み立て → embedding(必要なとき)
tx2: complete  complete_capture_classification + save_capture_terms を commit
失敗したとき:
tx3: release   非最終: processing → pending(同じ世代)を commit。そのあと Retry を送出
     fail      最終  : processing → failed を commit。そのあと例外を再送出
```

**tx2 と tx3 は、AI の結果によって、どちらか一方だけが走る。** 1 回の実行で開くトランザクションは、成功なら tx1 と tx2、失敗なら tx1 と tx3 の、実質 2 つ。tx3(後始末)を別にするのは、失敗した処理と同じ session には、書けないため(`session_scope()` は、例外で rollback して session を閉じる。complete の書き込み自体が失敗したときも、tx2 は rollback 済み)。今の `process_capture_job` が、最終試行の `failed` を別の session で書くのと、同じ理由。

**ポイント: AI の処理の間に、DB を使わない。** 今の `process_capture` には、AI の途中に DB の読み出しが 2 つある(タイムゾーンと、embedding の有無)。**この 2 つを、tx1 で先に読む**。タイムゾーンは、リマインダーのときだけ要るが、読みは軽いので、常に読む。これで、AI の処理は、DB を使わない純粋な処理になる。

### 3-3. 失敗したときの動き

| 状況 | 状態 | 誰が進めるか |
| --- | --- | --- |
| 正常 | `pending` → `processing` → `completed` | job |
| AI が失敗(非最終) | `processing` → `pending`(同じ世代) → `Retry` | job(release)。arq が再実行し、また claim |
| AI が失敗(最終) | `processing` → `failed` | job(fail) |
| release の書き込み自体が失敗(DB の障害など) | `processing` のまま | 回復が、10 分後に、世代 +1 の `pending` に戻す |
| worker が AI の途中で落ちる | `processing` のまま | 回復が、10 分後に、世代 +1 の `pending` に戻す。Redis が空でも、動く |
| 遅れて動いていた job が、回復のあとに complete する | 世代が合わず、更新されない | なし(結果は捨てる。AI の費用は、無駄になる) |
| 最終試行で、claim の書き込み自体が失敗 | `pending` のまま | job が、`failed` にする(`pending` からも `failed` にできる)。しないと、回復の対象にならず、利用者も再試行できないまま残る |
| 重複した job | claim の CAS が 0 行 | なし(何もせずに戻る) |

**振る舞いの変化(トレードオフ):** 今は、worker が落ちて Redis に job が残っていれば、arq が、すぐ(job のタイムアウトのあと)再実行する。分けたあとは、その再実行は、claim が失敗して、何もしない(状態が `processing`)。**回復を待つ**(最大で、`STALLED_AFTER` の 10 分と、cron の間隔 5 分で、約 15 分)。代わりに、Redis が空でも、拾い直される。頻度は低く、許容できると考える。気になれば、`STALLED_AFTER` を縮める(AI のタイムアウト 30 秒より、十分に長い範囲で)。

### 3-4. サービスの API(案)

「サービスは、トランザクションを持たず、commit は、呼び出し側(`session_scope`)が行う」という、今の約束を保つ。

**AI の処理を、DB を持たない別の部品に分ける(推奨)。** 今の `CaptureService` は、コンストラクタで、`session`、`repository`、`classifier`、`generator`、`embedder`、`profiles` を持つ。AI の処理を、`classifier`、`generator`、`embedder` だけを持つ部品(例: `CaptureAnalyzer`)に出すと、**「AI の間に、DB を使わない」ことが、構造で保証される**(リポジトリを持たないので、使えない)。

| 部品 | メソッド | 内容 |
| --- | --- | --- |
| `CaptureService` | `claim_capture(capture_id, generation) -> CaptureProcessingInput \| None` | tx1。世代と状態を確かめ、CAS で `processing` にし、AI の入力を読んで返す。進めなければ `None`。**CAS に負けたときは、入力を読まない**(重複した job が、無駄に読まない) |
| `CaptureAnalyzer`(新規。DB なし。`modules/captures/analysis.py`) | `analyze(input) -> CaptureAnalysis` | 分類、確認質問、シナリオ、embedding。入力と出力は、dataclass。コンストラクタは `classifier`、`generator`、`embedder`、`clock`(リポジトリも session も受け取らない) |
| `CaptureService` | `complete_capture(input, analysis) -> bool` | tx2。`complete_capture_classification` と `save_capture_terms`。世代が合わなければ、何も保存せず `False` |
| `CaptureService` | `release_for_retry(capture_id, generation)` | `processing` から `pending`(同じ世代)。世代が違う行や、完了済みの行には触れない |
| `CaptureService` | `mark_processing_failed(capture_id, generation)` | **`processing` からも、`pending` からも `failed` にする**(世代が一致するときだけ)。完了済み、失敗済みには触れない |
| `CaptureService` のコンストラクタ | `CaptureService(session, repository, embedder, profiles, *, clock, tokenize, ...)` | **`classifier` と `generator` を外す**(解析器に移る)。`embedder` は、検索の検索語の embedding に使うので残す |

`CaptureProcessingInput` は、`capture_id`、`user_id`、`raw_text`、`processing_generation`、`timezone`、`has_same_content_embedding`。`CaptureAnalysis` は、`category`、`route`、`urgency_score`、`confidence`、`question_version`、`clarification_text`、`scenario`、`embedding`。どちらも `modules/captures/analysis.py` にある、値だけの dataclass(`urgency` と `policy_version` は、AI の結果ではないので、`complete_capture` が足す)。

**job の形(案):**

```python
async with session_scope() as session:               # tx1
    input = await build_service(session).claim_capture(capture_id, generation)
if input is None:
    return                                           # 重複、または古い世代
try:
    analysis = await analyzer.analyze(input)         # DB なし
    async with session_scope() as session:           # tx2
        await build_service(session).complete_capture(input, analysis)
except Exception as error:
    ...                                              # tx3: release または fail、そのあと Retry か再送出
```

### 3-5. 再試行(job)

- 非最終: **まず release(別の session)、そのあと `Retry`**。release を先にしないと、再試行が claim できない。release が失敗したら、`Retry` は送出するが、行は `processing` のまま。回復が拾う(3-3 の表)。
- 最終: fail(別の session)、そのあと、例外を再送出。今と同じ。
- `attempt > max` の防御的な早期 return は、そのまま残す。

### 3-6. 回復(`recover_stalled_work`)

**コードは、変えない。** `processing` が commit されて見えるようになるので、今のコードが、意図どおりに動く。確認するテストを足す(4-2)。

### 3-7. digest の job(capture とは、形が違う)

- **状態は `pending`、`ready`、`failed` だけ。** 復旧は、`requeue_stalled_reports` が、`pending` のまま止まった行に、outbox を足す(世代なし、状態を変えない)。**Redis が空でも、この復旧は、今のままで動く**(問題 2 は、当てはまらない)。
- **当てはまるのは、問題 1 だけ。** weekly の LLM の要約の間、接続を握る。ただし、`get_report` は、ロックを取らない読み出しなので、握るのは、行ロックでなく、接続だけ。
- **直し方:** `processing` の状態は、足さない(冪等で、`complete_report` が `pending` の行だけを `ready` にするため、不要)。**daily も weekly も、同じ 3 段にそろえる**(daily は、LLM を呼ばないだけ)。
  - tx1: `DigestService.prepare_report(report_id) -> PreparedDigest | None`。行を読み、`pending` でなければ `None`(未知の `kind` は `ValueError`)。daily は、内容まで作って `PreparedDigest.content` に入れる。weekly は、要約の材料(`WeeklyReviewInput`。集計 `WeeklyStats` と完了の題を持つ)を `PreparedDigest.review` に入れる。`content` と `review` は、どちらか一方だけに値が入る。commit。
  - 組み立て(DB なし): `DigestComposer(summarizer).compose(prepared) -> DigestCompletion`(`modules/digests/composer.py`)。`content` があれば、そのまま返す。weekly で先週の記録が無ければ、LLM を呼ばず定型文(`EMPTY_WEEK_SUMMARY`)にする。それ以外は、要約を 1 回呼び、`normalize_summary` を通す。**記録の無い週の判断は、`prepare_report` ではなく、ここにある**(`build_weekly_content` を呼ぶ場所を 1 か所にするため)。コンストラクタは `summarizer` だけ。`DigestCompletion` は、`content` と `summary_model`(LLM を呼ばなければ `None`)。
  - tx2: `DigestService.complete_generated_report(report_id, completion) -> bool`。`complete_report` が、`pending` のときだけ `ready` にする。先に別の job が終えていれば、`False`(例外にしない)。
  - `DigestService` のコンストラクタから、`summarizer` を外す。
- **重複した job が、同時に届くと、LLM を 2 回呼ぶ。** capture と違い、claim が無いため。`complete_report` が、後の書き込みを捨てるので、結果は正しい。費用だけ。重複は、outbox の重複配送や、回復の再依頼のときだけで、まれ。**許容する**(代わりに、`generating` の状態を足す案は、状態と migration が増えるので、採用しない)。

### 3-8. 範囲の外

- **api の検索:** `_rank_semantic` と `_rank_hybrid` は、先に SQL を実行し、そのあとで検索語の embedding(外部 API)を作る。そのため、embedding の間、リクエストの接続を握る。待ちは、数百 ms の見込みで、worker の AI(数秒)より短い。**この PR では直さない。** embedding を先に作ってから SQL を実行する順にすれば、握る時間をなくせる(別の改善)。→ 文書 51 で直す(2026-12-30)。RLS の対応(文書 43)で、リクエストの初めに接続を取るようになったので、順番を変えるだけでは足りなくなった。
- `get_session` の、リクエスト全体で 1 トランザクション、という形は、変えない。

### 3-9. 検討した案

| 案 | 内容 | 採用しない理由 |
| --- | --- | --- |
| A | 今の形のまま、AI の待ちを短くする | 待ちの長さは、AI 次第。`processing` が見えない問題は、残る |
| B(採用) | claim と complete で、トランザクションを分け、AI を外に出す | |
| C | `processing` を commit せず、advisory lock で、重複を止める | セッション単位の lock は、session モードでは使えるが、状態が DB に見えず、回復が拾えない |
| D | 回復を使わず、arq の再試行だけに頼る | Redis が空になると、失われる。問題 2 が、残る |
| E | digest にも `processing` の状態を足す | 状態と migration が増える。digest は冪等で、復旧も動いている(3-7) |

## 4. 作業

### 4-1. 手順

1. **ブランチ:** `refactor/short-capture-transactions`(作成済み)。
2. **RED のテスト(私が書いた):** 4-2 のとおり。
3. **capture の実装(あなた):**
   1. `mark_processing_failed` を、`processing` と `pending` の両方から `failed` にする(問題 3)。
   2. `release_for_retry` を足す(`processing` から `pending`、同じ世代、CAS)。
   3. `CaptureProcessingInput` と `CaptureAnalysis` を、dataclass で定義する。
   4. `CaptureAnalyzer`(DB なし)を作る。`process_capture` の (3) から (7) を、移す。
   5. `claim_capture` と `complete_capture` を作る。`process_capture` は、これらに分けて、消す。
   6. `process_capture_job` を、3-4 の形に書き換える。
4. **digest の実装(あなた。2026-12-24 に完了):** 3-7 の形にする(`composer.py` を作り、`DigestService` から要約器を外す)。
5. **検証(2026-12-24 に実施。capture は E6、digest は E7):** ローカルで、worker を起動し、実際に Capture を処理する(正常、AI の失敗、worker の強制終了と回復)。
6. **文書(2026-12-24 に完了):** 41、38、39、40 の、関連する記述を直した。

### 4-2. テスト(書いた。2026-12-22)

今は、新しい部品(`analysis.py`、`composer.py`)が無いので、**単体テストは、収集の時点で失敗する**(ImportError)。統合テストは、7 件のうち 6 件が失敗し、1 件(失敗後に `pending` へ戻る)は、今の実装でも通る(今の rollback の動きと同じ結果のため)。

**参照実装で、すべて通ることを確認した**(単体テスト全部と、統合の 7 件。参照実装は、確認のあとに元へ戻した)。

**単体(偽のリポジトリ。DB 不要)**

| ファイル | 内容 |
| --- | --- |
| `tests/test_process_capture_service.py` | 既存の約 30 件を、**試験用の入口 `_Pipeline`(claim、analyze、complete の順)**を通して、そのまま使う。分類、確認質問、シナリオ、embedding、語の保存の振る舞いを、分けたあとも守る。足したもの: claim(返す入力、`None` になる条件、CAS に負けたときは何も読まない)、解析器が DB に依存しないこと(コンストラクタの引数)、解析器の単独の動き(タイムゾーン、embedding の省略)、`complete_capture`(成功と、世代違いで `False`)、`release_for_retry`(同じ世代の `pending`、他人の行に触れない)、`mark_processing_failed`(`processing` と `pending` の両方から `failed`、新しい世代と完了済みに触れない) |
| `tests/test_process_capture_job.py` | **全面的に書き直し。** claim、analyze、complete が別のトランザクションで commit される。**AI の間、開いている session が 0。** 重複した job は claim で止まる。非最終の失敗は、release のあと `Retry`(release の失敗でも `Retry` を隠さない)。complete の失敗も release。最終の失敗は、別の session で `failed`。claim の失敗も、非最終なら release してから `Retry`(job は claim の成否を判定せず、常に release する。release は CAS なので、行が `pending` のままなら何も更新しない)、最終なら `failed`。上限を超えた試行は、何もしない |
| `tests/test_digest_generation_split.py`(新規) | 組み立て器が DB に依存しないこと。`prepare_report` は、週を読むが、要約を呼ばない。`compose` が、要約を 1 回呼ぶ(記録の無い週と daily は、呼ばない)。`complete_generated_report` が、保存して `True`、先に別の job が終えていれば `False` |
| `tests/test_generate_digest_report_job.py` | **全面的に書き直し。** prepare、compose、complete が別のトランザクション。**compose の間、session が 0。** 非最終の失敗は `Retry`(failed にしない)。最終の失敗は、別の session で `failed`(error_code は種類だけ)。LLM の障害は、専用の識別子。上限を超えた試行は、何もしない |
| `tests/test_digest_service.py`、`tests/test_digest_weekly.py` | 試験用の入口 `GenerationPipeline`(`digest_helpers.py`。prepare、compose、complete の順)を通して、既存のテストをそのまま使う |

**統合(ローカルの DB。`tests/integration/test_capture_processing_transactions.py`)**

本物の `session_scope()` と DB で、job を動かす。AI の部品だけを、状況を観察する偽物に替える。データは commit して残し、試験の最後に消す。

| テスト | 確かめること |
| --- | --- |
| `test_a_capture_is_visible_as_processing_while_the_classifier_runs` | 分類の最中に、別の接続から `processing`(世代 1)が見える |
| `test_no_database_connection_is_held_while_the_ai_call_runs` | AI の呼び出しの間、プールの借用数が 0 |
| `test_a_worker_that_dies_during_the_ai_call_leaves_the_capture_processing` | worker が落ちても(`BaseException`)、`processing` が残る |
| `test_recover_stalled_work_requeues_a_capture_left_processing_by_a_dead_worker` | 回復が、世代 2 の `pending` に戻し、世代 2 の outbox を足す |
| `test_the_requeued_capture_is_processed_by_the_next_job` | **Redis が空になった筋書き。** 回復が足した予約の job が、`completed` まで進める |
| `test_a_stale_job_does_not_overwrite_a_newer_generation` | AI の最中に回復が世代を進めても、古い job の結果は捨てられる |
| `test_a_failed_attempt_leaves_the_capture_pending_for_the_retry` | 失敗のあと、同じ世代の `pending` に戻り、再試行が `completed` まで進める |

流し方(統合): `uv run pytest -m integration tests/integration/test_capture_processing_transactions.py`(ローカルの Supabase が要る)。

**試験用の入口について:** `_Pipeline` と `GenerationPipeline` は、job が行う順(claim、analyze、complete)を、テストの側に写したもの。job の側の順序は、`test_process_capture_job.py` と `test_generate_digest_report_job.py` が確かめる。

### 4-3. 影響を受ける既存のテスト(すでに直した)

- `tests/test_capture_today_service.py`、`tests/test_capture_search_service.py`、`tests/test_capture_service.py`: `CaptureService` のコンストラクタから、`classifier` と `generator` を外したので、組み立ての 4 か所を直した。
- 上の表の 5 ファイルは、書き直した。
- `tests/test_worker_settings.py` と `tests/test_relay_outbox_events.py` は、変更なし。実装のあとも、通ることを確かめる。

## 5. 完了の条件

- [x] 単体テストと、統合テストが通る(4-2)。2026-12-24 に確認(単体は `--ignore=tests/integration` で全件、統合は `test_capture_processing_transactions.py` の 7 件)
- [x] 本物の worker で、正常、AI の失敗、強制終了と回復を確かめた(4-1 の 5)。2026-12-24。capture は 9 節の E6、digest は E7
- [x] **Redis を空にしても、Capture が `pending` のまま残らない**(回復で拾われる)ことを、ローカルで確かめた。2026-12-24(9 節の E6)
- [x] CI と同じコマンドが通る(2026-12-24 に確認): `uv run --project apps/api ruff check --no-cache apps/api/src apps/api/tests scripts`、`ruff format --no-cache --check`、`uv run --project . ty check --project . src`(`apps/api` で)、pytest(`--ignore=tests/integration`)
- [x] 41、38、39、40 の、関連する記述を直した(「空の Redis の試験は、失敗する見込み」の訂正は、実装で解消した旨に直した)。2026-12-24

## 6. つまずいたときの症状

| 症状 | 考えられる原因 | 対処 |
| --- | --- | --- |
| 再試行が、何もしない | release を忘れた。状態が `processing` のまま、claim が失敗する | 非最終の失敗で、`Retry` の前に release する |
| `failed` にならない | `mark_processing_failed` が、`pending` からしか更新していない | `processing` からも更新する(問題 3) |
| `processing` のまま、回復されない | `updated_at` が新しい(10 分たっていない)。または、回復の cron が動いていない | `STALLED_AFTER` と、cron の動作を確認 |
| 回復のあと、同じ Capture が 2 回処理される | 古い世代の job が、遅れて complete した | 世代の条件が、complete の更新に入っているか確認 |
| AI の最中に `idle in transaction` が見える | tx1 の commit 前に、AI を呼んでいる。または、session を開いたまま | `session_scope()` を抜けてから、`analyze` を呼ぶ |
| `MissingGreenlet` / 接続が閉じている | commit 後の ORM オブジェクトを、session の外で使った | tx1 の結果は、dataclass(`CaptureProcessingInput`)に写してから返す |

## 7. 用語集

- **トランザクション:** 複数の SQL を、全部成功か、全部取り消しにする単位。
- **autobegin:** SQLAlchemy が、最初の SQL で、トランザクションを自動で始めること。
- **行ロック:** 更新した行を、commit まで、他の更新から守る仕組み。
- **CAS(compare-and-set):** 状態が期待どおりのときだけ更新する。`UPDATE … WHERE status = …`。
- **claim:** CAS で、仕事の所有権を取ること。
- **世代(processing_generation):** 古い job の書き込みを、無効にするための番号。
- **at-least-once:** 少なくとも 1 回は届く。重複はありうる。
- **冪等:** 何回実行しても、結果が同じ。
- **outbox:** 「あとで job にする」予約を、DB の行にしたもの。
- **回復(recover):** 止まった仕事を、DB の状態から、拾い直す仕組み。
- **補償:** 途中の状態を、失敗のときに、元に戻す(または失敗にする)後始末。

## 8. 参考

- このリポジトリ: [41](./41-guide-db-connection-for-pooler.md)(接続と、実験の記録)、[38](./38-production-infrastructure.md) の 4-3(Redis)と 4-10、[39](./39-second-opinion-review.md)、[40](./40-second-opinion-response.md)。
- SQLAlchemy 2.1 の「Session Basics」(autobegin、commit、close)。
- arq のソース(`arq/worker.py`、`arq/jobs.py`): `job_try`、`Retry`、`in_progress` の印。
- PostgreSQL の文書: 「Transaction Isolation」(READ COMMITTED)、「Explicit Locking」(行ロック)。

## 9. 実験の記録(2026-12-21)

ローカルの Supabase(Supavisor 2.9.12、transaction モード、`default_pool_size = 20`)と、asyncpg 0.31.0、SQLAlchemy 2.1.1 で行った(41 の 8 節から移した)。スクリプトは、作業用の一時フォルダにある。実験で作った行(テスト用のユーザーと Capture)は、最後に削除した。

### E4. 外部の待ちの間、接続を握ると、どうなるか

50 個の job が、それぞれ 2 秒の外部の待ちを含む(プーラーの `default_pool_size` は 20)。

| | 全体の時間 | 失敗 |
| --- | --- | --- |
| 待ちを、トランザクションの中に置く(今の形) | 6.8 秒 | 0 |
| 待ちを、トランザクションの外に置く(この設計) | 3.5 秒 | 0 |

待ちの間も、サーバーの接続を握るので、20 件ずつの波になる(3 波 x 2 秒)。外に出せば、接続は、待ちの間、他の job が使える。session モードでは、アプリ側のプール(1 プロセス最大 5 本)で、同じことが起きる。差は、もっと大きくなる。

### E5. 本物の `process_capture` を動かす

テスト用のユーザーと Capture を作り、分類器を、別の接続から状態を読む版に差し替えて、`session_scope` の中で `process_capture` を呼んだ。

| 確認 | 結果 |
| --- | --- |
| 分類の最中に、別の接続から見える状態 | `pending`(`processing` ではない) |
| 分類の最中の、worker の接続の状態 | `idle in transaction`(直前の文は `UPDATE app.captures SET status=…`) |
| commit の後 | `completed` |

**問題 1 と問題 2 を、実際の動作で確認した。**

### まだ確かめていないこと

- Redis が空のときの、arq と outbox の、実際の復旧(この PR の実装のあとに試す)。
- 回復のあと、遅れて動いた job が、世代の条件で止まること(統合テストで確かめる)。
- AI の呼び出しの間に、プールの借用数が 0 になること(統合テストで確かめる)。
- digest の weekly で、LLM を 2 回呼ぶ頻度(重複の起きやすさ)。

### E6. 実際の worker で、正常、AI の失敗、強制終了と回復(2026-12-24)

実際の arq の worker(別プロセス)、実際の Redis(Docker の `redis`。**DB 番号 5 だけ**を使い、`FLUSHDB` もその番号に限った)、ローカルの Supabase の DB で行った。AI は、キーを空にして fake にし、失敗の筋書きだけ、閉じたポートに向けた。試験用のユーザーと行は、最後に削除した。

| 筋書き | 結果 |
| --- | --- |
| A: 正常 | `pending`、`completed`(世代 1) |
| B: AI の失敗(embedding が接続できない) | 3 回試行し、待ち時間は約 5 秒、約 10 秒。ログに `job_attempt_failed` が 3 回(最終は `final_attempt=True`)。最後に `failed`(世代 1) |
| C: AI の呼び出しの最中に `kill -9` | `processing`(世代 1)のまま残った。3 秒たっても変わらず、AI の最中に止めたことを確かめた |
| C: Redis(DB 5)を空にして、worker を再起動 | `recover_stalled_work` が、約 160 秒後(5 分ごとの実行のため、待ち時間は実行の時刻による)に、`pending`(世代 2)へ戻し、そのあと `completed`(世代 2)。outbox の世代は `[1, 2]` |

**注意:**

- 最初の 2 回の実行は、**起動中の開発用の worker(Redis の DB 0)が、同じ DB の outbox を取り合って**、結果が混ざった(B が失敗せず `completed` になった)。止めてから、やり直した結果が、上の表。実際に外部へ送ったのは、その開発用 worker が処理したときの、短い試験用の本文だけ。
- 試験の本文は、毎回変える。同じユーザーで同じ本文だと、2 回目からは embedding を作らず(保存済みのため)、失敗の筋書きにならない。
- B の経過で、`pending` と `processing` の行き来は、0.5 秒ごとの観察では見えなかった(release の直後に、すぐ claim されるため)。再試行は、ログで確かめた。

### E7. digest の weekly を、実際の worker で(2026-12-24)

E6 と同じ環境(実際の arq の worker、Redis の DB 5、ローカルの DB)で、digest を流した。LLM は、キーを空にして fake、閉じたポート、または、応答しないポートに向けた。試験用のユーザーと行は、最後に削除した。dev の worker は止めてある。

| 筋書き | 結果 |
| --- | --- |
| W1: weekly、先週に記録のある週(fake の LLM) | `ready`。`summary_model` は `fake-review-summary`。要約は、記録の件数などを含む文 |
| W2: weekly、記録の無い週 | `ready`。`summary_model` は `NULL`。要約は定型文(LLM を呼ばない) |
| W3: daily | `ready`。`summary_model` は `NULL` |
| W4: LLM の障害(閉じたポート) | 3 回試行し、約 19 秒後に `failed`。`error_code` は `review_provider_error` |
| W5: LLM が応答しない間 | 行は `pending` のまま。`idle in transaction` の接続は、前後とも 0(LLM を待つ間、DB の transaction を握らない) |
| W5: そのまま `kill -9`、Redis(DB 5)を空にして、worker を再起動 | `pending` のまま残ったあと、回復(`requeue_stalled_reports`)が再予約し、`ready`。約 34 秒後(cron の実行の時刻による) |

**注意:**

- W5 で LLM の呼び出しの最中に止まったことは、行が `pending` のままだったこと(fake なら、W1 のように数秒で `ready` になる)で判断した。worker のログに、呼び出しの記録は無い。
- `idle in transaction` は、DB 全体の件数で数えた(worker 専用の絞り込みはしていない)。前後とも 0 だった。
- 重複した job が LLM を 2 回呼ぶ場合(3-7)は、この試験では起こしていない。
