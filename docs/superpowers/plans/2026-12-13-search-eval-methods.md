# 評価の runner に、keyword の方式 C と D を足す Implementation Plan

**Goal:** 評価の runner(`python -m misura.evals search`)で、keyword の方式を `--keyword-method {tfidf,pgroonga,sudachi}` で選べるようにし、C(pgroonga)と D(形態素解析)を、基準の文書のとおりに測れるようにする。本番の検索の動きは、変えない。

**Spec:** [36-keyword-search-evaluation-criteria.md](../../architecture/36-keyword-search-evaluation-criteria.md)(候補の仕様、基準、手順)。背景は [35-library-audit.md](../../architecture/35-library-audit.md)。

**実装の分担:** RED のテストと、この計画は、Claude が書いた。`src/` と `pyproject.toml` は、ユーザーが書く。測定とレビューは、Claude。

## Global Constraints

- **本番の検索の動きは、変えない**: `rank_capture_by_keyword` の既定(今の分け方)と、`rank_captures_by_hybrid` の結果は、同じ。既存のテストが、そのまま通る
- 評価は、本番と同じ関数を呼ぶ方針(`misura.evals` の docstring)。hybrid の「合わせ方」(RRF)は、取り出した 1 つの関数(`fuse_rankings_by_rrf`)を、本番と評価で共有する
- **D の依存は、評価専用**: `pyproject.toml` の `[dependency-groups]` に、`eval` を足す。`sudachipy` と `sudachidict-core` は、`eval` だけに入れる。`project.dependencies` と `dev` に入れない(採用が決まるまで、本番のイメージを変えないため。`uv sync` の既定は、`dev` だけなので、CI でも入らない)。D のテストは、入っていなければ、飛ばす(`importorskip`)。評価の測定のときだけ、`uv sync --project apps/api --group eval` で入れる
- **C は、使い捨てのデータベース**: ローカルの Supabase の中に、`eval_pgroonga_<ランダム>` という名前のデータベースを作り、そこで `create extension pgroonga` と、表、索引を作る。**終わったら(エラーのときも)データベースごと削除する。** 理由: 拡張は、データベース単位で有効になるので、スキーマだけを作ると、開発用のデータベースに、拡張が残るため(計画の相談では「スキーマ」としていたが、この点で「データベース」に変えた)
- C の接続先は、`get_settings().database_url`(`MISURA_DATABASE_URL`)。空なら、CLI が、使い方のエラー(終了コード 2)で止める
- D の前処理: A と同じに、NFKC の正規化と `casefold` を、解析の**前**にかける(基準の文書の D の仕様に、明記がなかった点の補足。測定の前に、ここで決める)。解析のあと、語は `normalized_form` を `casefold` して使う(`Wi-Fi` は `wi-fi`)
- docstring は、日本語の Google style(CLAUDE.md)。全角括弧は使わない
- commit メッセージに `Co-Authored-By:` を付けない

## 確認済みの事実(実装の根拠。2026-12-13 に実機で確認)

- `sudachipy` 0.7.0(辞書 `sudachidict-core` 20261015)は、Python 3.14 で入って動く。`Dictionary().create()` は非推奨で、`Dictionary().tokenizer()` を使うよう、警告が出る
- D の分割(`SplitMode.A`): 「歯医者」は「歯」と「医者」、「東京都」は「東京」と「都」、「書いた」の語幹は、基本形 `書く`(`normalized_form`)、「振込み」は `振り込み`、「サーバ」は `サーバー`。品詞は `part_of_speech()[0]` で取る(`助詞`、`助動詞`、`空白`、`補助記号` を、除く)
- C(pgroonga 3.2.5)の検索: `body &@ '語'` は、**句として**探す(「歯医者の」は、「明日の10時に歯医者」に当たらない)。`body &@| array['語', ...]` は、配列の語のどれかを含む行を探す(OR)。`pgroonga_score(tableoid, ctid)` は、一致した語の数。同点は、`capture_id` の昇順

## Task 1: hybrid の合わせ方を取り出し、keyword の語の分け方を差し替えられるようにする

**Files:**

- Modify: `apps/api/src/misura/modules/captures/search.py`
- Test: `apps/api/tests/test_capture_search.py`(RED は、Claude が書いた)

**Interfaces:**

- Produces: `Tokenizer = Callable[[str], list[str]]`
- Produces: `rank_capture_by_keyword(documents, *, user_id, query, tokenize: Tokenizer = tokenize_text) -> list[UUID]`。`tokenize` は、本文と質問の**両方**に使う。既定は、今の `tokenize_text`
- Produces: `fuse_rankings_by_rrf(keyword: Sequence[UUID], semantic: Sequence[UUID], *, rrf_k: int = 60, keyword_weight: float = 1.0) -> list[UUID]`。今の `rank_captures_by_hybrid` の「点の足し方」の部分(`rrf_k` が 1 未満、`keyword_weight` が負なら `ValueError`。重み 0 は、keyword の分を足さない)を、そのまま取り出す。点が同じなら、`capture_id` の昇順
- `rank_captures_by_hybrid` は、`rank_capture_by_keyword`、`rank_captures_by_semantic`、`fuse_rankings_by_rrf` を、順に呼ぶ形にする(結果は、変わらない)。`rrf_k` と `keyword_weight` の検証(`ValueError`)は、これらを使う `fuse_rankings_by_rrf` の**中だけ**に置く。hybrid では、検証を重複させない。そのため、不正な値のとき、検索語の embedding を作ったあとに失敗する(本番では、値は定数で、評価の CLI は先に検証するので、実害は小さい)。hybrid の docstring の `Raises` から、「embedding を作る前に判定する」は、外す

**RED の確認:**

```bash
uv run --project apps/api pytest apps/api/tests/test_capture_search.py
```

(今は、`fuse_rankings_by_rrf` が無いので、import で失敗する)

## Task 2: D の依存と、語の分け方

**Files:**

- Modify: `apps/api/pyproject.toml`(`[dependency-groups]` に `eval` を足す)、`apps/api/uv.lock`(`uv lock --project apps/api`)
- Create: `apps/api/src/misura/evals/keyword_methods.py`
- Test: `apps/api/tests/test_eval_keyword_methods.py`

**Interfaces:**

- Produces: `KEYWORD_METHODS: tuple[str, ...] = ("tfidf", "pgroonga", "sudachi")`
- Produces: `class SudachiUnavailableError(RuntimeError)`。メッセージに、入れ方(`uv sync --project apps/api --group eval`)を含む
- Produces: `require_sudachi() -> None`。`sudachipy` が import できなければ、`SudachiUnavailableError`
- Produces: `tokenize_sudachi(text: str) -> list[str]`。仕様は、上の Global Constraints と、「確認済みの事実」。`sudachipy` は、**呼ばれたときに** import する(このモジュールを import しただけでは、入っていなくても、失敗しない)。解析器は、1 回だけ作って使い回す(辞書の読み込みが重いため)

**テストの注意:**

- `test_sudachi_is_an_evaluation_only_dependency` は、`eval` のグループが無いので、今、失敗する(`pyproject.toml` を直すと通る)
- 語の分け方のテストは、`uv sync --project apps/api --group eval` のあとで、実際に動く。入っていないと、飛ばされる(通ったと勘違いしないよう、実装のあとに、`-rs` で、飛ばされていないことを確かめる)

**検証:**

```bash
uv sync --project apps/api --group eval
uv run --project apps/api pytest apps/api/tests/test_eval_keyword_methods.py -rs
```

## Task 3: C の使い捨てデータベース

**Files:**

- Modify: `apps/api/src/misura/evals/keyword_methods.py`
- Test: `apps/api/tests/integration/test_pgroonga_keyword_index.py`(`integration` のマーカー。ローカルの Supabase が動いているときだけ動く)

**Interfaces:**

- Produces: `KeywordRanker = Callable[[str], Awaitable[list[UUID]]]`(質問から、`capture_id` を、順位の高い順に返す)
- Produces: `open_pgroonga_keyword_ranker(database_url: str, documents: Sequence[SearchDocument]) -> AsyncContextManager[KeywordRanker]`(`@asynccontextmanager`)

**仕様:**

1. `database_url`(`postgresql+asyncpg://...`)の接続先に、`eval_pgroonga_<ランダム>` のデータベースを作る(`create database` は、トランザクションの外で実行する。`AUTOCOMMIT`)
2. そのデータベースに接続し、`create extension pgroonga`、表(`capture_id uuid primary key, body text`)、文書の挿入、`create index ... using pgroonga (body)` を行う
3. `rank(query)`: 質問を**空白で区切った語**にする(空白だけ、空なら `[]`)。語の数に関係なく、`body &@| cast(:terms as text[])`(配列。1 つの語も配列にする。実機で、語が 1 つのとき、`&@ '語'` と、当たる行が同じことを確認した。点は、1 つの語のときだけ倍になるが、同じ質問の中の比較なので、並びは変わらない)。**値は、すべてバインド変数で渡す**(引用符や括弧で、SQL や検索の構文を壊さない)。並びは、`pgroonga_score(tableoid, ctid)` の降順、同点は `capture_id` の昇順
4. 抜けるとき(正常でも、例外でも)、接続を閉じ、`drop database ... with (force)` で、データベースを削除する
5. 2 つを同時に開いても、別のデータベースになる(名前にランダムを含める)

**検証:**

```bash
uv run --project apps/api pytest apps/api/tests/integration/test_pgroonga_keyword_index.py -m integration -rs
```

(`addopts` の `-m 'not integration'` を、上書きするため、`-m integration` を付ける。飛ばされた(`s`)ときは、理由を見て、直す)

## Task 4: runner と CLI

**Files:**

- Modify: `apps/api/src/misura/evals/search.py`、`apps/api/src/misura/evals/__main__.py`、`apps/api/src/misura/evals/report.py`
- Modify: `apps/api/src/misura/evals/keyword_methods.py`(工場の関数)
- Test: `apps/api/tests/test_eval_search.py`

**Interfaces:**

- Produces: `KeywordRankerFactory = Callable[[Sequence[SearchDocument]], AbstractAsyncContextManager[KeywordRanker]]`
- Produces: `sudachi_ranker_factory() -> KeywordRankerFactory`(`rank_capture_by_keyword(documents, user_id=EVAL_USER_ID, query=..., tokenize=tokenize_sudachi)` を包む)、`pgroonga_ranker_factory(database_url: str) -> KeywordRankerFactory`(Task 3 を包む)
- Modify: `run_search(..., keyword_ranker_factory: KeywordRankerFactory | None = None)`。`None` なら、今のとおり(本番の関数)。渡されたら、文書を embedding にしたあとに、**1 回だけ**呼び、`async with` の中で全質問を測る(エラーでも閉じる)。keyword は、ranker の結果。hybrid は、ranker の結果と、本番の `rank_captures_by_semantic` の結果を、`fuse_rankings_by_rrf` でまとめる。keyword の latency は、ranker の呼び出しを測る(C は DB の往復を含む)
- Modify: CLI に `--keyword-method`(`choices=KEYWORD_METHODS`、既定 `tfidf`)。`sudachi` なら、**何かを読む前に** `require_sudachi()`(失敗なら、終了コード 2、`--group eval` を含む案内)。`pgroonga` なら、`get_settings().database_url` が空のとき、終了コード 2(`MISURA_DATABASE_URL` を含む案内)
- Modify: `_search_label`: `tfidf` 以外のとき、末尾に `-<method>`(例 `fake-256d-sudachi`)。既定のときは、今と同じ
- Modify: `RunMetadata` に `keyword_method: str | None = None`。search は、常に入れる(`tfidf` を含む)。Markdown に、`Keyword method` の行

**注意:**

- `tfidf` のとき、今の経路(本番の関数)を通すこと。評価の数字が、これまでのレポートと、変わらない(`v2-a-recheck` と一致する)ことを、実装のあとに確かめる

**検証:**

```bash
uv run --project apps/api pytest apps/api/tests
uv run --project apps/api ruff check --no-cache apps/api/src apps/api/tests scripts
uv run --project apps/api ruff format --check --no-cache apps/api/src apps/api/tests scripts
uv run --project apps/api ty check apps/api/src
```

## 実装のあとの流れ(Claude)

1. レビューと、既存の数字が変わらないことの確認(`tfidf` が、`v2-a-recheck` と一致)
2. 基準の文書の段階 1: C と D を、v3 で測る(実 provider、256 次元、`k=10`、重み 0.25)。ラベルは `v3-c-pgroonga`、`v3-d-sudachi`。レポートを commit
3. 性能の測定(疑似データの 5,000 件と 20,000 件。p50 と p95)と、D の Docker イメージの増分と、起動の時間
4. 基準に照らして判定し、[30](../../architecture/30-week10-5-evaluation-and-hybrid-search.md)に記録

## Review Focus

1. `tfidf` の結果が、これまでと同じ(本番の検索の動きが、変わっていない)
2. C: 開発用のデータベースに、`pgroonga` の拡張と、`eval_pgroonga_*` が、残らない(エラーのときも)
3. C: 質問の文字(引用符、括弧、バックスラッシュ、`OR`)で、検索の構文が崩れない
4. D: 入っていないときに、他のテストと CLI が、壊れず、案内を出す
5. 評価専用の依存が、本番のイメージ(`apps/api/Dockerfile` の依存の入れ方)に入らない
