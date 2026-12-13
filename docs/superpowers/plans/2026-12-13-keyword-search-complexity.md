# keyword 検索の、件数の 2 乗の不具合を直す Implementation Plan

**Goal:** `rank_capture_by_keyword` が、記録の件数の 2 乗に比例して遅くなる不具合を直す。順位の決め方は、変えない。

**Spec:** [35-library-audit.md](../../architecture/35-library-audit.md) の「確認した結果」の 1(測定の結果と、原因)

**実装の分担:** RED のテストは、Claude が書いた。`src/` は、ユーザーが書く。Claude は、レビューと、測定を行う。

## 何が問題か

1,000 件で 255 ms、5,000 件で 6.5 秒、20,000 件で 106 秒(疑似データでの測定)。原因は、`_tf_idf_score` が、**本文ごとに**、`_document_frequency` で、全記録を走査して「その語を含む本文の数」を数え直していること(本文 N 件 x 全記録 N 件 x 質問の語の数)。この数は、質問の語ごとに、**1 回**数えれば足りる。

## Global Constraints

- 順位の決め方は、変えない(点の式、同点は `capture_id` の昇順、点が 0 の行は返さない、他人の行と完了していない行を除く)
- 同じ語を 2 回書いた質問(`牛乳 牛乳`)は、その語の点が、2 回足される。今の挙動を保つ(手本のテストが、確かめる)
- `rank_capture_by_keyword` の引数と戻り値は、変えない。`_tf_idf_score` などの内部の関数は、変えてよい
- docstring は、日本語の Google style(CLAUDE.md)。全角括弧は使わない
- commit メッセージに `Co-Authored-By:` を付けない

## Task 1: 語ごとの文書数を、1 回だけ数える

**Files:**

- Modify: `apps/api/src/misura/modules/captures/search.py`
- Test: `apps/api/tests/test_capture_search_scaling.py`(RED を、Claude が書いた)、既存の `test_capture_search.py`(そのまま通る)

**RED の確認(済み):**

```bash
uv run --project apps/api pytest apps/api/tests/test_capture_search_scaling.py
```

- `test_keyword_search_stays_fast_for_thousands_of_captures`: 5,000 件で、4.96 秒かかり、失敗する(上限 1.5 秒)
- `test_the_ranking_matches_the_plain_reference_on_random_corpora`: 今は通る。**速くしたあとも、通り続けること**が、条件(順位が変わっていない証拠)

**実装の方針(ヒント。決めるのは、あなた):**

1. 質問の語(重複を除く)ごとの「その語を含む本文の数」を、本文を回す**前に**、1 回の走査で数える(`dict[str, int]`)
2. 本文ごとの点の計算には、その数を渡す。`_document_frequency` を、本文ごとに呼ばない
3. 本文を語に分ける処理(`tokenize_text`)は、1 回だけ(今も、1 回)
4. さらに速くしたいときは、本文の語を `set` や `Counter` にして、`in` と `count` を、定数時間にする(必要なら。まず、1 だけで、測る)
5. 後に、検索を DB(pgroonga)に移す計画がある。ここは、**小さく直すだけ**にして、作りを大きく変えない

**検証:**

```bash
uv run --project apps/api pytest apps/api/tests
uv run --project apps/api ruff check --no-cache apps/api/src apps/api/tests scripts
uv run --project apps/api ruff format --check --no-cache apps/api/src apps/api/tests scripts
uv run --project apps/api ty check apps/api/src
```

期待する結果: すべて通る。5,000 件の測定は、数十 ms になる見込み(上限 1.5 秒に、大きな余裕がある)。

**Commit:**

```bash
git add apps/api
git commit -m "fix(search): count the documents holding each query term once per search"
```

## Review Focus(レビューで確かめること)

1. 重複した質問の語(`牛乳 牛乳`)で、点が 2 回足される(手本のテストが確かめる)
2. 他人の行と、完了していない行が、idf の数え方(対象の数、語を含む本文の数)に、入らない
3. 本文が空の行は、点が 0 で、返らない
4. 評価の runner(`evals`)の結果が、変わらない。`uv run --project apps/api python -m misura.evals search --embedder fake ...` の keyword の指標が、前後で同じ
