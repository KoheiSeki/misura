# Capture 分類の質問

Week 5 の Jev へ渡す質問の正本。policy version は `capture-route-v1`。route はこの質問の出力に含めない。

question_version: capture-classify-v2

## 質問

次の一文を、許可された category のどれか 1 つに分類する。説明文は返さない。

許可する category:

| category | 意味 |
| --- | --- |
| `shopping` | 買う、注文する、在庫を補う |
| `reminder` | 時刻や日付を伴う予定、想起。通院、受診、面談、会議、行事、点検、締め切りなど、日時を決めて行うことは、日時が書かれていなくても含む。「歯医者」のように、行き先だけのものも含む |
| `expense` | 金額を伴う支出の記録 |
| `note` | 後で読む、保管する情報 |
| `chat` | 会話、感想、上のどれにも決まらない雑談 |

出力:

| field | 型 | 制約 |
| --- | --- | --- |
| `category` | string | 上の 5 つのいずれか |
| `confidence` | number | `0` 以上 `1` 以下 |
| `urgencyScore` | number | `0` 以上 `1` 以下。Week 5 の policy は無視し、保存する urgency は `normal` |

`route`、聞き返し文、要約は返さない。

## Fake の規則

`FakeCaptureClassifier` は network を使わない。`docs/ai/evals/capture-route-v1.jsonl` の `rawText` と完全一致した行の `category` と `confidence` を返す。前後の空白を足した文字列は一致させない。`urgencyScore` は常に `0.5`。`question_version` は `capture-classify-v2`。

一致しない文章は `category=chat`、`confidence=0.5`、`urgencyScore=0.5` を返す。route は返さない。`decide_capture_route` が、confidence `0.70` 以上なら category を route にし、未満なら `clarify` にする。

質問文または許可 category を変えるときは、`question_version` を上げて dataset を新しいファイルに分ける。`capture-classify-v1` の行は書き換えない。

## 版の記録

### capture-classify-v2(2026-12-30)

`reminder` の意味だけを変えた。日時の書かれていない予定(「歯医者」「上司と面談」)が会話に分類され、日時を聞き返せなかったため。聞き返しの仕組みは [49](../architecture/49-guide-scenario-dates-and-amounts.md)。

データは [`capture-classification-v2.jsonl`](./evals/capture-classification-v2.jsonl) の 85 件。v1 の 60 件に 25 件を足した。「そのうち車検」は、種類ではなく日時を聞くのが正しいので、`shouldClarify` を false に変えた。

`jev-1.13.0` で比べた。数字は、正しい種類に、確信 0.70 以上で決まった回数。v1 の 60 件は 1 回ずつで、種類の正解(確信は見ない)。ほかは 3 回ずつ。

| 見たこと | v1 の文 | 案 A | 案 B | v2(採用) |
| --- | --- | --- | --- | --- |
| 日時の無い予定(10 件) | 6 / 30 | 24 / 30 | 8 / 30 | 30 / 30 |
| 行き先だけ(「皮膚科」など 5 件) | — | 0 / 15 | — | 6 / 15 |
| v1 の 60 件の種類 | 56 / 60 | 56 / 60 | 55 / 60 | 56 / 60 |
| 予定ではない文が、確信を持って予定になる | 0 | 0 | 2 | 0 |

- 案 A は、v2 の文から、「通院」「点検」と、行き先だけの文を除いたもの。案 B は「これからの予定、約束、締め切り、忘れずにすること。日時が書かれていなくてもよい」。
- 「美容院」「市役所」「ジム」は、確信が 0.70 に届かず、種類を聞く。
- 画面でも確かめた(2026-12-30)。「歯医者」(確信 0.99)と「上司と面談」(0.98)は、日時を聞かれる。「来週の水曜の15時です」と返すと「1月6日 水曜日 15:00」の予定に、「まだ決まっていません」と返すと、期限の無い予定になる。
- **分かっている悪化:** 「歯医者」に日時を聞き、「メモ」と返すと、予定のままになる(確信 0.86 前後。v1 の文では、メモになった)。日時の質問は、「メモ」という返し方を案内していないので、受け入れる。
