# keyword 検索の実装設計: 語を書き込み時に求めて保存する(D2)

2026-12-15。[36](./36-keyword-search-evaluation-criteria.md)と[30](./30-week10-5-evaluation-and-hybrid-search.md)の決定(v4、v5)を、本番の実装にするための設計。

## 決まっていること(実装の前提)

- 語の分け方は D(sudachipy、`SplitMode.A`、基本形、助詞・助動詞・記号・空白を除く)。点の付け方は今と同じ TF-IDF(`tf x idf`、idf は `log((1 + N) / (1 + df)) + 1`)
- **語は、書き込み時に 1 回だけ求めて保存する。** 検索のたびに全文書を解析しない(D の今の作りは、20,000 件で p95 2.8 秒)
- hybrid は、`k=10`、keyword の重み **0.75**(今は 0.25)
- 採用の確定は、**DB から語を読む時間を含めて、基準 5 を測り直して通ってから**。この設計は、その測定に至るまでの作り方を決める

## 設計

### 表(新しい migration)

既存の `capture_embeddings` と同じ作法(外部キーの `on delete cascade`、`misura_runtime` にだけ権限)にする。

```sql
-- 1 件の Capture につき 1 行。語の表が最新かどうかの判定と、idf の分母 N の数え上げに使う
create table app.capture_term_sets (
    capture_id uuid primary key references app.captures (id) on delete cascade,
    user_id uuid not null references app.profiles (user_id) on delete cascade,
    content_hash text not null,            -- 本文の sha256。embedding と同じ求め方
    tokenizer_version text not null,       -- 語の分け方の版(辞書の版を含む)
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create index ix_capture_term_sets__user_id on app.capture_term_sets (user_id);

-- 語ごとの出現回数。転置索引になる
create table app.capture_terms (
    capture_id uuid not null references app.capture_term_sets (capture_id) on delete cascade,
    user_id uuid not null,
    term text not null,
    term_count integer not null check (term_count >= 1),
    primary key (capture_id, term)
);
create index ix_capture_terms__user_id_term
    on app.capture_terms (user_id, term) include (capture_id, term_count);
```

- **語が 1 つも無い記録(記号だけ)も、`capture_term_sets` に行を作る。** idf の分母 N は、今の検索と同じく「完了した行の数」で、語が無い行も数えるため(テストで固定した)
- `user_id` を `capture_terms` にも持つ。検索を `(user_id, term)` の索引だけで引き(index-only scan)、他人の行を混ぜないため
- RLS は、既存の表と同じく使わない(API が `misura_runtime` で、`user_id` を条件に入れる)

### 書き込み(完了の transaction の中)

`complete_capture_classification` が embedding を書くのと同じ transaction で、語も書く。

- 呼び出し側(`service`)が語を求める。`count_terms(raw_text, tokenize_sudachi)` で、語から出現回数への辞書を作り、repository に渡す
- repository は、`capture_term_sets` の行が、**同じ `content_hash` と同じ `tokenizer_version`** ならそのまま残し、違えば、語を消して入れ直す(embedding の `content_hash` の扱いと同じ)
- **embedding の成否と無関係に書く。** embedding は provider に依存して失敗しうるが、語は手元で求まる。embedding が作れず、job が失敗して再試行するときも、語の書き込みが、二重にならないこと(冪等)
- 本文を編集できるのは、`pending` と `failed` の行だけ(`update_capture`)。完了した行の本文は変わらないので、語が古くなる経路は、今は無い。**編集の仕様を変えるときは、語の更新を同時に考える**(不変条件として、テストに書く)

### 検索(keyword、hybrid の keyword 側)

1. 質問を `tokenize_sudachi` で語に分ける。無ければ空を返す
2. N: `capture_term_sets` の、その利用者の行数
3. 質問の語の転置索引: `select capture_id, term, term_count from capture_terms where user_id = :u and term = any(:terms)`
4. **点の計算は Python で行う**(`rank_by_stored_terms`)。SQL で計算すると、浮動小数点の丸めの違いで、同点に近い行の順が、今の検索と入れ替わりうる。DB は、語の引き当てと、数え上げだけにする。df は、語ごとの行数から求める。質問に同じ語が複数あるときは、今と同じく、重ねて数える
5. 点が高い順、同点は `capture_id` の昇順

hybrid の semantic 側は、今のまま(`list_search_documents` で全 embedding を読み、Python で cosine)。**これは別の遅さの原因で、keyword を速くしても残る**(下の「リスク」)。

### 語の分け方(sudachi を本番に移す)

- `tokenize_sudachi` を、`misura.evals.keyword_methods` から `misura.ai.tokens` に移す(評価の道具は、そこから import する)。辞書は、プロセスで 1 回だけ読む(`functools.cache`)
- `sudachipy` と `sudachidict-core` を、`eval` グループから本番の依存に移す。バージョンは固定(`sudachidict-core==20261015`)。`allowed-unresolved-imports` と `SudachiUnavailableError`(評価用の案内)は、不要になるので外す
- API と worker の起動時に、辞書を先に読む(最初の検索が遅くならないように)
- **`TOKENIZER_VERSION`**(例: `sudachi-a-20261015`)を定数にし、書き込みと検索の整合の判定に使う。辞書や分け方を変えたら、版を上げて、作り直す

### 既存データの作り直し(定期バッチ)

migration では、sudachi を呼べない。語の表が最新でない記録は、別の job(Python)で作り直す。

**語の表が最新でない記録が生じる場面。**

1. 辞書を上げて、`CAPTURE_TERMS_TOKENIZER_VERSION` を上げたとき(**これから確実に来る**)
2. 語を書き込む前に完了した記録(PR 3 より前のデータ。deploy の切り替え中に、古いコードの worker が完了した記録)
3. SQL で直接入れた記録(fixture、手作業の補正)

通常の経路(`process_capture`)では生じない。`status` を completed にするのは `complete_capture_classification` だけで、語の保存は、同じ transaction に続く(PR 3 のテストで固定した)。

**今は、作り直す job を作らない(決定、2026-12-19)。** 本番に deploy しておらず、ローカルのデータは `supabase db reset` で作り直せるため、場面 2 と 3 は、今は無い。場面 1 が来るとき(最初に辞書を上げるとき)に、実際の件数を見て作る。仕様を、今、想像で決めない。

**作るときの方針(決定済み)。**

- 方式は **定期バッチ**(arq の cron。`recover_stalled_work` と同じ作り: `unique=True`、`max_tries=1`、失敗しても次の実行が同じ行を拾い直す)。手作業が要らず、場面 1 から 3 を、まとめて自動で直せる。必要なら、同じ関数を CLI からも呼べるようにする
- **一覧の問い合わせが、更新の有無の判定を兼ねる。** 完了した `captures` を `capture_term_sets` に左結合し、行が無い、または `tokenizer_version` が今と違う行を、`capture_id` の昇順に `limit` 件取る。0 件なら、何もせず終わる(ログも出さない)。1 件以上なら、その行だけを tokenize して、`save_capture_terms` で書く。書けば最新になり、次の一覧から消えるので、カーソルは要らない
- 行が無い記録も拾うため、`capture_term_sets` だけでなく、`captures` から左結合する。費用は件数に比例する。5,000 件から 20,000 件では数 ms の見込みだが、作るときに測る。問題なら索引で絞る
- **1 件ずつ失敗を捕まえて、ログに出し、残りを続ける。** いつも失敗する行が先頭に残り、ほかの行が進まなくなるのを避けるため。1 回の実行の中では、`after`(`capture_id` の下限)で続きから取る
- 1 回の件数(約 50 件)と間隔は、作るときに、1 件あたりの時間(tokenize と書き込み)を測って決める
- **作り直しの間、検索が一部だけ新しい版になる。** 新しい分け方で質問を分けて、古い版の記録を引くと、一致しない語が出て、結果が静かに悪くなる。そのため、準備の判定が通らない間は `scan` を使う(次の「切り替え」)

PR 4 では、**準備の判定に使う件数**だけを作る(`CaptureRepository.count_captures_without_current_terms(*, tokenizer_version)`。全利用者の、完了した記録のうち、語の表が無い、または版が違う行の数)。`has_current_capture_terms` は、使い道が無いので削除する。

### 切り替え(安全のための段階)

検索の実装を、設定で選べるようにする: `MISURA_KEYWORD_SEARCH_BACKEND` = `scan`(今の `rank_capture_by_keyword`)または `stored_terms`(**既定。PR 6 で `scan` から変えた**)。不正な値は、起動時に失敗する。

1. 書き込みを入れて、deploy する(検索は `scan` のまま)
2. 語の表を最新にする(PR 3 の deploy 後に完了した記録は、すでに最新。それ以前の記録がある環境では、作り直す)。**準備ができたことの判定**: 完了した Capture のうち、語の表が最新でない行が 0 件(`count_captures_without_current_terms`)
3. 準備ができたら、`stored_terms` に切り替える。語の表が最新でない行が残っている間は、`stored_terms` で検索すると、結果が欠けるので、`scan` に戻す(警告を出す)
4. 安定したら、`scan` と設定を外す(別の変更)

**PR 6 で、既定を `stored_terms` にした(2026-12-20)。** 既存の記録の語を作り直す手段は、**作らない**(本人の判断): ローカルは DB をリセットすればよく、本番はまだデプロイしていない。語の表が最新でない記録がある環境では、準備の判定が通らず、`scan` で動く(警告のログが出る)。**本番へ出す前に、作り直しの手段を決める**(上の「既存データの作り直し」)。起動のたびに sudachi の辞書を読むので、Render のメモリ(約 74 MB 増)と起動時間は、デプロイのときに確かめる。

**準備の判定(決定、2026-12-19)。** 判定の結果は、**プロセスで、60 秒キャッシュする**(`StoredTermsReadiness`)。起動時に 1 回だけ判定すると、あとで欠けた行が生じても気づけず、起動し直さないと戻れない。検索のたびに判定すると、完了した行の件数に比例する費用が、毎回かかる。60 秒なら、費用はほぼ無く、起動し直さずに切り替わる(最大 60 秒、古い判定を使う)。数えるのに失敗した結果は、キャッシュしない。判定が変わったときだけ、警告のログを出す。

**重みは方式ごとに持つ(決定)。** `stored_terms` は 0.75、`scan` は 0.25 のまま。0.75 の効果は、sudachi 固有ではない(A も、v4 と v5 で 0.75 のほうが高かった)。分けるのは、評価の不足ではなく、次の 2 つの理由による。(1) A の重みは、事前登録の規則の結果が「現行のまま」で、0.75 は、結果を見た後の改訂 4 で、D2 を採用する決定の一部として選んだ。(2) `scan` は、5a で挙動を変えない。5b の測定が通らず、`stored_terms` の採用を取りやめても、`scan` と 0.25 を、そのまま戻せる。`scan` を外すときに、0.75 だけが残る。

**keyword の順位を、サービスで求める。** `stored_terms` で準備ができているときは、`search_captures` が、質問を `tokenize_sudachi` で分け、`find_term_postings`、`count_term_documents`、`rank_by_stored_terms` で、keyword の順位を求める。keyword だけの検索は、本文と embedding の全件の読み込み(`list_search_documents`)を省く。hybrid は、semantic に全件が要るので読むが、keyword の順位は渡す(`rank_captures_by_hybrid` の `keyword_ranking`)。`scan` のときは、これまでどおり、hybrid の中で求める。`rank_captures_by_hybrid` を使う評価の道具は、変えない。

## 変更の単位(PR の分け方)

| PR | 内容 | 挙動の変化 |
| --- | --- | --- |
| 1 | `tokenize_sudachi` を `misura.ai.tokens` に移す。依存を本番に移す。`search_terms.py`(`count_terms`、`rank_by_stored_terms`)。`TOKENIZER_VERSION` | なし |
| 2 | migration、ORM モデル、repository(語の書き込み、転置索引の読み出し、N の取得、語の表が最新でない行の数) | なし(使われない) |
| 3 | `complete_capture_classification` と service に、語の書き込みを入れる | 書き込みが増える |
| 4 | 準備ができたかの判定に使う件数(`count_captures_without_current_terms`)。`has_current_capture_terms` の削除。作り直しの job は、辞書を上げるときに作る(上の方針) | なし |
| 5a | 検索の切り替え(設定 `MISURA_KEYWORD_SEARCH_BACKEND`、`stored_terms`、準備の判定、方式ごとの重み、辞書の先読み)。既定は `scan` のまま | 設定で切り替え |
| 5b | DB を含めた測定(`scripts/measure_keyword_latency.py` を、DB の行で測れるようにする)。**完了(#21)。基準 5 を満たした** | なし |
| 6 | 既定を `stored_terms` にする。採用の決定を 30 に追記。5b の結果を、この文書に書く(下) | 検索が変わる |

PR 1 の RED テストは、このブランチに用意した(`tests/test_capture_search_terms.py`)。PR 2 以降の RED テストは、そのときの作りに合わせて、PR の前に作る(先に書くと、まだ決まっていない形を、固定してしまうため)。

## 受け入れの基準(PR 5 の測定)

36 の基準 5 を、**実際の DB で**測り直す。

- 5,000 件と 20,000 件の疑似文書(v4 の長い文書から作ったもの)を、実際に `capture_terms` に入れる。keyword 検索の p95 が、100 ms 以下と 500 ms 以下(DB への往復を含む)
- `stored_terms` の順位が、`scan`(今の `rank_capture_by_keyword`)に D の分け方を渡した順位と、同じであること(質問 10 本以上で比べる)
- 測定には、keyword だけでなく、hybrid 全体(semantic の読み込みと cosine を含む)の p95 も、参考に記録する(semantic を fake の embedder にして、keyword の分を切り分ける)
- 上限の数字は、仮のまま(SLA は未決)。決まったら、36 に書き足す

### 結果(PR 5b、2026-12-20)

`docs/ai/reports/2026-12-20-keyword-latency-db.md`。v4 の長い文書(60 字以上)から作った疑似文書を、実際の `captures`、`capture_term_sets`、`capture_terms` に入れ、`ANALYZE` のあとで測った(質問 10 本、1 本ずつ 5 回)。

| 方式 | 件数 | p50 (ms) | p95 (ms) | 上限 p95 (ms) | 判定 |
| --- | --- | --- | --- | --- | --- |
| `stored_terms`(DB) | 5,000 | 1.8 | 7.1 | 100 | 満たす |
| `stored_terms`(DB) | 20,000 | 3.6 | 62.1 | 500 | 満たす |
| `scan`(DB、今の本番) | 5,000 | 150.9 | 218.3 | 100 | 満たさない |
| `scan`(DB、今の本番) | 20,000 | 708.3 | 902.4 | 500 | 満たさない |

- **keyword の基準 5 は、満たした。** 20,000 件の語は 880,087 行(1 件あたり約 44 語)
- **順位は一致した。** 質問 10 本すべてで、`stored_terms` の順位が、D の分け方を渡した `rank_capture_by_keyword` と同じ(測る前に確かめる。食い違えば測らずに止まる)
- **今の `scan` は、DB から本文を読む分を含めると、5,000 件でも基準に届かない**(以前のメモリ上の見積りは、p95 127 ms)
- **`stored_terms` の 20,000 件の p95(62 ms)は、p50(3.6 ms)より大きい。** 一部の質問が遅い。原因は調べていない(出現回数の多い語を含む質問、と推測)。基準には余裕がある
- **測っていないこと:** hybrid 全体(semantic の全件の読み込みと cosine を含む)の p95。下のリスクのとおり、keyword を速くしても、全体は遅いままでありうる。別に測る

## リスクと未決

- **semantic 側の遅さ。** 今の検索は、完了した全行の本文と embedding(256 次元)を読み、全件を Python で cosine にかける。件数が増えると、keyword を速くしても、全体は遅いまま。20,000 件では、読み込みだけで、数百 ms から秒になりうる。測って、必要なら、pgvector の索引と DB 側の近傍検索を、別の変更にする
- **メモリと起動時間。** sudachi の辞書は、プロセスごとに読む(API と worker の両方)。デプロイ先(Render)のメモリと、起動時間に収まるか、PR 1 の後に実測する。image は、約 204 MB 増える
- **作り直しの時間。** 辞書を上げるときに、1 件あたりの解析時間を測り、件数ごとの見積りを書く
- **語の表の大きさ。** 1 件あたりの語数と、索引を含めた大きさを、PR 2 の後に、疑似データで測る(件数が 20,000 件のとき)
- **辞書の更新。** `sudachidict-core` を上げると、分け方が変わりうる。版を上げると、語の表が最新でなくなる。作り直す job(定期バッチ。上の「既存データの作り直し」)を、そのときに作り、手順を README か運用の文書に書く
- v4 の正解(q-078 から q-118)の本人確認と、本番の Supabase の MeCab の確認は、この実装とは独立に、未了のまま
