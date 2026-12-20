# keyword 検索(stored_terms)の運用

2026-12-20。設計は [37](../architecture/37-stored-terms-keyword-search.md)、採用の決定は [30](../architecture/30-week10-5-evaluation-and-hybrid-search.md)。この文書は、**作ったものの記録と、運用の手順**。

## 状態

keyword 検索と hybrid の keyword の順位は、既定で、書き込み時に保存した sudachi の語を引いて求める(`stored_terms`)。これまでの方式(`scan`)は、設定で戻せるよう残してある。

| PR | 内容 |
| --- | --- |
| #17 | 語の表(`capture_term_sets`、`capture_terms`)、repository、sudachi を本番の依存に移す、`search_terms.py`(`count_terms`、`rank_by_stored_terms`) |
| #18 | Capture が完了したとき、語を保存する |
| #19 | 語の表が最新でない完了済みの記録の数を数える(`count_captures_without_current_terms`) |
| #20 | 検索の実装を選べるようにする(`MISURA_KEYWORD_SEARCH_BACKEND`)、準備の判定(`StoredTermsReadiness`)、方式ごとの重み、起動時の辞書の先読み |
| #21 | DB を含む遅延の測定(`scripts/measure_keyword_latency.py`) |
| #22 | 既定を `stored_terms` にする |

## 動き

**書き込み(worker)。** `process_capture` が Capture を `completed` にしたあと、本文を `tokenize_sudachi` で語に分け、`capture_term_sets`(本文の hash と、語の分け方の版)と `capture_terms`(語と出現回数)に保存する。同じ本文と版なら、作り直さない(job の再試行で二重にならない)。

**検索(API)。**

1. `StoredTermsReadiness` が、「完了した Capture のうち、語の表が最新でない行が 0 件」かを判定する。結果は、プロセスで 60 秒使い回す
2. 0 件なら、質問を sudachi で語に分け、`find_term_postings` と `count_term_documents` で DB から引き、`rank_by_stored_terms` で TF-IDF の点を付ける。**本文は読まない**
3. 1 件でも残っていれば、`scan`(全件の本文を読み、`tokenize_text` で分ける)で検索する。語が欠けた記録が、検索で見つからなくなるのを避けるため
4. hybrid は、keyword の順位を渡して RRF でまとめる。keyword の重みは、`stored_terms` で 0.75、`scan` で 0.25

semantic 検索は、保存した語も判定も使わない。

## 設定

| 環境変数 | 値 | 既定 |
| --- | --- | --- |
| `MISURA_KEYWORD_SEARCH_BACKEND` | `stored_terms` または `scan`。ほかの値は、起動時に失敗する | `stored_terms` |

`stored_terms` のときは、起動時に sudachi の辞書を読む(約 0.2 秒、メモリは約 74 MB 増。macOS での実測)。API と worker が、それぞれ読む。

## ログ

| event | レベル | 意味 |
| --- | --- | --- |
| `stored_terms_not_ready` | warning | 語の表が最新でない記録が残っている。`stale_capture_count` に件数。検索は `scan` で動いている。判定が変わったときと、最初の判定のときだけ出る |
| `stored_terms_ready` | info | 準備ができた(警告のあとの回復のときだけ出る) |

警告が出続けるときは、語の表が作られていない記録がある。下の「語の表の状態を調べる」で、件数と原因を確かめる。

## 手順

### 戻す(`scan` にする)

`stored_terms` で問題が出たときは、環境変数を `scan` にして、API を再起動する。語の表と書き込みは、そのまま残る(書き込みは、設定に関係なく続く)。重みは、自動で 0.25 に戻る。

### 語の表の状態を調べる

最新でない完了済みの記録の数(アプリの判定と同じ条件)。`<版>` は、`CAPTURE_TERMS_TOKENIZER_VERSION`(`modules/captures/constants.py`)の値。

```sql
select count(*)
from app.captures c
left join app.capture_term_sets t
  on t.capture_id = c.id and t.tokenizer_version = '<版>'
where c.status = 'completed' and t.capture_id is null;
```

0 以外のとき、原因は次のいずれか。

- 語を保存する前に完了した記録(この機能の前の記録)
- 語の分け方か辞書の版を上げた(`CAPTURE_TERMS_TOKENIZER_VERSION` を変えた)
- 語の保存に失敗した(worker のログを確認する)

### ローカルの DB を作り直す

既存の記録の語を作り直す手段は、**作っていない**(2026-12-20 の判断)。ローカルは、`supabase db reset` で作り直す。本番へ出す前に、作り直しの手段を決める。

### 辞書や分け方を変える

`sudachidict-core` を上げると、分け方が変わりうる。次の順で行う。

1. `CAPTURE_TERMS_TOKENIZER_VERSION` を上げる(辞書の版を含めてあるので、辞書だけ上げて版を直し忘れると、テストが落ちる)
2. 語の表を作り直す job を作る(まだ無い。設計は、37 の「既存データの作り直し(定期バッチ)」)
3. 作り直しの間は、判定が通らず、検索は `scan` で動く

### 遅延を測り直す

```
cd apps/api
uv run python ../../scripts/measure_keyword_latency.py \
  --corpus ../../docs/ai/evals/capture-search-corpus-v4.jsonl \
  --queries ../../docs/ai/evals/capture-search-queries-v4.jsonl \
  --min-length 60 \
  --output ../../docs/ai/reports/<日付>-keyword-latency-db.md
```

**ローカルの開発用 DB でだけ実行する。** 評価用の利用者(`EVAL_USER_ID`)の行を、測る前後に消す。`MISURA_DATABASE_URL` を本番に向けない。

## 測った結果(2026-12-20)

`docs/ai/reports/2026-12-20-keyword-latency-db.md`。ローカルの DB(往復の遅れがほぼ無い)での値。

| 方式 | 件数 | p95 (ms) | 上限 p95 (ms) |
| --- | --- | --- | --- |
| `stored_terms` | 5,000 | 7.1 | 100 |
| `stored_terms` | 20,000 | 62.1 | 500 |
| `scan` | 5,000 | 218.3 | 100(満たさない) |
| `scan` | 20,000 | 902.4 | 500(満たさない) |

デプロイ先では、アプリと DB の間の往復の遅れが、この値に足される。`stored_terms` は、検索 1 回で DB を数回引く(下の「本番のインフラの検討」)。

## 未決(本番に出すまでに要る)

- 既存の記録の語を作り直す手段(作らないと決めた。本番へ出す前に決める)
- Render でのメモリと起動時間の確認
- hybrid 全体(semantic の全件の読み込みを含む)の p95。keyword だけの測定は済んでいる
- `stored_terms` の 20,000 件の p95(62 ms)が、p50(3.6 ms)より大きい原因(出現回数の多い語を含む質問、と推測。調べていない)
- 本番の Supabase で、pgroonga と MeCab が使えるかの確認(C2 の保留の条件)
