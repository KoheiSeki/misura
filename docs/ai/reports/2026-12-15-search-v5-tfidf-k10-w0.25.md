## Run

| Item | Value |
| --- | --- |
| Suite | search |
| Label | v5-tfidf-k10-w0.25 |
| Started at | 2026-12-15T23:44:01.592628+09:00 |
| Commit | 11b4792aab7402f057900502da9accdf0a5f9277 (uncommitted changes) |
| Implementation | provider |
| Model | text-embedding-3-small |
| Base URL host | api.openai.com |
| Prompt version | - |
| Temperature | - |
| Repeats | 1 |
| Dimensions | 256 |
| RRF k | 10 |
| Keyword weight | 0.25 |
| Keyword method | tfidf |
| Dataset | docs/ai/evals/capture-search-corpus-v5.jsonl (sha256:f02c842b9fae) |
| Dataset | docs/ai/evals/capture-search-queries-v5.jsonl (sha256:a0b6a152967b) |

## Comparison

Documents: 175. Queries: 37 scored, 0 disputed (excluded).

| Mode | Recall@5 | Recall@10 | MRR | nDCG@5 |
| --- | --- | --- | --- | --- |
| keyword | 0.797 | 0.824 | 0.717 | 0.725 |
| semantic | 0.973 | 1.000 | 0.859 | 0.885 |
| hybrid | 1.000 | 1.000 | 0.921 | 0.941 |

## By tag

| Tag | Queries | keyword | semantic | hybrid |
| --- | --- | --- | --- | --- |
| ho-direct | 26 | 0.981 | 0.962 | 1.000 |
| ho-notation | 2 | 0.500 | 1.000 | 1.000 |
| ho-paraphrase | 9 | 0.333 | 1.000 | 1.000 |
| holdout | 37 | 0.797 | 0.973 | 1.000 |

## Latency

Latency is per query. semantic and hybrid include embedding the query, keyword does not. Disputed queries are counted.

| Mode | p50 | p95 |
| --- | --- | --- |
| keyword | 2.0 ms | 2.7 ms |
| semantic | 311.5 ms | 408.7 ms |
| hybrid | 329.6 ms | 425.2 ms |
