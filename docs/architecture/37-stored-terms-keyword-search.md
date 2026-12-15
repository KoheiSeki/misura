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

### 既存データの作り直し(backfill)

migration では、sudachi を呼べない。別の job として、作り直す。

- `python -m misura.jobs.backfill_capture_terms`: 完了した Capture のうち、`capture_term_sets` が無い行、`tokenizer_version` が今と違う行を、一定の件数ずつ処理する。途中で止まっても、再実行で続きから進む(冪等)
- 版が上がったときも、同じ job で作り直す

### 切り替え(安全のための段階)

検索の実装を、設定で選べるようにする: `MISURA_KEYWORD_SEARCH_BACKEND` = `scan`(今の `rank_capture_by_keyword`、既定)または `stored_terms`。

1. 書き込みを入れて、deploy する(検索は `scan` のまま)
2. backfill を流す。**準備ができたことの判定**: 完了した Capture のうち、語の表が最新でない行が 0 件
3. 準備ができたら、`stored_terms` に切り替える。語の表が最新でない行が残っている間は、`stored_terms` で検索すると、結果が欠けるので、起動時に判定して、`scan` に戻す(警告を出す)
4. 安定したら、`scan` と設定を外す(別の変更)

## 変更の単位(PR の分け方)

| PR | 内容 | 挙動の変化 |
| --- | --- | --- |
| 1 | `tokenize_sudachi` を `misura.ai.tokens` に移す。依存を本番に移す。`search_terms.py`(`count_terms`、`rank_by_stored_terms`)。`TOKENIZER_VERSION` | なし |
| 2 | migration、ORM モデル、repository(語の書き込み、転置索引の読み出し、N の取得、語の表が最新でない行の数) | なし(使われない) |
| 3 | `complete_capture_classification` と service に、語の書き込みを入れる | 書き込みが増える |
| 4 | backfill job、準備ができたかの判定 | なし |
| 5 | 検索の切り替え(設定、`stored_terms`)、重み 0.75。DB を含めた測定(`scripts/measure_keyword_latency.py` を、DB の行で測れるようにする) | 設定で切り替え |
| 6 | 測定が通ったら、既定を `stored_terms` にする。採用の決定を 30 に追記 | 検索が変わる |

PR 1 の RED テストは、このブランチに用意した(`tests/test_capture_search_terms.py`)。PR 2 以降の RED テストは、そのときの作りに合わせて、PR の前に作る(先に書くと、まだ決まっていない形を、固定してしまうため)。

## 受け入れの基準(PR 5 の測定)

36 の基準 5 を、**実際の DB で**測り直す。

- 5,000 件と 20,000 件の疑似文書(v4 の長い文書から作ったもの)を、実際に `capture_terms` に入れる。keyword 検索の p95 が、100 ms 以下と 500 ms 以下(DB への往復を含む)
- `stored_terms` の順位が、`scan`(今の `rank_capture_by_keyword`)に D の分け方を渡した順位と、同じであること(質問 10 本以上で比べる)
- 測定には、keyword だけでなく、hybrid 全体(semantic の読み込みと cosine を含む)の p95 も、参考に記録する(semantic を fake の embedder にして、keyword の分を切り分ける)
- 上限の数字は、仮のまま(SLA は未決)。決まったら、36 に書き足す

## リスクと未決

- **semantic 側の遅さ。** 今の検索は、完了した全行の本文と embedding(256 次元)を読み、全件を Python で cosine にかける。件数が増えると、keyword を速くしても、全体は遅いまま。20,000 件では、読み込みだけで、数百 ms から秒になりうる。測って、必要なら、pgvector の索引と DB 側の近傍検索を、別の変更にする
- **メモリと起動時間。** sudachi の辞書は、プロセスごとに読む(API と worker の両方)。デプロイ先(Render)のメモリと、起動時間に収まるか、PR 1 の後に実測する。image は、約 204 MB 増える
- **backfill の時間。** 1 件あたりの解析時間を測り、件数ごとの見積りを、PR 4 に書く
- **語の表の大きさ。** 1 件あたりの語数と、索引を含めた大きさを、PR 2 の後に、疑似データで測る(件数が 20,000 件のとき)
- **辞書の更新。** `sudachidict-core` を上げると、分け方が変わりうる。版を上げて、backfill を流す手順を、README か運用の文書に書く
- v4 の正解(q-078 から q-118)の本人確認と、本番の Supabase の MeCab の確認は、この実装とは独立に、未了のまま
