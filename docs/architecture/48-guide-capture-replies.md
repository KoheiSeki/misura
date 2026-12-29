# ガイド: 聞き返しへの返信(thread)(着手順序 4c)

2026-12-28。ブランチは `feat/capture-replies`。[11](./11-implementation-schedule.md) の 4c にあたる。このガイドは、**背景、設計、作業の手順、確認すること**をまとめる。`src/` は、これまでどおり、あなたが書く。私は、RED のテストと、計画、レビューを出す。画面は、[画面一覧](./33-week10-5-ui-screens.html)の記録の詳細の 8 から 10(設計は [33](./33-week10-5-ui-design.md))。

## 0. このガイドの読み方

- **1 が、背景と、今の実装。** 3 が設計(3-1 の流れの図と、表が中心)。**3-4 に、決めたこと(2026-12-28、本人)をまとめた。**
- **4 が、作業の手順とテスト。** 4-1 の手順は、api の PR(1 つ目)。web の PR(2 つ目)は、4-5 に、範囲だけ書く。
- **範囲:** 1 つ目の PR は、DB の表、api の返信と読み取り、worker の再分類。**2 つ目の PR は、web の画面と、429 の文言**(手順は 4-5、テストは 4-6)。検索の対象に返信を入れること、聞き返しの文の質の改善、返信の取り消しや編集は、しない。
- 確かめていないことは、「未確認」と書く。確かめたことは、何で確かめたかを書く(9)。

## 1. 背景

### 1-1. なぜ、この作業をするのか

Misura は、確信が足りない記録(`route = clarify`)に、聞き返しを 1 回作り、詳細に出す。ところが、**詳細に、答える場所がない。** 聞かれても、答えられない。doc 25 で「聞き返しへの返答は、表示まで。対話は後続」と先送りしたものを、実際に使って困ったので、始める(2026-12-28)。

### 1-2. 今の実装(コードで確認した)

| 場所 | 今のようす |
| --- | --- |
| `captures.clarification_text` | 聞き返し文。`route = clarify` のときだけ入る(1〜500 文字)。完了の更新で 1 回書いたら、以後は変えない(`complete_capture_classification`) |
| `CaptureAnalyzer.analyze` | `raw_text` を分類し、`clarify` なら、`raw_text` と category を渡して、聞き返しを 1 回作る。`classify_capture(text)` と `generate_clarification(text, category)` は、**文字列 1 つ**を受ける |
| 世代(`processing_generation`) | `retry_failed_capture` が、`failed` を `pending` に戻し、世代を 1 増やし、その世代の outbox を同じ transaction で足す。古い世代の job は、世代が合わず、何も変えない |
| `claim_capture` | pending → processing の CAS に成功した 1 回だけが、`CaptureProcessingInput` を返す |
| 本文の更新 | `pending` と `failed` だけ。完了した記録は、更新できない |
| 分類の 7 列 | `ck_captures__classification_presence`: すべて null か、すべて非 null |

### 1-3. 問題の整理

1. 返信を受ける API が無い。
2. 返信を保存する場所が無い(`clarification_text` は、1 つの文字列)。
3. 完了した記録を、もう一度処理に回す道が、`failed` からの retry しか無い。
4. 解析器が、返信を読めない(入力が `raw_text` だけ)。

## 2. 技術の説明

### 2-1. 「完了した記録」を、もう一度処理に回す

retry と同じ仕組みに乗せる。**条件付きの 1 回の UPDATE** で、状態を `pending` に戻し、世代を 1 増やし、**同じ transaction で**、返信のメッセージと outbox の行を足す。条件に合う行だけが変わるので、**同時に 2 回の返信が来ても、1 回しか通らない**(2 回目は、すでに `pending` なので、条件に合わない)。

戻すのは、**`route = clarify` の完了済みの記録だけ**にする。この記録には、シナリオ(買い物、予定、支出)が無いので、分類を作り直しても、壊れるものが無い。分類の 7 列は、すべて null に戻す(`ck_captures__classification_presence` が許す形)。

### 2-2. 解析器に、会話を渡す

`classify_capture(text)` と `generate_clarification(text, category)` は、文字列を 1 つ受ける。**この形は変えない**(AI の部品と、fake、評価のコードを、触らないため)。代わりに、解析器が、本文と会話を 1 つの文字列にして渡す。

```text
本文: 牛乳
聞き返し: 牛乳を、買い物のリストに入れますか。それとも、飲んだ記録ですか。
返信: 買い物のリストに入れて
```

会話が無いときは、`raw_text` を**そのまま**渡す(最初の処理の振る舞いは、変えない。評価の結果も変わらない)。聞き返しの生成にも、同じ文字列を渡すので、**すでに聞いたことを、もう一度聞かない**ための材料になる。ラベルは、半角のコロンにする(RUF001 を避ける)。

**embedding は、`raw_text` だけ**で作る。返信を足すと、本文の hash が変わって、検索の語や embedding を作り直す必要が出る。返信は、検索の対象外から始める。

### 2-3. 聞き返しの回数に、上限を付ける

聞き返しは、記録 1 件につき、**3 回まで**。3 回聞いても確信が足りないときは、`route = clarify` のまま確定し、**新しい聞き返しは作らない**(`clarification_text` は null)。聞き返しが無ければ、返信を受けられない(返信欄は閉じる)。本文を直せば、記録し直せる(今のとおり、`pending` と `failed` だけ。**完了した `clarify` の本文の編集は、別の作業**)。

## 3. 設計

### 3-1. 方針

```text
詳細に、聞き返し(assistant の最初のメッセージ)
  → 返信を送る  POST /api/v1/captures/{id}/replies   {"body": "..."}
       │ (1 回の transaction)
       │  UPDATE captures  completed & clarify & 聞き返しあり → pending、世代 +1、分類の 7 列 null、聞き返し null
       │  INSERT capture_messages (role = user, position = 次)
       │  INSERT outbox_events (processing_requested、新しい世代)
       ▼
  202 + 記録(pending)
  relay → job(process_capture_job、新しい世代)
       │ claim_capture: 会話を読む(list_conversation)
       │ analyze: 本文 + 会話 で分類。まだ clarify で、聞き返しが 3 回未満なら、次の聞き返しを作る
       ▼
  complete_capture_classification: 分類を書く。新しい聞き返しがあれば、
       assistant のメッセージとして書く(同じ transaction)
  → 詳細の thread に、次の聞き返しか、ピックアップの候補が出る
```

**層ごとの変更**

| 層 | 変更 |
| --- | --- |
| DB | `app.capture_messages`(新しい表。RLS 付き)。既存の聞き返しを、1 件目のメッセージとして複写(migration) |
| `models.py` / `types.py` | `CaptureMessageModel`、`CaptureMessage`(`capture_id`、`position`、`role`、`body`、`created_at`)、`ReplyToCaptureCommand`(`user_id`、`capture_id`、`body`。`UpdateCaptureCommand` と同じ形) |
| `constants.py` | `CAPTURE_MESSAGE_ROLE_ASSISTANT = "assistant"`、`CAPTURE_MESSAGE_ROLE_USER = "user"` |
| `conversation.py`(新) | `MAX_CLARIFICATION_QUESTIONS = 3`、`MAX_REPLY_LENGTH = 500`、`ConversationTurn(role, body)`、`build_conversation_text(raw_text, turns)`、`can_ask_again(turns)` |
| `repository.py` | `reply_to_clarification`、`list_messages`、`list_conversation`。`complete_capture_classification` が、聞き返しがあれば、メッセージも書く |
| `analysis.py` | `CaptureProcessingInput.conversation`(既定は空)。`analyze` が、2-2 と 2-3 のとおり動く |
| `service.py` | `reply_to_capture(command)`、`list_capture_messages(user_id, capture_id)`。`claim_capture` が、会話を入力に入れる |
| `errors.py` | `CaptureReplyInvalidError`(422、`pointer = "/body"`)、`CaptureNotRepliableError`(409、`capture-not-repliable`) |
| `schemas.py` / `router.py` | `CreateCaptureReplyRequest(body)`、`CaptureMessageResponse(position, role, body, createdAt)`。`POST /{id}/replies`(`createCaptureReply`、202、`AI_RETRY`)、`GET /{id}/messages`(`listCaptureMessages`、`DEFAULT`)。router は、パスの id、JWT の利用者、body の本文から `ReplyToCaptureCommand` を作る。`CreateCaptureReplyRequest` を service に渡さない |
| `contracts/` と client | `just openapi` |

**DB の形**(参考。確かめた形は 9)

```sql
create table app.capture_messages (
    capture_id uuid not null references app.captures (id) on delete cascade,
    user_id uuid not null references app.profiles (user_id) on delete cascade,
    position integer not null,
    role text not null,
    body text not null,
    created_at timestamptz not null default now(),
    primary key (capture_id, position),
    constraint ck_capture_messages__role check (role in ('assistant', 'user')),
    constraint ck_capture_messages__body check (char_length(body) >= 1 and char_length(body) <= 500),
    constraint ck_capture_messages__position check (position >= 1)
);

revoke all on app.capture_messages from public, anon, authenticated;
grant select, insert on app.capture_messages to misura_runtime;
grant select, insert on app.capture_messages to misura_worker;

alter table app.capture_messages enable row level security;
create policy capture_messages_owner on app.capture_messages for all to misura_runtime
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

insert into app.capture_messages (capture_id, user_id, position, role, body, created_at)
select id, user_id, 1, 'assistant', clarification_text, coalesce(processed_at, updated_at)
  from app.captures
 where clarification_text is not null;
```

- **主キーを `(capture_id, position)` にした理由:** 位置の重複を、DB が止める。別の `id` 列は要らない(メッセージを個別に参照する用途が無い)。
- **`user_id` を持つ理由:** RLS の policy が、行の `user_id` だけで判定できる(他の表と同じ形)。
- **権限は `select, insert` だけ:** メッセージは、書いたら変えない。更新と削除は、記録の削除(連鎖)だけ。
- **位置の決め方:** 書く側が、`coalesce(max(position), 0) + 1` で決める。同時に 2 つ書く道は、2-1 の条件付き UPDATE で塞がっている(返信は 1 回しか通らず、聞き返しは、世代が合う job の完了だけが書く)。

### 3-2. 検討した案

| 案 | 内容 | 結論 |
| --- | --- | --- |
| 返信の扱い A | 返信を本文に足して、再分類する | 見送り。やり取りの履歴が残らず、聞き返しと返信の対応が失われる |
| 返信の扱い B | 記録にぶら下がるメッセージとして保存する | **採用(本人)** |
| 返信の扱い C | C1 のチャットに任せる | 見送り。C1 を先に作る形になり、大きい |
| `clarification_text` を表に移す | 列を消して、表だけにする | **今は残す。** 既存の行の移行、API の契約の変更、列の削除が要るが、利用者に見える機能は増えない。表を正とし、列は「最新の聞き返し」の複写として扱う。あとで消す道は残る |
| メッセージの返し方 | 詳細の応答に `messages` を入れる | 見送り。一覧の各件に、空の項目が付く。別の経路 `GET /{id}/messages` にした |
| 返信の検索 | 返信を、検索の対象にする | 見送り。本文の hash が変わり、embedding と語の作り直しが要る。必要になってから |

### 3-3. 振る舞いの変化

- 聞き返しになった記録に、返信できる。返信すると、記録は `pending` に戻り(`記録中`)、再分類される。
- 返信のあとも、確信が足りなければ、また聞き返す(最大 3 回)。
- 一覧、今日、検索は、変わらない(`raw_text` は変わらず、`pending` の間も、一覧に出る)。
- 返信は AI を呼ぶので、`AI_RETRY` の規則(毎分 5、毎時 60)で数える。メッセージの読み取りは、`DEFAULT`。

### 3-4. 決めたこと(2026-12-28、本人)

1. 返信は、記録にぶら下がるメッセージとして保存する(新しい表。RLS 付き)。元の本文と返信を合わせて、記録し直す。
2. 聞き返しは複数回。**上限は 3 回**(最初を含む)。
3. 返信の長さは **500 文字まで**(聞き返しと同じ)。
4. `clarification_text` の列は、残す。聞き返しの 1 件目は、メッセージとして複写する。
5. 順番は **4c → 4b**。理由: rate limit と Jev の月の上限が入っていて、費用に頭打ちがある。今、実際に困っている。4b の記録は、4c の呼び出しも、自動で数える。

**私の判断(あなたが決めていない点。変えてよい):**

- 返信を受けられるのは、完了済みで、`route = clarify` で、聞き返しが残っている記録だけ。それ以外は 409。
- 会話の文字列の形(2-2)と、ラベル(`本文:`、`聞き返し:`、`返信:`)。
- 返信の API の、二重の送信は、2 回目が 409(すでに `pending`)。冪等キーは付けない。
- 返信の内容を、検索の対象にしない。

## 4. 作業

### 4-1. 手順(1 つ目の PR: api)

1. **ブランチ:** `feat/capture-replies`(作成済み)。
2. **migration(あなた):** `supabase/migrations/<日時>_capture_messages.sql`(3-1 の形)。ローカルへは `supabase migration up`(**`db reset` と `db push` は使わない**)。確かめ: `supabase/tests/capture_messages.verify.sql`(`docker cp` して `psql` で流す。CI も流す)と、`rls.verify.sql`。**複写の確認(手で):** 適用の前に、`select count(*) from app.captures where clarification_text is not null` を控え、適用のあと、`select count(*) from app.capture_messages` が同じになること。
3. **定数、型、モデル、`conversation.py`(あなた):** 3-1 の表のとおり。確かめ: `tests/test_capture_conversation.py`。
4. **解析器(あなた):** `CaptureProcessingInput.conversation`(既定は `()`)。`analyze` が、会話を 1 つの文字列にして、分類と聞き返しに渡す。聞き返しは、`can_ask_again` が真のときだけ作る。確かめ: `tests/test_capture_reply_analysis.py`。
5. **repository(あなた):** `reply_to_clarification`(2-1 の条件付き UPDATE と、メッセージと outbox の追加)、`list_messages`、`list_conversation`。`complete_capture_classification` が、聞き返しがあれば、メッセージも書く。確かめ: `tests/integration/test_capture_replies_repository.py`(要 DB)。
6. **service(あなた):** `reply_to_capture(command: ReplyToCaptureCommand)`(本文の検証 → repository → 更新できなければ、存在を読み直して、404 か 409)、`list_capture_messages`(自分の記録でなければ 404)。`claim_capture` が、`list_conversation` を呼んで、入力に入れる。確かめ: `tests/test_capture_reply_service.py`。
7. **エラー、schema、router(あなた):** 3-1 の表のとおり。両方の経路に、429 の `responses` と、`RateLimited` を付ける。docstring は、API の利用者向け(`Args` なし)。確かめ: `tests/test_capture_reply_api.py`、`tests/test_rate_limit_routes.py`、`tests/test_rate_limit_errors.py`。
8. **契約:** `just openapi`。差分は、2 つの操作と、2 つの型だけのはず。
9. **ローカルで確かめる(あなたと私):** api と worker を起動して、聞き返しになる記録を作り、`curl` で、返信 → `pending` → 完了、メッセージの一覧。3 回聞かれたあと、4 回目は聞かれないこと。**済み(2026-12-28。fake の AI。9 節)**。
10. **文書(私):** 4-3 の表と、11、15(表の一覧)、38 を直す。

### 4-2. テスト(書いた。2026-12-28)

| ファイル | 件数 | 確かめること |
| --- | --- | --- |
| `tests/test_capture_conversation.py` | 11 | 定数、会話の文字列の形(会話なしは `raw_text` のまま)、順序、`can_ask_again` の境界(0、1、2、3 回) |
| `tests/test_capture_reply_analysis.py` | 8 | 会話が分類と聞き返しに渡る、embedding は `raw_text` だけ、確信が出れば聞かない、3 回未満は聞き返す、3 回のあとは聞かない |
| `tests/test_capture_reply_service.py` | 10 | 前後の空白を除く、空と 501 文字は 422、500 文字は通る、状態が違えば 409、無い記録と他人の記録は 404、メッセージの一覧、自分の記録で聞き返しが無ければ空(404 にしない。実装のときに足した) |
| `tests/test_process_capture_service.py`(足した) | +1 | `claim_capture` が、会話を順に tuple で入力に入れ、`raw_text` は変えない。claim に負けたら、会話も読まない |
| `tests/test_capture_reply_api.py` | 11 | 認証、202 と `Location`、422 の形(`/body`)、409、404、メッセージの JSON(camelCase)、OpenAPI の operationId と 429 |
| `tests/test_rate_limit_routes.py`(直した) | +2 | 返信は `AI_RETRY`、メッセージは `DEFAULT`。全ての経路が、規則を持つこと |
| `tests/integration/test_capture_replies_repository.py` | 16 | 聞き返しの書き込み、返信で世代 +1 と分類の列が null、outbox、位置の連番、二重の返信は 1 回だけ、返信を受けられない 4 つの場合、他人、削除の連鎖、表の制約 |
| `supabase/tests/capture_messages.verify.sql` | 6 ブロック | 列、主キー、外部キーの連鎖、制約の名前、制約が効く、権限 |

**今の状態(2026-12-28、api の実装のあと):** 単体テスト 911 件、統合テスト 151 件(5 件は pooler の URL が無くて skip)、`capture_messages.verify.sql` の 6 ブロックが、すべて通る。web の RED のテスト(4-6)は、2 つ目の PR で通す。

**実装のときに変えたこと:** service の `reply_to_capture` は、引数を並べず、`ReplyToCaptureCommand` を受ける(`UpdateCaptureCommand` に揃えた)。テストも、この形に直した。

### 4-3. 影響を受ける既存のテスト

- `tests/test_process_capture_service.py` の `FakeProcessCaptureRepository` に、`list_conversation` を足した(`claim_capture` が呼ぶため)。既定は空で、既存のテストは、そのまま通る。実装のときに、渡す会話と、呼んだ記録(`conversation_lookups`)を持てるようにした。
- `tests/test_rate_limit_routes.py` の `_ROUTES` に、新しい 2 経路を足した(「全ての経路が規則を持つ」テストが、経路の数を数えるため)。
- `CaptureProcessingInput` に、既定値つきの `conversation` を足すので、既存の `==` の比較は、そのまま通る。

### 4-4. rate limit の費用の見積もり(式の追加)

返信 1 回で、AI を、最大 2 回呼ぶ(分類と聞き返し)。記録 1 件あたり、聞き返しは 3 回までなので、**最初の処理を含めて、最大で 4 回の分類と 3 回の聞き返し**。返信の API は、`AI_RETRY`(毎分 5、毎時 60)で頭打ち。1 日の最大は、`min(5 × 1,440, 60 × 24) = 1,440` 返信(1 人)。1 件あたりの費用は、**未確認**(4b で測る)。

### 4-5. 2 つ目の PR(web): 手順

ブランチは `feat/capture-replies-web`(1 つ目の PR を merge したあと、`main` から作る)。**生成クライアントの再生成(1 つ目の PR の `just openapi`)が済んでいること**が前提。`apps/web` は、Next.js の古い知識が通じない版なので、`node_modules/next/dist/docs/` の該当の説明を読んでから書く(`apps/web/AGENTS.md`)。

**今の画面の、作りの要点(コードで確認した)**

| 場所 | 今のようす |
| --- | --- |
| `app/(app)/captures/[captureId]/page.tsx` | サーバー側で `getCaptureFromApi` し、`CaptureDetailEditor` に、本文、状態、聞き返し文(`initialClarificationText`)、シナリオを渡す |
| `capture-detail-editor.tsx`(client) | 状態を持ち、`useCapturePolling` で、`pending` と `processing` の間、3 秒ごとに `getCaptureAction` を呼ぶ。`CaptureDetailEditorView` に、値とボタンの props を渡す |
| `capture-detail-editor-view.tsx` | 表示だけ。聞き返し文は、段落 1 つ(`clarificationText`)で出し、あるときは、ピックアップを出さない |
| `actions.ts`(`"use server"`) | `lib/api/capture.ts` の関数を呼び、`toActionErrorState` でエラーの文にし、成功したら `revalidatePath` |
| `lib/api/client-error-message.ts` | 429 は、特別な文が無く、「操作を完了できませんでした」になる |

**手順**

1. **client の確認(1 つ目の PR のあと):** `@misura/api-client` に、`createCaptureReply`、`listCaptureMessages`、型 `CaptureMessageResponse` が出ている。
2. **`lib/api/capture.ts`:** `replyToCaptureFromApi(captureId, body)`(`createCaptureReply`。202 を正規化)と、`listCaptureMessagesFromApi(captureId)`(`listCaptureMessages`)。`retryCaptureFromApi` と同じ形(認証の文脈が無ければ、呼ばない)。確かめ: `tests/capture-reply-api.test.ts`。
3. **429 の文言:** `client-error-message.ts` の `presentProblem` に、429 を足す。文は「操作が続いています。少し待ってから、もう一度お試しください」の形(「少し待って」を含む)。**全ての操作に効く**(作成、更新、検索など)。再ログインや、再読み込みの導線は出さない。`Retry-After` の秒数は、今は出さない(ヘッダーを `ApiProblem` に通すと、変更が広がるため。必要になってから)。確かめ: `tests/client-error-message.test.ts`。
4. **action:** `capture-action-state.ts` に `ReplyToCaptureActionState`(`ActionState<CaptureResponse>`)と `ListCaptureMessagesActionState`(`ActionState<CaptureMessageResponse[]>`)。`actions.ts` に、次の 2 つ。
   - `replyToCaptureAction(captureId, body)`: id が空、または、本文が空白だけなら、API を呼ばず、「返信を入力してください。」。成功したら、`/captures` と `/captures/{id}` を `revalidatePath` して、記録を返す。失敗は、すべて `toActionErrorState`(429 は、3 の文。409 は、`presentProblem` の共通の文「状態が変わったため、操作できませんでした。画面を読み込み直してください」と、再読み込みの導線。409 は、どの操作でも「画面を開いている間に、記録の状態が変わった」ことを表し、読み込み直せば今の状態が見えるため、操作ごとの文にしない)。
   - `listCaptureMessagesAction(captureId)`: id が空なら error。成功は、メッセージの配列。
   確かめ: `tests/capture-reply-actions.test.ts`。
5. **`page.tsx`:** 記録を取得したあと、`listCaptureMessagesFromApi` も呼び、`CaptureDetailEditor` に `initialMessages` で渡す。**メッセージの取得に失敗しても、ページは出す**(スレッドを出さず、今までどおり、聞き返し文だけを出す。副次の情報で、詳細全体を壊さないため)。確かめ: `tests/capture-detail-page.test.tsx`。
6. **`CaptureDetailEditorView`:** 新しい props は、次のとおり。`messages`(`{ position, role, body, timeLabel }` の配列)、`canReply`、`replyFormProps`、`replyPending`、`replyError`。
   - `messages` があれば、見出し「やり取り」と、`<ol>`(1 件 1 つの `<li>`)で出す。話し手は、`assistant` が「Misura」、`user` が「あなた」。時刻は `timeLabel`(`formatJstTime` の結果。例 `00:23`)。**スレッドが聞き返しを持つので、`clarificationText` の段落は出さない**(同じ文が 2 回出ないため)。`messages` が空で `clarificationText` があるときは、今までどおり段落で出す。
   - ピックアップは、スレッドと、並べて出せる(候補が出たあと。画面一覧の 10)。聞き返しが残っているとき(`clarificationText` あり)は、出さない(今のとおり)。
   - `canReply` のときだけ、返信欄(やり取りのすぐ下の `textarea`。`name="body"`、`maxLength=500`、見出しは `sr-only` の「返信を書く」)と、送るボタン。ボタンは、記録の入力欄と同じ形で、入力パネルの右下に置く矢印のアイコン(名前は `aria-label` の「送る」。文字を入れたときだけ出し、送信中は「送っています」で、押せない)。失敗は、`role="alert"` で、パネルのすぐ下(枠の外)に出す。
   - 本文は、エスケープして出す(React の通常の出力)。
   確かめ: `tests/capture-detail-thread.test.tsx`。見た目は、画面一覧の記録の詳細の 8 から 10、設計は [33](./33-week10-5-ui-design.md)。
7. **`CaptureDetailEditor`(client):** 次のとおり。
   - props に `initialMessages`(API の型)を足す。状態 `messages` を持ち、`formatJstTime(createdAt)` で `timeLabel` を作って、view に渡す。
   - `canReply = status === "completed" && Boolean(clarificationText)`。補足(`statusMessage`)は、`canReply` のとき「聞き返し」、それ以外は今までどおり(`captureStatusMessage`)。
   - **返信の送信:** 空白だけなら、action を呼ばず、「返信を入力してください。」を出す。送ったら、`replyToCaptureAction(captureId, body)`。成功したら、状態を、返ってきた記録のもの(`pending`)にし、`clarificationText` を空にし、`listCaptureMessagesAction` で、スレッドを読み直す(**サーバーを正とする**。画面だけで、返信を足さない)。**失敗したら、欄と入力を残し、文を出す。** 既存のポーリングが、`pending` で、自動で始まる。
   - **ポーリングの完了:** `handlePolledCapture` で、`completed` かつ `clarificationText` ありのときだけ、スレッドを読み直す(次の聞き返しが、メッセージとして増えているため)。ほかの完了(route が決まった、3 回聞いたあと)は、読み直さない(新しいメッセージが無いため。不要な呼び出しを避ける)。
   - 記録し直している間は、返信欄を出さない。本文の鉛筆は、今のとおり(`pending` は出し、`processing` は出さない)。
   確かめ: `tests/capture-detail-reply.test.tsx`(jsdom。タイマーは偽物)。
8. **目で確かめる(あなたと私):** `just dev-api`、`just dev-worker`、`just dev-web` で、聞き返しになる記録を作り、返信 → 記録中 → 次の聞き返し(または、候補)。3 回聞かれたあとは、欄が閉じること。スマホの幅でも、返信欄が、タブバーに隠れないこと(下端の固定を使う場合は、`pb-[max(2rem,env(safe-area-inset-bottom))]` と干渉しないか)。
9. **文書(私):** 33 の「聞き返しと返信」に、実装の注意を足す。11 の 4c を完了にする。

### 4-6. 2 つ目の PR(web): テスト(書いた。2026-12-28)

| ファイル | 件数 | 確かめること |
| --- | --- | --- |
| `tests/capture-reply-api.test.ts` | 5 | 返信の送信(引数、202 の正規化、409 は失敗、認証なしは呼ばない)、メッセージの取得(引数、認証なしは呼ばない) |
| `tests/capture-reply-actions.test.ts` | 10 | 成功と `revalidatePath`、空の返信と空の id は呼ばない、409 の共通の文、429 の文、メッセージの取得(成功、空の id、API の失敗) |
| `tests/client-error-message.test.ts`(足した) | +3 | 429 は「少し待って」で、導線を出さず、専門用語を含まない。再ログインを出さない。409 は「状態が変わった」の共通の文と、再読み込みの導線 |
| `tests/capture-detail-thread.test.tsx` | 9 | スレッドの順序、話し手、時刻、聞き返しが 1 回だけ、スレッドが無いときの段落、エスケープ、スレッドとピックアップの同時表示、返信欄(あり、なし、送信中、失敗) |
| `tests/capture-detail-reply.test.tsx`(jsdom) | 13 | 聞き返し中の表示、返信欄が無い場合、送信 → 記録中 → 欄が消えて読み直し、次の聞き返しで欄が戻る、route が決まれば読み直さない、失敗で入力が残る、空白だけは呼ばない、処理中は欄なし。実装のあとに足した 5 件: 次の聞き返しがやり取りに載るまで欄を開かない、送るボタンはパネルの中、失敗の文はパネルの外、通信が切れても入力が残る、ログインへの redirect は止めない |
| `tests/capture-detail-page.test.tsx`(足した) | +2 | メッセージを読んで、スレッドと返信欄を出す、メッセージの取得に失敗しても詳細を出す |

**既存のテストの直し:** `capture-detail-page.test.tsx` の mock に、`listCaptureMessagesFromApi`(既定は、空の配列を返す)と、2 つの新しい action を足した(今は使われないので、既存のテストは、そのまま通る)。

**今の状態(2026-12-29、web の実装のあと):** web のテスト 384 件が、すべて通る。実装の前は、新しいテストのうち 30 件が失敗していた(関数や props が無いため)。

## 5. 完了の条件

- [ ] 新しいテストが通る(4-2)。既存のテストも、すべて通る
- [ ] CI と同じコマンドが通る(ruff の check と format、`ty check`)
- [ ] 統合テスト(`-m integration`)が通る。`supabase/tests/*.verify.sql` が通る(`bash scripts/verify_migration.sh` か、`docker cp` で個別に)
- [ ] `just openapi` の差分が、2 つの操作と、2 つの型だけ
- [ ] ローカルで、返信 → 再分類 → 次の聞き返し(または、ピックアップ)。3 回聞かれたあとは、聞かれない
- [ ] 既存の `clarify` の記録(複写されたもの)に、返信できる
- [ ] 11、15、38 を直した

**2 つ目の PR(web):**

- [x] 新しいテストが通る(4-6)。既存のテストも、すべて通る(`corepack pnpm test`)
- [ ] `just check`(format、lint、typecheck、test、build)が通る
- [x] ローカルで、4-5 の 8 の流れが動く(返信、次の聞き返し、3 回のあとは欄が閉じる)
- [ ] 429 のとき、「少し待って」の文が出る(テストだけで確かめた。画面では未確認)
- [x] 33 と 11 を直した

## 6. つまずいたときの症状

| 症状 | 考えられる原因 | 対処 |
| --- | --- | --- |
| 返信が 409 になる | 状態が `completed` でない(処理中)、`route` が `clarify` でない、聞き返しが無い(3 回聞いた後) | 2-1 と 2-3。`select status, route, clarification_text from app.captures where id = ...` |
| 返信が 2 回通って、メッセージが重複する | 条件付き UPDATE が、状態を見ていない | 2-1。条件に `status = completed`、`route = clarify`、`clarification_text is not null` が入っているか |
| `claim_capture` で、`AttributeError: list_conversation` | 単体テストの fake に、メソッドが無い | 4-3 |
| 返信のあとの分類が、前と同じ文字列で呼ばれる | 解析器が、会話を文字列に入れていない | 2-2。`conversation` を `claim_capture` が入れているか |
| 同じ聞き返しが、また出る | 聞き返しの生成に、会話を渡していない | 2-2。生成にも、同じ文字列を渡す |
| 返信のあと、検索で見つからない | 返信は、検索の対象外 | 3-2(意図した振る舞い) |
| 既存の聞き返しに返信できない | migration の複写が無い | 4-1 の 2 の確認の SQL。`capture_messages` が空 |

## 7. 用語集

- **聞き返し(clarification):** 確信が足りない記録に、Misura が返す質問。
- **返信:** 聞き返しへの、利用者の返事。
- **thread(やり取り):** 聞き返しと返信を、位置の順に並べたもの。
- **世代(`processing_generation`):** 処理のやり直しのたびに 1 増える番号。古い世代の job は、何も変えない。
- **条件付きの UPDATE:** `WHERE` に状態を入れて、条件に合う行だけを変える更新。同時の操作で、1 回だけ通る。

## 8. 参考

- [24](./24-week6-llm-system-two.md)、[25](./25-week7-daily-scenarios.md): 聞き返しの生成と表示
- [33](./33-week10-5-ui-design.md): 記録の詳細の設計。[画面一覧](./33-week10-5-ui-screens.html)の 8 から 10
- [43](./43-guide-row-level-security.md): RLS の方針と、新しい表の足し方
- [47](./47-guide-rate-limit.md): `AI_RETRY` の規則

## 9. 確かめたこと(2026-12-28)

| 確認 | 結果 |
| --- | --- |
| 3-1 の SQL(表、権限、RLS、複写)を、ローカルの DB で、transaction の中で流し、`capture_messages.verify.sql` を流して、rollback | 6 ブロックすべて通る。複写は、既存の聞き返し 1 件が入る。rollback で、表は残らない |
| 表が無いときの `capture_messages.verify.sql` | 「app.capture_messages が無い」で失敗する(RED) |
| 新しい単体テスト | import で失敗する(RED)。既存の単体テストは、すべて通る |
| `ruff` の check と format | 通る |

### 9-1. api の実装のあと(2026-12-28)

ローカルで、api(認証だけ差し替え、RLS が効くロール)と、worker(新しいコード。AI のキーを空にして、fake の分類と聞き返し)を起動し、HTTP で確かめた。fake の分類は、知らない本文を `chat`、確信度 0.5 にするので、いつも clarify になる。

| 確認 | 結果 |
| --- | --- |
| 記録を作る | 202。処理のあと、completed、clarify、聞き返しあり |
| 空白だけの返信 | 422 |
| 返信 1 回目 | 202、`Location` あり。応答は pending、`clarificationText` は null。処理のあと、2 つ目の聞き返し |
| 処理を待つ間の、2 回目の送信 | 409 |
| 返信 2 回目、3 回目 | 202。2 回目のあとは、3 つ目の聞き返し。**3 回目のあとは、completed、clarify のまま、`clarificationText` は null**(上限) |
| 4 回目の返信 | 409(`capture-not-repliable`)。続けて送った 1 回目は、毎分 5 回の `AI_RETRY` に当たって 429 |
| メッセージの一覧 | 200。position 1 から 6 の順で、assistant と user が交互。無い記録は 404 |
| DB | 世代は 4、outbox は世代 1 から 4 の 4 行が published。worker と api のログに、error は無い |

**未確認:** 本物の AI での挙動(返信で分類が決まるか、3 回まで聞き返しが続くか、同じことを聞かないか)。返信を受けた再分類の、費用と時間。

### 9-2. web の実装のあと(2026-12-29)

ローカルの api、worker(fake の AI)、web を、スマホの幅(390px)のブラウザで動かした。

| 確かめたこと | 結果 |
| --- | --- |
| 返信 → 記録中 → 次の聞き返し | 欄が消え、返信がやり取りに載り、次の聞き返しと一緒に欄が戻る |
| 3 回目の返信のあと | 欄が出ない。やり取りは 6 件。読み込み直しても同じ |
| 送信の途中で通信が切れる | 入力が残り、欄の下に「通信に失敗しました」の文が出る |

- **直したこと 1:** 次の聞き返しがやり取りに載る前に、返信の欄が開いていた。やり取りを読み直してから、状態を映すようにした。
- **直したこと 2:** 通信が切れると、画面全体がエラーになり、入力が消えていた。ほかの操作(やり直し、追加、削除など)も、同じ書き方なので、同じことが起きるはず(未確認。別の作業)。
- **本物の AI(本人が画面で確認):** 返信のあとの聞き返しが、前とほぼ同じ文になる例があった。原因と直しは 9-3。
- **未確認:** 返信で route が決まり、ピックアップとやり取りが並ぶ画面(テストだけ)。送るボタンを枠の中に移したあとの、送り切るところ(送信の途中で止めて確かめた)。

### 9-3. 聞き返しの指示の見直し(2026-12-29)

**原因:** 聞き返しの AI への指示が、「聞き返しを 1 つだけ作る」と、出力の形だけだった。何のために聞くか(記録の種類を決める)が無いので、AI は内容の細部を聞き、答えても分類の確信が上がらなかった。やり取りの読み方の説明も無く、見出しが「本文: 本文:」と重なっていた。

**直し:** 目的、5 つの種類の意味(`CAPTURE_CATEGORY_CRITERIA`。Jev に渡すものと同じ)、「扱い方を聞く」「返信で分かったことは聞き直さない」という決まりを、指示に書いた。

本物の AI(OpenAI と Jev)で、1 回目の質問に答えたあとの分類を比べた。

| 記録 | 前の指示 | 新しい指示 |
| --- | --- | --- |
| Misuraを5cまで… | chat 0.65(未確定) | note 1.00 |
| 牛乳 | shopping 0.55(未確定) | shopping 0.96 |
| 歯医者 | reminder 1.00 | reminder 0.92 |
| 田中さんに連絡 | chat 0.60(未確定) | reminder 0.96 |
| 昨日のランチ 高かった(支出のつもり) | chat 0.92 | expense 1.00 |
| ファスト&スロー(あとで読むつもり) | chat 0.92 | note 0.98 |

- **限界:** 6 件、各 1 回だけ。返信は、質問を見てから手で書いた。比べたときの指示の文は今と同じだが、記録の渡し方(「記録:」の下に置く)は、あとで少し変えた。今の形では、4 回だけ試し、期待どおりの質問が返った。
- **まだ弱いところ:** 2 回目の質問が、返信を踏まえない例があった(「金曜の10時です」のあとに、買い物かを聞く)。6 件とも 1 回目の返信で確定するので、実際には出ない質問だった。
- **残り:** 返信に書いた日時や金額は、ピックアップに入らない(シナリオを、元の本文だけから作るため)。
