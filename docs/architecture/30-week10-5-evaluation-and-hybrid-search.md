# Week 10.5: 評価の仕組みと hybrid 検索

[実装スケジュール](./11-implementation-schedule.md) の Week 10.5 のうち、評価と検索の部分。画面の整理と UI は、別の文書で決める。

## このステップのゴール

AI の結果を「処理が成功したか」ではなく、品質として測れるようにする。分類と route の品質、検索の品質を、版の決まった評価データで測り、結果をレポートとして残す。同じ方法で、Jev、商用の LLM、手元で動かす open-weight モデルを比べられるようにする。検索には、キーワードと意味検索の順位をまとめる hybrid を足し、3 方式を数字で比べる。

デプロイの前に baseline を取っておくのは、本番化のあとの改善(チャット、Memory、serving)を、すべて同じ物差しで比べるため。

完了条件:

- 分類の評価データ(60 件以上)と、検索の評価データ(文書 60 件以上、質問 30 件以上)が、版つきで `docs/ai/evals/` にある
- `just eval-classification` と `just eval-search` が、指標、版、費用を含むレポートを `docs/ai/reports/` に書く
- Jev の baseline レポートがある。商用の LLM と、手元の open-weight モデル 1 つのレポートがある
- 検索の 3 方式(keyword、semantic、hybrid)の比較レポートがあり、既定の方式を数字で説明できる
- 通常の pytest と CI は、外部の API を呼ばない

## やらないこと

| 項目 | 理由 |
| --- | --- |
| 本番の分類器を LLM に切り替える | 評価の結果を見てから決める。この週は測るだけ |
| 検索の候補の絞り込みを DB(pgvector、pg_bigm)へ移す | 件数が少ないうちは Python 側で足りる。移すかは計測で決める |
| reranker、LLM による判定(LLM judge) | まず指標で測れるものから始める。Phase 14 の後 |
| CI で実モデルの評価を回す | 費用と、結果の揺れのため。手で実行する |
| 画面の変更(検索欄に hybrid を出すなど) | 画面の整理の文書でまとめて決める |
| カテゴリを増やす | 仕様の変更になる。評価で弱点が分かってから決める |

## 用語

| 用語 | 意味 |
| --- | --- |
| 評価データ | 入力と正解の組。JSON Lines で、ファイル名に版を付ける |
| suite | 評価の種類。`classification` と `search` の 2 つ |
| run | 1 回の評価の実行。suite、評価する実装、評価データの版を決めて、全件を流す |
| レポート | run の結果。人が読む Markdown と、機械が読む JSON の 2 つ |

## 評価データ

`docs/ai/evals/` に置き、Git で版を管理する。中身を変えたら、ファイル名の版を上げる(`-v1` → `-v2`)。既存の `capture-route-v1.jsonl` は、fake の分類器とテストが使う表なので、そのまま残し、評価には使わない。

### 分類: `capture-classification-v1.jsonl`

```json
{"caseId": "cls-001", "rawText": "牛乳を買う", "expectedCategory": "shopping", "shouldClarify": false, "tags": ["basic"]}
{"caseId": "cls-061", "rawText": "あれやっといて", "expectedCategory": "chat", "shouldClarify": true, "tags": ["ambiguous"]}
```

| 項目 | 意味 |
| --- | --- |
| `caseId` | 一意な ID。変えない |
| `rawText` | 記録の本文 |
| `expectedCategory` | 正解の category。`shopping`、`reminder`、`expense`、`note`、`chat` のどれか |
| `shouldClarify` | 人が見て、聞き返すべき曖昧な記録なら true |
| `tags` | 難しさの種類。集計を分けるのに使う |

構成:

- 5 つの category を 10 件以上ずつ。`shouldClarify: true` を 10 件以上
- tags の例: `basic`、`relative-date`(明日、来週)、`amount`(金額の書き方の揺れ)、`colloquial`(話し言葉、省略)、`notation`(かな、カナ、漢字、全角半角の揺れ)、`mixed`(2 つの category にまたがる)、`ambiguous`
- 正解は、Claude が案を作り、ユーザーが全件を確かめて確定する。迷った例は、迷った理由を `tags` に `disputed` として残し、集計から外せるようにする

### 検索: `capture-search-corpus-v1.jsonl` と `capture-search-queries-v1.jsonl`

```json
{"docId": "doc-001", "text": "牛乳を買う"}
```

```json
{"queryId": "q-001", "query": "ミルク", "relevantDocIds": ["doc-001"], "tags": ["synonym"]}
```

- 文書は、実際に記録しそうな本文を 60 件以上。5 つの category にまたがる
- 質問は 30 件以上。tags で `exact`(同じ語)、`synonym`(言い換え)、`paraphrase`(意味だけ近い)、`notation`(表記の揺れ)を分ける
- 正解は、関連する文書の ID の集合。関連の強さは段階を付けず、関連する / しないの 2 値にする

## 評価の runner

`apps/api/src/hibi/evals/` に置く。Hibi の adapter と policy をそのまま使うため、API と同じパッケージに入れる。業務の層からは import しない(依存は evals から業務の層への一方向)。

```text
hibi/evals/
  __main__.py        CLI。suite と実装を選んで run する
  datasets.py        評価データを読み、形を確かめる
  classification.py  分類の run
  search.py          検索の run
  metrics.py         指標の計算。純粋な関数だけ
  report.py          Markdown と JSON を書く
```

### 実行

```bash
just eval-classification --classifier jev
just eval-classification --classifier llm --base-url http://localhost:8080/v1 --model mlx-community/Qwen2.5-7B-Instruct-4bit --label local-qwen7b
just eval-search --embedder provider
```

- `--classifier` は `fake`、`jev`、`llm`。`--embedder` は `fake`、`provider`
- `llm` の接続先は、引数の `--base-url` と `--model` が設定値(`HIBI_OPEN_AI_*`)より優先する。API キーは設定値から読み、レポートには書かない
- `--repeats N` で同じ評価を N 回流し、指標を平均と標準偏差で出す。既定は 1
- `--max-cases N` で件数を絞れる。始める前に、呼び出す回数を表示する
- 実行中の失敗(timeout、不正な出力)は再試行せず、そのケースを「失敗」として数える。失敗の件数もレポートに出す
- 同時に呼ぶ数は既定 4。`--concurrency` で変える(手元のモデルは 1 が安全)

### 分類の run が測るもの

各ケースで `classify_capture` を呼び、`normalize_classification` と `decide_capture_route` を本番と同じ順で通す。

| 指標 | 内容 |
| --- | --- |
| 正解率 | category の一致率 |
| macro-F1 | category ごとの F1 の平均。件数の少ない category も同じ重みで見る |
| category ごとの precision / recall / F1 | どの category が弱いか |
| 混同行列 | どれをどれと間違えたか |
| 聞き返しの precision / recall | route が `clarify` になったことと、`shouldClarify` の一致 |
| calibration | confidence を 0.1 刻みの区間に分け、区間ごとの正解率と件数を並べる。route の閾値(0.70)が妥当かを見る |
| tags ごとの正解率 | 難しさの種類ごとの弱点 |
| latency | p50、p95 |
| 費用 | LLM のトークン数(入力、出力)。Jev は呼び出し回数 |
| 失敗 | timeout、不正な出力の件数 |

### 検索の run が測るもの

コーパスを `SearchDocument` に変え、本番と同じ順位付けの関数を呼ぶ。DB は使わない。意味検索の embedding は、run の最初にコーパス全体を 1 回作る。

本番の embedding は `vector(8)` で、実際のモデルの品質には小さい。評価では、`--dimensions` で次元を変えて(例: 256)、本番の 8 次元との差を測る。DB と本番の次元は、この週は変えない。

| 指標 | 内容 |
| --- | --- |
| Recall@5、Recall@10 | 正解が上位に入る割合 |
| MRR | 最初の正解の順位の逆数の平均 |
| nDCG@5 | 順位と関連の両方を見る(関連は 2 値) |
| tags ごとの Recall@5 | 言い換えや表記揺れへの強さ |
| latency | 質問 1 件あたりの p50、p95(質問の embedding を含む) |

### レポート

`docs/ai/reports/YYYY-MM-DD-<suite>-<label>.md` と、同じ名前の `.json`。`label` の既定は実装の名前。

どちらにも、次の情報を必ず残す。後で同じ run を再現できるようにするため。

- 実行日時、git の commit SHA、作業ツリーに未 commit の変更があったか
- 評価データのファイル名と、中身の SHA-256
- 実装の名前、model、base URL の host(キーは書かない)、question / prompt の版、temperature、repeats
- 指標と、ケースごとの予測(JSON だけ)

レポートの本文は英語で書く。ポートフォリオとしても読まれる前提のため。

## LLM の分類器

`hibi/ai/llm_classifier.py` に `LlmCaptureClassifier` を足す。`CaptureClassifier` の Protocol を満たし、OpenAI 互換の chat completions を JSON の出力で呼ぶ。

- 出力は `{"category": "...", "confidence": 0.0〜1.0, "urgency": 0.0〜1.0}`。Pydantic で読み、不正なら例外にせず `category: "unknown"`、`confidence: 0` を返す。`normalize_classification` が chat の確信度 0 に置き換え、route は `clarify` になる(本番の扱いと同じ)
- timeout、接続、rate limit、5xx は `ClassificationTimeoutError` にする(Jev と同じ)
- prompt の版は `capture-llm-classify-v1`。`question_version` は引数をそのまま返す
- temperature は 0
- トークン数を返せるよう、client は usage を一緒に返す。`record_llm_call()` も呼ぶ
- この週は、`hibi/ai/factory.py` に繋がない。評価の runner だけが使う。本番を切り替えるかは、レポートを見て別に決める

LLM が出す confidence は、モデル自身の申告で、Jev の confidence と性質が違う。そのまま閾値 0.70 で比べてよいかは、calibration の表で確かめる。この確認自体が、この週の成果の 1 つ。

## hybrid 検索

`hibi/modules/captures/search.py` に `rank_captures_by_hybrid` を足す。

- キーワードと意味検索の順位を、Reciprocal Rank Fusion でまとめる。`score(d) = Σ 1 / (k + rank(d))`、`k = 60`、rank は 1 始まり
- 片方にしか出ない文書は、出た方の項だけを足す
- 同点は capture ID の昇順(既存の 2 方式と同じ)
- mode に `hybrid` を足す(`CAPTURE_SEARCH_MODE_HYBRID`)。API の `mode` で選べる。既定は `keyword` のまま変えない
- `just openapi` で client を再生成する。画面は変えない

既定の方式を `hybrid` に変えるかは、比較レポートで決める。`hybrid` の MRR と Recall@5 が、どちらも 2 方式以上なら変える。変えるのは、画面の整理の作業で検索欄と一緒に行う。

## 障害

| 起きること | 扱い |
| --- | --- |
| 評価データの形が不正 | 最初に全件を確かめ、どの行のどの項目かを示して止まる。1 件も呼ばない |
| モデルの timeout、不正な出力 | そのケースを失敗として数え、続ける |
| 途中で止めた(Ctrl-C) | レポートは書かない。部分的な結果を正しい結果に見せないため |
| API キーが無い | `jev`、`llm`、`provider` は始める前に止まる。`fake` は動く |

## テスト

通常の pytest に足す。どれも外部の API を呼ばない。

- `metrics.py`: 正解率、macro-F1、precision / recall、混同行列、calibration の区間、Recall@K、MRR、nDCG。手で計算できる小さな入力で確かめる。0 件や、正解が無いときの割り算も
- `datasets.py`: 正しいファイルを読める。不正な category、重複した ID、存在しない `relevantDocIds` を、行番号つきで拒む
- `rank_captures_by_hybrid`: 両方に出る文書が上に来る。片方だけの文書も残る。同点は ID 順。他人の行と未完了の行は出ない
- `LlmCaptureClassifier`: 偽の client で、正しい出力、不正な JSON、範囲外の confidence、例外の変換、usage の受け渡し
- runner: fake の分類器と fake の embedder で run し、レポートの必須項目(SHA、データの hash、指標)が出る
- 検索の API: `mode=hybrid` を受け付ける

## 実装順

1. 評価データの形と読み込み(`datasets.py`)。分類の評価データの案を作り、ユーザーが確定する
2. 指標(`metrics.py`)
3. 分類の run とレポート。fake と Jev で baseline を取る
4. `LlmCaptureClassifier`。商用の LLM と、手元の open-weight モデルで run する
5. 検索の評価データ、`rank_captures_by_hybrid`、`mode=hybrid`、検索の run
6. 3 方式の比較レポートと、既定の方式の判断を、この文書の末尾に記録する

## 結果と判断

2026-12-09 時点の baseline。数字は、各レポートの値をそのまま書く。評価データは、分類が 60 件、検索が文書 65 件と質問 32 問。

### 分類

| 実装 | Accuracy | macro-F1 | clarify F1 | latency p50 | 呼び出し数 | 入力 / 出力トークン | レポート |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Jev | 0.917 | 0.916 | 0.381 | 164.7 ms | 60 | 29,259 / 4,093 | [jev](../ai/reports/2026-11-30-classification-jev.md) |
| gpt-4o-mini(3 回) | 0.950 | 0.951 | 0.000 | 1,243.4 ms | 180 | 35,556 / 3,273 | [openai-gpt-4o-mini](../ai/reports/2026-12-02-classification-openai-gpt-4o-mini.md) |
| Qwen2.5-7B 4bit(3 回、手元) | 0.750 | 0.717 | 0.000 | 1,276.5 ms | 180 | 36,261 / 3,420 | [local-qwen2.5-7b](../ai/reports/2026-12-02-classification-local-qwen2.5-7b.md) |

- accuracy は gpt-4o-mini が最も高い。Jev は 0.917 で、latency は 1 桁小さい。Qwen は 0.750 で、chat を note に誤る傾向がある
- Jev は 1 回だけの run。run のたびに値が動くことを確認しているので、比べるときは `--repeats 3` で測り直す
- 閾値 0.70(clarify にする境目)は、Jev の calibration に合わせた値。Jev は 0.70 以上の区間の accuracy が 1.000(0.7 から 0.8 は 3 件)、0.6 から 0.7 は 0.600(5 件)。LLM は、confidence が 0.7 を下回る出力がほとんどなく(gpt-4o-mini は 180 件中 0 件、Qwen は 0 件)、clarify の F1 が 0.000。Qwen の 0.8 台は accuracy が 0.273(33 件)で、confidence が正解率を表していない
- 判断: 本番の分類器を LLM に切り替えるかは、この週では決めない。切り替えるなら、閾値を LLM の calibration から決め直す

### 検索

この表は、tokenizer の改善(下の「keyword の語の分け方」)の**前**の値。改善後の値は、そこと、「embedding の次元」にある。

| 次元 | Mode | Recall@5 | Recall@10 | MRR | nDCG@5 | latency p50 |
| --- | --- | --- | --- | --- | --- | --- |
| 8(本番) | keyword | 0.328 | 0.328 | 0.308 | 0.307 | 1.1 ms |
| 8(本番) | semantic | 0.477 | 0.616 | 0.372 | 0.365 | 290.0 ms |
| 8(本番) | hybrid | 0.562 | 0.670 | 0.474 | 0.468 | 303.2 ms |
| 256 | keyword | 0.328 | 0.328 | 0.308 | 0.307 | 1.0 ms |
| 256 | semantic | 0.814 | 0.869 | 0.772 | 0.762 | 300.8 ms |
| 256 | hybrid | 0.709 | 0.764 | 0.679 | 0.654 | 301.1 ms |

レポート: [8 次元](../ai/reports/2026-12-09-search-provider-8d.md)、[256 次元](../ai/reports/2026-12-09-search-provider-256d.md)。

tag ごとの Recall@5(各 tag 8 問)。

| 次元 | tag | keyword | semantic | hybrid |
| --- | --- | --- | --- | --- |
| 8 | exact | 1.000 | 0.625 | 1.000 |
| 8 | synonym | 0.000 | 0.688 | 0.688 |
| 8 | notation | 0.125 | 0.375 | 0.375 |
| 8 | paraphrase | 0.188 | 0.219 | 0.188 |
| 256 | exact | 1.000 | 1.000 | 1.000 |
| 256 | synonym | 0.000 | 1.000 | 1.000 |
| 256 | notation | 0.125 | 0.375 | 0.375 |
| 256 | paraphrase | 0.188 | 0.881 | 0.463 |

- 規則(hybrid の MRR と Recall@5 が、どちらも 2 方式以上なら既定を hybrid にする)は、本番の 8 次元では満たす。256 次元では満たさない。semantic が最も高く、hybrid は Recall@5 で 0.105、MRR で 0.093 低い
- 256 次元で hybrid が下がるのは paraphrase(semantic 0.881、hybrid 0.463)。RRF は順位だけを足すので、語が重ならない質問で keyword が返す関係のない文書が、semantic の正解を押し下げる。8 次元では semantic が弱く、keyword の exact の強みが足しになっていた
- latency の差は、質問の embedding を作る API の時間(約 290 から 300 ms)がほとんど。hybrid が足す時間は、8 次元で約 13 ms
- 質問は 32 問で、tag ごとは 8 問。1 問の違いで tag の値が 0.1 前後動くので、差が小さい項目(paraphrase の 8 次元など)は、方式の優劣とは言えない
- 判断: 本番の embedding の次元は 256 に上げる(下の「embedding の次元」)。256 次元では semantic だけが最も高く、hybrid は規則を満たさないので、**hybrid を既定にはしない**。既定を semantic にするかは、規則の対象ではないので、画面の整理の作業で、検索欄と一緒に決める

### embedding の次元

tokenizer の改善の後に、`--dimensions` を 8、32、64、128、256 に変えて測った。レポート: [8 次元](../ai/reports/2026-12-09-search-provider-8d-tokens.md)、[32 次元](../ai/reports/2026-12-09-search-provider-32d.md)、[64 次元](../ai/reports/2026-12-09-search-provider-64d.md)、[128 次元](../ai/reports/2026-12-09-search-provider-128d.md)、[256 次元](../ai/reports/2026-12-09-search-provider-256d-tokens.md)。keyword は、どの次元でも Recall@5 0.359、MRR 0.363(embedding を使わないため)。

| 次元 | 1 行の容量 | semantic Recall@5 / MRR | hybrid Recall@5 / MRR | hybrid が規則を満たすか |
| --- | --- | --- | --- | --- |
| 8(今の本番) | 40 B | 0.477 / 0.372 | 0.594 / 0.518 | 満たす |
| 32 | 136 B | 0.592 / 0.540 | 0.569 / 0.587 | 満たさない(Recall@5 は semantic が上) |
| 64 | 264 B | 0.727 / 0.631 | 0.703 / 0.672 | 満たさない |
| 128 | 520 B | 0.802 / 0.667 | 0.725 / 0.674 | 満たさない |
| 256 | 1,032 B | **0.814 / 0.772** | 0.741 / 0.723 | 満たさない |

- semantic は、次元が上がるほど良くなる。Recall@5 は 128 次元でほぼ頭打ち(8 から 256 次元への改善 +0.337 のうち、128 次元で +0.325)。MRR は 128 次元から 256 次元でも伸びる(0.667 から 0.772)
- 256 次元の semantic は、paraphrase が 0.881、synonym が 1.000、exact が 1.000。8 次元の hybrid(0.594)より、次元を上げた semantic だけのほうが高い
- hybrid が semantic を上回るのは、8 次元だけ。128 次元と 256 次元でも、paraphrase で hybrid が semantic を下回る(128 次元で 0.400 対 0.769、256 次元で 0.463 対 0.881)

**費用**

- **API の費用は、次元によって変わらない。** 課金は入力トークン数で、`text-embedding-3-small` は 100 万トークンあたり $0.02(2026-12 に確認した公開価格)。同じ文(`牛乳を買う`)を `dimensions` 8 と 256 で送り、どちらも 8 トークンであることを確かめた。評価データの平均は、文書 13.6 トークン、質問 6.5 トークン(`cl100k_base`で数えた)。14 トークンの文を 100 万件 embedding にして、約 1,400 万トークン、約 $0.28。実際のメモは長い可能性があるが、1 件 100 トークンでも 100 万件で $2.00
- **容量:** pgvector の `vector(n)` は、1 行 `4n + 8` バイト。8 次元の 26 倍(1,032 B)。1 人 1 万件で約 10 MB、100 万件で約 1 GB
- **検索の計算時間:** 今の検索は、利用者の完了したメモを全部読み、Python で順位を付ける。ランダムなベクトルで semantic の順位付けだけを測ると、1,000 件で 3.9 ms(8 次元)と 19.3 ms(256 次元)、10,000 件で 40.9 ms と 197.9 ms。質問の embedding の API(約 300 ms)に比べて、1,000 件なら無視できる。10,000 件で約 200 ms 増えるので、それを超える規模では、pgvector の索引へ移すことを検討する。DB から行を読む時間は、測っていない

**判断: 本番の次元を 256 に上げる。**

- 理由: semantic だけで、全指標が最も高い(Recall@5 0.814、MRR 0.772)。hybrid の調整(重み、`k`)が要らない。API の費用は変わらず、容量と計算時間は、個人のメモの規模では小さい
- 128 次元は、Recall@5 が 0.802 でほぼ同等で、容量が半分。メモが 10 万件を超えて、容量や計算時間が問題になるときの代替になる。MRR は 0.667 で、256 次元に及ばない
- 限界: 質問は 32 問で、MRR の差(0.667 と 0.772)が本当の差かは、この評価データでは確かめられない。評価データは短い文で、実際のメモの長さや書き方とは違う可能性がある

**次元を上げる作業(別の作業として計画する)**

- DB の列を `Vector(8)` から `Vector(256)` に変える migration と、`CAPTURE_EMBED_DIMENSIONS` の変更
- **版(`CAPTURE_EMBED_VERSION`)を上げる。** 次元が違っても同じ版のままだと、保存済みの 8 次元のベクトルと 256 次元の質問が、版の確認を通り抜け、比べる段階で失敗する
- 保存済みの embedding の作り直し(トークン数が小さいので、費用は小さい)。作り直す間の検索の扱いを決める
- fake の embedder(hash のベクトル)は `CAPTURE_EMBED_DIMENSIONS` を使うので、次元を変えると、fake を使うテストの期待値が変わらないかを確かめる
- 評価の既定の次元(`--dimensions` を省いたときの値)も、本番と同じ 256 になる。baseline を比べるときは、label に次元を含める

**実施(2026-12-09)**

計画: [2026-12-09-embedding-256-dimensions.md](../superpowers/plans/2026-12-09-embedding-256-dimensions.md)。定数は 256 と `capture-embed-v2`、DB は migration `20261209120000_capture_embeddings_256.sql` で `vector(256)` と、同じ値の check 制約にした。

- migration は、embedding の行を消してから、列の型と制約を変える。8 次元の行が残る DB に当てて、失敗せず、行が 0 件になり、Capture 本体は残ることを確かめた。embedding は、完了した Capture の処理が作り直す。作り直すまで、その Capture は、semantic の対象にならず、keyword では見つかる
- 本物の provider が、256 次元を返すことを、live のテストで確かめた
- 本番の既定(`--dimensions` を省く)で測り直したレポート([provider-prod-default](../ai/reports/2026-12-09-search-provider-prod-default.md))は、`--dimensions 256` の baseline と、指標が小数 3 桁まで一致した(keyword 0.359 と 0.363、semantic 0.814 と 0.772、hybrid 0.741 と 0.723)
- **embedding の API は、同じ文でも、呼ぶたびに、わずかに違うベクトルを返す。** 同じ文(`ミルク`)を、同じ `dimensions=256` で 3 回送ると、ベクトルは一致せず(各要素の差の最大が 2.7e-4)、cosine 類似度は 0.999999 だった。そのため、同じ条件で測り直すと、類似度がほぼ同じ文書どうしの順位が、入れ替わることがある。上の測り直しでは、96 件(質問 32 問 x 3 mode)のうち 49 件で、順位が入れ替わった(semantic と hybrid のみ。keyword は、embedding を使わないので、一致する)。入れ替わりは、ほとんどが隣り合う 2 件で、位置は 10 位から 60 位のあたりが中心。指標への影響は、hybrid の MRR で 0.0001 以下。tag ごとの数字の違いは、質問が 8 問なので、1 問の入れ替わりでは動かない範囲だった。差が 3 桁目に出る比較は、方式の優劣として読まない

### keyword の語の分け方

#### 改善前

- keyword の notation は Recall@5 0.125(8 問のうち 1 問)。synonym は 0.000
- notation の質問のうち、keyword で正解の文書に語が一致するのは `１２００円` だけ。`こーひー`、`珈琲`、`ぎゅうにゅう`、`ﾗﾝﾁ`、`ワイファイ`、`スイカ`、`振込み` は一致しない
- 8 次元の semantic も、notation の正解は 2 位から 28 位に散る(`珈琲` が 2 位、`振込み` が 28 位)。256 次元でも `ぎゅうにゅう` は 51 位で、notation の Recall@5 は 0.375 のまま
- Task 9 の見積り(NFKC と casefold で語を分けた場合を、評価データで数えたもの。実測ではない): 一致する質問は 1 問から 2 問に増える(`ﾗﾝﾁ` が一致する)。ひらがなをカタカナにそろえると、`こーひー` が加わって 3 問。残りの `珈琲`、`ぎゅうにゅう`、`ワイファイ`、`スイカ`、`振込み` は、別の文字種や送り仮名の違いで、正規化では一致しない
- 判断: Task 9 は、2 段階で進める。A は、表記をそろえる(NFKC と小文字化、英字を語にする)。これを先に行い、効果を測る。B は、ひらがなをカタカナにそろえる。効果が評価データでは 1 問(`こーひー`)だけなので、A の結果を見てから、行うかを決める。辞書で `珈琲` と `コーヒー` を結ぶ対応は、行わない。semantic 検索に任せる。改善後の数字と、B を行うかの判断は、下の「改善後」に書いた

#### 改善後(A: 表記をそろえる)

`tokenize_text` に、NFKC 正規化と casefold をかけ、英字の連なりも語にした。改善後のレポート: [8 次元](../ai/reports/2026-12-09-search-provider-8d-tokens.md)、[256 次元](../ai/reports/2026-12-09-search-provider-256d-tokens.md)。

| 次元 | Mode | 指標 | 改善前 | 改善後 |
| --- | --- | --- | --- | --- |
| どちらも | keyword | Recall@5 / MRR / nDCG@5 | 0.328 / 0.308 / 0.307 | 0.359 / 0.363 / 0.356 |
| どちらも | semantic | Recall@5 / MRR | 8 次元 0.477 / 0.372、256 次元 0.814 / 0.772 | 変化なし |
| 8 | hybrid | Recall@5 / Recall@10 | 0.562 / 0.670 | 0.594 / 0.686 |
| 8 | hybrid | MRR / nDCG@5 | 0.474 / 0.468 | 0.518 / 0.512 |
| 256 | hybrid | Recall@5 / Recall@10 | 0.709 / 0.764 | 0.741 / 0.780 |
| 256 | hybrid | MRR / nDCG@5 | 0.679 / 0.654 | 0.723 / 0.697 |

- notation の keyword は Recall@5 0.125 から 0.250、hybrid は 0.375 から 0.500。順位が変わった質問は、2 問だけ(8 次元と 256 次元で同じ)
  - `ﾗﾝﾁ`: keyword は見つからない状態から 1 位。hybrid は、8 次元で 8 位から 1 位、256 次元で 10 位から 1 位
  - `１２００円`: keyword は 4 位から 1 位。hybrid は 2 位から 1 位
- exact は 1.000 のまま。synonym と paraphrase、semantic の数字は変わらない。意図しない変更は混ざっていない
- 見積り(NFKC と casefold で 2 問)と、実測は一致した
- 判断(規則): 256 次元で semantic が hybrid を上回る点は変わらない(Recall@5 0.814 と 0.741、MRR 0.772 と 0.723)。差は、改善前の 0.105 と 0.093 から、0.073 と 0.049 に縮まった。8 次元では、hybrid の優位が広がった(Recall@5 0.594、semantic は 0.477)
- 判断(B): **ひらがなをカタカナにそろえる B は、見送る。** 効果が評価データでは `こーひー` の 1 問だけで、評価データに合わせた調整になりやすいため。実際の入力での頻度を示す根拠も、今は無い。頻度が分かったときに、改めて検討する

### hybrid の RRF の重み(再計算)

256 次元で hybrid が semantic を下回るのは、paraphrase(semantic 0.881、hybrid 0.463)。RRF の `k` と keyword の重みを変えると、paraphrase が戻るかを、レポート([256 次元](../ai/reports/2026-12-09-search-provider-256d-tokens.json)、[8 次元](../ai/reports/2026-12-09-search-provider-8d-tokens.json))の `cases` にある全件の順位から、API を呼ばずに再計算した。点は `重み / (k + 順位)` で、keyword の重みだけを変える。`k=60`、重み 1.0(今の実装)の数字が、レポートの値と一致することを確かめてある(256 次元で Recall@5 0.741、MRR 0.723)。この再計算は、実装していない。

256 次元(semantic だけは、Recall@5 0.814、MRR 0.772)。

| `k` | keyword の重み | 全体 Recall@5 / MRR | exact | notation | paraphrase |
| --- | --- | --- | --- | --- | --- |
| 60 | 1.0(今) | 0.741 / 0.723 | 1.000 | 0.500 | 0.463 |
| 60 | 0.1 | 0.802 / 0.736 | 1.000 | 0.438 | 0.769 |
| 10 | 0.5 | 0.809 / 0.756 | 1.000 | 0.500 | 0.738 |
| 10 | 0.1 | 0.814 / 0.773 | 1.000 | 0.375 | 0.881 |

8 次元(今の実装は、Recall@5 0.594、MRR 0.518)。

| `k` | keyword の重み | 全体 Recall@5 / MRR | exact | notation | paraphrase |
| --- | --- | --- | --- | --- | --- |
| 60 | 1.0(今) | 0.594 / 0.518 | 1.000 | 0.500 | 0.188 |
| 60 | 0.25 | 0.531 / 0.465 | 0.875 | 0.438 | 0.125 |
| 60 | 0.1 | 0.547 / 0.415 | 0.750 | 0.438 | 0.312 |
| 10 | 0.5 | 0.625 / 0.474 | 1.000 | 0.500 | 0.312 |
| 10 | 0.1 | 0.477 / 0.424 | 0.625 | 0.375 | 0.219 |

- **keyword を弱めると、paraphrase は戻る。** 256 次元で 0.463 から、最大 0.881 まで。原因が「keyword が返す関係のない文書が、semantic の正解を押し下げる」ことは、裏づけられた
- **トレードオフがある。** 256 次元では、exact は 1.000 のまま保たれるが、notation が 0.500 から 0.375 に下がる。重みを下げるほど、hybrid は semantic だけに近づき(`k=10`、重み 0.1 で 0.814 と 0.773、semantic だけと同じ)、keyword の長所(`ﾗﾝﾁ` などの表記の違い)を失う。8 次元では、exact も 1.000 から 0.625 から 0.875 に下がる
- 256 次元の中間の設定(`k=10`、重み 0.5)は、exact と notation を今のまま保ち、paraphrase を 0.738 まで戻し、全体の Recall@5 は 0.809 と、semantic だけの 0.814 にほぼ並ぶ。MRR は 0.756 で、semantic だけの 0.772 に及ばない。折り合いの候補になる
- 8 次元では、今の設定(`k=60`、重み 1.0)を超える設定が、一貫して見つからない。Recall@5 だけが上がる設定(`k=10`、重み 0.5 で 0.625)は、MRR が 0.474 に下がる
- **判断: 実装しない。** 質問は 32 問、paraphrase は 8 問で、`k` と重みの 2 つを動かして最良の設定を選ぶと、評価データに合わせた調整になる。8 次元の数字が不規則に揺れるのも、その兆候。本番の次元の判断が先で、256 次元に上げて hybrid を使うなら、`k=10`、重み 0.5 のような中間の設定を、**質問を増やした評価データで確かめてから**検討する。256 次元で semantic だけを使うなら、重みは要らない

### hybrid の重みの決定(v2、2026-12-12)

前の節は、「質問を増やした評価データで確かめてから」決める、と結論した。固有名詞の文書 14 件と質問 18 問(`proper-noun`)を足した v2(65 文書から 79 文書、32 問から 50 問。`capture-search-corpus-v2.jsonl`、`capture-search-queries-v2.jsonl`。v1 は書き換えていない)で、実 provider(`text-embedding-3-small`、256 次元)を使って測り、設定を選んだ。

**選ぶ基準(測る前に決めた)。** 候補は、`k` が 10、30、60、keyword の重みが 0.25、0.5、0.75、1.0 の 12 通り。次の 4 つをすべて満たす設定のうち、MRR が最も高いものを選ぶ。

- 全体の Recall@5 が、semantic だけより、0.03 以上は下がらない
- `proper-noun` の Recall@5 が、semantic だけ以上
- `exact` の Recall@5 が 1.000
- `paraphrase` の Recall@5 が、semantic だけより、0.10 以上は下がらない

質問は 50 問で、1 問の違いで、値が 0.02 から 0.06 動く。この幅に収まる差は、優劣として扱わない。

**結果。** semantic だけは、Recall@5 0.861、MRR 0.834、`proper-noun` 0.944、`exact` 1.000、`paraphrase` 0.905、`notation` 0.455。keyword だけは、Recall@5 0.490、MRR 0.498。hybrid の 12 通り(Recall@5 は全体):

| `k` | 重み | Recall@5 | MRR | proper-noun | paraphrase | notation | 基準 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 10 | 0.25 | 0.867 | 0.827 | 0.944 | 0.885 | 0.500 | 通過 |
| 10 | 0.5 | 0.863 | 0.821 | 0.944 | 0.815 | 0.545 | 通過 |
| 10 | 0.75 | 0.838 | 0.806 | 0.944 | 0.690 | 0.545 | 不通過(paraphrase) |
| 10 | 1.0 | 0.814 | 0.793 | 0.944 | 0.570 | 0.545 | 不通過(全体、paraphrase) |
| 30 | 0.25 | 0.863 | 0.820 | 0.944 | 0.815 | 0.545 | 通過 |
| 30 | 0.5 | 0.819 | 0.816 | 0.944 | 0.595 | 0.545 | 不通過(全体、paraphrase) |
| 30 | 0.75 | 0.819 | 0.804 | 0.944 | 0.595 | 0.545 | 不通過(全体、paraphrase) |
| 30 | 1.0 | 0.814 | 0.791 | 0.944 | 0.570 | 0.545 | 不通過(全体、paraphrase) |
| 60 | 0.25 | 0.819 | 0.819 | 0.944 | 0.595 | 0.545 | 不通過(全体、paraphrase) |
| 60 | 0.5 | 0.819 | 0.814 | 0.944 | 0.595 | 0.545 | 不通過(全体、paraphrase) |
| 60 | 0.75 | 0.819 | 0.803 | 0.944 | 0.595 | 0.545 | 不通過(全体、paraphrase) |
| 60 | 1.0(それまでの既定) | 0.814 | 0.789 | 0.944 | 0.570 | 0.545 | 不通過(全体、paraphrase) |

`exact`(1.000)、`synonym`(1.000)、`unseen`(1.000)は、12 通りすべてで、semantic だけと同じ。

**選んだ設定: `k=10`、keyword の重み 0.25。** 基準を満たす 3 通りのうち、MRR が最も高い(0.827)。この 3 通りの MRR の差(0.820 から 0.827)は、1 問の違いより小さく、優劣はない。そのうえで、`paraphrase` の下がり方が最も小さい(0.905 から 0.885)ものを、ユーザーが選んだ。前の節の、v1 での中間の設定(`k=10`、重み 0.5)は、v2 では、`paraphrase` が 0.815 と、基準すれすれになる。

**選ばなかった設定。**

- `k=10`、重み 0.5 と `k=30`、重み 0.25: 基準は満たすが、`paraphrase` が 0.815 で、0.805 の下限に近い。MRR は、わずかに低い
- 重みが 0.75 以上、または `k=60`: `paraphrase` が 0.570 から 0.690(重みが 0.75 以上)、または 0.595(`k=60` と `k=30` の重み 0.5 以上)に下がる。keyword だけに出た文書が、semantic の上位の文書を押し下げる。それまでの既定(`k=60`、重み 1.0)も、ここに入る

**この結果から分かること、分からないこと。**

- 選んだ設定は、semantic だけと比べて、全体の Recall@5 が 0.861 から 0.867、`notation` が 0.455 から 0.500 に上がる。MRR は 0.834 から 0.827 と、1 問の違いより小さい差で下がる。それ以外の観点は同じ
- **固有名詞では、hybrid の利点が、このデータでは、数字に出なかった。** semantic だけで、`proper-noun` は 0.944、モデルが知らない名前(`unseen`)は 1.000 だった。hybrid にしても、同じ値で、取りこぼす 1 問も、同じ質問。keyword が、semantic の取りこぼしを拾う場面は、確かめられていない。hybrid を既定にする理由は、数字ではなく、固有名詞を拾えないリスクを避ける、保険として(2026-12-12 の本人の判断)
- 設定は、候補の端(`k` が最小、重みが最小)にある。あらかじめ決めた候補の範囲の外(`k=5`、重み 0.1 など)は、測っていない。範囲を広げて動かすと、評価データに合わせた調整になるため、広げない。重みを 0 にすると、semantic だけと同じになる
- 質問は 50 問、`proper-noun` は 18 問。差が 1 問の違いに収まる設定の間では、優劣をつけられない

### keyword 検索の方式の決定(v3、2026-12-15)

keyword の語の分け方を、評価データで比べた。基準は、測る前に [36](./36-keyword-search-evaluation-criteria.md) に決めて、測定の後に動かしていない。

**決定: 今の方式(A: `tokenize_text` と TF-IDF)のまま。ただし、これは短い文での結論で、エンジンの方式の決定は、長い文での再測定の後に行う。**

**比べたもの。** A(今の方式)、C(pgroonga の既定の設定、2 つ組)、D(sudachi の形態素解析と、A と同じ TF-IDF)。embedder は実 provider(`text-embedding-3-small`、256 次元)、hybrid は `k=10`、keyword の重み 0.25 で、全方式で同じ。データは v3(文書 113 件、質問 77 問)。

**測定の道具の確認。** v2(50 問)で、A を測り直した(v3 に足した `tokenization` の質問を含まない)。keyword と semantic は、`v2-a-recheck` と同じ数字。hybrid は、Recall@5 が 0.867 で同じ、MRR が 0.827(`v2-a-recheck` のレポートは 0.823。provider の embedding が、呼ぶたびにわずかに違うため)。この確認のレポートは、commit していない。

#### 結果(v3)

| 指標 | A | C(pgroonga) | D(sudachi) |
| --- | --- | --- | --- |
| keyword だけ: Recall@5 | 0.556 | 0.518 | 0.727 |
| keyword だけ: `tokenization`(27 問) | 0.679 | 0.627 | 0.963 |
| keyword だけ: `notation`(11 問) | 0.273 | 0.182 | 0.636 |
| keyword だけ: `false-positive`(3 問) | 1.000 | 1.000 | 1.000 |
| hybrid: Recall@5 | 0.860 | 0.869 | 0.862 |
| hybrid: MRR | 0.885 | 0.878 | 0.860 |
| hybrid: `tokenization` | 0.920 | 0.938 | 0.920 |
| hybrid: `exact` | 1.000 | 1.000 | 1.000 |
| hybrid: `proper-noun` | 0.944 | 0.944 | 0.944 |
| hybrid: `paraphrase` | 0.835 | 0.855 | 0.855 |

keyword だけの、分類ごとの Recall@5(A、C、D の順): `compound` 0.292、0.958、0.958。`conjugation` 1.000、0.125、1.000。`particle` 1.000、0.250、1.000。`okurigana` 0.458、0.458、1.000。`long-vowel` 0.500、0.750、1.000。`short-term` 0.583、0.938、0.792。`paraphrase` 0.350、0.100、0.200。

keyword 検索の速さ(疑似データ。1 件が平均 6.5 語。質問 10 本を 5 回ずつ。2 回測って、同じ結論):

| 方式 | 5,000 件の p95(上限 100 ms) | 20,000 件の p95(上限 500 ms) |
| --- | --- | --- |
| A | 54 ms | 163 ms |
| C | 3 ms | 5 ms |
| D | **125 ms**(2 回目は 121 ms) | 490 ms(2 回目は 455 ms) |

C の索引の作成は、5,000 件と 20,000 件で、0.5 秒と 0.6 秒。D の辞書の読み込みは 0.04 秒。D のパッケージは、約 204 MB(`sudachidict_core` が 199 MB)。`docker build` は、実行していない。

#### 基準への照合

| 基準 | C | D |
| --- | --- | --- |
| 1 `tokenization` の keyword が、A より 0.15 以上高い。`notation` が下がらない | **不合格**(-0.052。`notation` は -0.091 で、許容の端) | 合格(+0.284) |
| 2 偽陽性が増えすぎない(`false-positive` の Recall@5) | 合格 | 合格 |
| 3 hybrid の Recall@5 と MRR が、A より 0.03 以上は下がらない | 合格 | 合格(MRR は -0.025 で、境界に近い) |
| 4 `exact` が 1.000、`proper-noun` が A 以上、`paraphrase` が 0.05 以上は下がらない | 合格 | 合格 |
| 5 性能 | 合格 | **不合格**(5,000 件で 125 ms) |
| D の運用(イメージの増分が 150 MB 以下) | - | 超える(約 204 MB。ただし、下の優先度の判断を参照) |

基準 36 の段階 4 の規則(合格した方式が無ければ、A のまま)を、そのまま適用した。段階 3(重みの再決定)は、合格した方式が無いので、行っていない。

#### 優先度の判断(2026-12-15、本人)

一番重視するのは、精度とレスポンスの SLA。イメージの大きさは、GB 単位で増えなければ、問題にしない。この判断で、判定は変わらない。D は、イメージの大きさの条件に関係なく、レスポンスの基準 5 で不合格、C は、精度の基準 1 で不合格。基準の文書は、書き換えていない。

#### 分かったこと

- **D の分け方の質は、確認できた。** keyword の `tokenization` が 0.679 から 0.963。活用、送り仮名、長音、助詞を含む質問で、A と C の弱点を補った。落ちたのは、分け方ではなく、作り。今の作りは、検索のたびに、全文書を sudachi で解析し直すので、件数に比例して遅くなる
- **C(2 つ組)は、複合語と短い語に強く、活用、助詞、言い換えに弱い。** 速さと運用(依存が増えない、DB で検索できる)は、優れる。分け方の質は、A より低かった
- **hybrid では、差が小さい。** `tokenization` の hybrid は、A、C、D で 0.920、0.938、0.920。semantic が、keyword の弱さを、補っている。keyword だけの改善が、hybrid の数字に出ていない
- **hybrid の `MRR` は、D で -0.025。** 基準には収まるが、A より低い

#### この結論の限界

- **文書が、とても短い。** v3 の文書は、平均 12 文字、最長 22 文字。実際の記録には、数行の複雑な文が含まれる。語の分け方の違いは、文が長いほど、効く機会が増える。長い文では、embedding が細かい語(固有名詞、数字)を捉えにくくなり、keyword の役割が大きくなる可能性がある。**短い文での「A のまま」は、長い文でも成り立つとは限らない。** 形態素解析の D が、長い文で A より高い精度を出す見込みは強い。2 つ組の C は、長い文で、偶然に重なる組が増えて、偽陽性が増える恐れがあり、同じとは言えない。いずれも、測っていない見立て
- **基準 2 の限界。** `false-positive` は 3 問で、Recall@5 は、正解が上位に入るかだけを見る。「京都」で「東京都」が混ざっても、正解も入っていれば、1.000 のまま。2 つ組の偽陽性は、この基準では測れていない
- **性能の測定は、keyword の順位付けだけ。** 実際の検索は、DB から全記録(embedding を含む)を読む時間を含む。全体の SLA で見ると、keyword の差より、読み込みが大きいかもしれない。測っていない
- **A の測定の日付が違う。** A は 2026-12-13、C と D は 2026-12-15。semantic の数字が 0.859 と 0.857 と、わずかに違う(provider の embedding が、呼ぶたびに違うため)。基準の幅(0.03)より、ずっと小さい
- **評価データは、私たちが書いたもの。** 実際のユーザーの記録とは、違いうる。77 問では、1 問の違いが、数字を 0.01 から 0.03 動かす

#### 測定で見つかった不具合

C を、実 provider の embedding と同じ run で測ったとき、DB への接続が止まった。原因は、`SdkEmbeddingClient` が、呼び出しのたびに作る `AsyncOpenAI` の client を、閉じていなかったこと。漏れた接続が、後から回収されるときに、同じ event loop の別の接続の登録を、外していた。本番の job でも、起こりうる。`async with` で閉じる形に直し、成功と失敗のどちらでも閉じることを、テストで確かめた(`7d6ab6f`)。

#### 未決の点(次の作業)

エンジンの方式は、次の確認の後に、別の作業として決める。

1. **SLA と規模の目標を決める。** 1 人あたりの記録の件数、検索全体の p95。基準 5 の 5,000 件と 20,000 件は、仮の数字
2. **長い文の評価データ(v4)を作る。** 60 から 300 文字の、数文の文書(タグ `long-text`)と質問。正解は、方式を見ずに、意味だけで決めて、測る前に commit する。可能なら、実際の記録(匿名化)の一部を使う
3. **候補を足す。**
   - C の `TokenMecab`: ローカルの pgroonga で、MeCab による語の分け方が使えることを確かめた(「牛乳を買う歯医者の予約した」が、語の単位に分かれる)。DB の中で、形態素解析ができる可能性があるが、測っていない。**本番の Supabase の pgroonga に、MeCab が入っているかは、未確認**
   - D2: 書き込み時に 1 回だけ解析して、語を保存し、検索では、保存した語で点を付ける。D の分け方の質を保ったまま、レスポンスの問題を避ける見込みがあるが、保存の形の設計が要る
4. 基準 36 に、v4 と新しい候補を、**測る前に**書き足す(古い版は残す)。性能は、長い文書でも測る
5. 本番の Supabase で、`pgroonga`(と MeCab)が使えるかを確認する

### 記録に使ったレポート

分類は 2026-11-30 と 2026-12-02 の 3 つ、検索は 2026-12-09 の 7 つ(tokenizer の改善の前後の 8 次元と 256 次元、改善後の 32、64、128 次元)。どれも、commit したコードで測り、`git_dirty` は false。

v2 の測定は、2026-12-12 の 12 のレポート(`docs/ai/reports/2026-12-12-search-v2-provider-256d*.{json,md}`。`k` と重みの 12 通りで、それまでの既定の `k=60`、重み 1.0 を含む。1 つのレポートが、keyword、semantic、hybrid の 3 つを測っている)。どれも、commit したコードで測り、`git_dirty` は false。

v3 の測定は、2026-12-13 の A(`2026-12-13-search-v3-a-baseline.{json,md}`)と、2026-12-15 の C(`2026-12-15-search-v3-c-pgroonga.{json,md}`)、D(`2026-12-15-search-v3-d-sudachi.{json,md}`)。keyword 検索の速さは `2026-12-15-keyword-latency.md`(`scripts/measure_keyword_latency.py` で測った)。どれも、commit したコードで測り、`git_dirty` は false。
