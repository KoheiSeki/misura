## Run

| Item | Value |
| --- | --- |
| Suite | search |
| Label | v5-sudachi-k10-w0.75 |
| Started at | 2026-12-15T23:42:38.006010+09:00 |
| Commit | 11b4792aab7402f057900502da9accdf0a5f9277 (uncommitted changes) |
| Implementation | provider |
| Model | text-embedding-3-small |
| Base URL host | api.openai.com |
| Prompt version | - |
| Temperature | - |
| Repeats | 1 |
| Dimensions | 256 |
| RRF k | 10 |
| Keyword weight | 0.75 |
| Keyword method | sudachi |
| Dataset | docs/ai/evals/capture-search-corpus-v5.jsonl (sha256:f02c842b9fae) |
| Dataset | docs/ai/evals/capture-search-queries-v5.jsonl (sha256:a0b6a152967b) |

## Comparison

Documents: 175. Queries: 37 scored, 0 disputed (excluded).

| Mode | Recall@5 | Recall@10 | MRR | nDCG@5 |
| --- | --- | --- | --- | --- |
| keyword | 0.892 | 0.892 | 0.876 | 0.878 |
| semantic | 0.973 | 1.000 | 0.859 | 0.885 |
| hybrid | 1.000 | 1.000 | 0.901 | 0.926 |

## By tag

| Tag | Queries | keyword | semantic | hybrid |
| --- | --- | --- | --- | --- |
| ho-direct | 26 | 1.000 | 0.962 | 1.000 |
| ho-notation | 2 | 0.500 | 1.000 | 1.000 |
| ho-paraphrase | 9 | 0.667 | 1.000 | 1.000 |
| holdout | 37 | 0.892 | 0.973 | 1.000 |

## Latency

Latency is per query. semantic and hybrid include embedding the query, keyword does not. Disputed queries are counted.

| Mode | p50 | p95 |
| --- | --- | --- |
| keyword | 14.8 ms | 18.2 ms |
| semantic | 313.0 ms | 461.7 ms |
| hybrid | 317.2 ms | 476.3 ms |
