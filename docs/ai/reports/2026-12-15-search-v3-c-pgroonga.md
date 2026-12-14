## Run

| Item | Value |
| --- | --- |
| Suite | search |
| Label | v3-c-pgroonga |
| Started at | 2026-12-15T01:06:42.997154+09:00 |
| Commit | 7d6ab6fc173e7011ac48716f8a78e1b2f1501c5b |
| Implementation | provider |
| Model | text-embedding-3-small |
| Base URL host | api.openai.com |
| Prompt version | - |
| Temperature | - |
| Repeats | 1 |
| Dimensions | 256 |
| RRF k | 10 |
| Keyword weight | 0.25 |
| Keyword method | pgroonga |
| Dataset | docs/ai/evals/capture-search-corpus-v3.jsonl (sha256:3d3c1f48b93c) |
| Dataset | docs/ai/evals/capture-search-queries-v3.jsonl (sha256:45b8ae60e75b) |

## Comparison

Documents: 113. Queries: 77 scored, 0 disputed (excluded).

| Mode | Recall@5 | Recall@10 | MRR | nDCG@5 |
| --- | --- | --- | --- | --- |
| keyword | 0.518 | 0.524 | 0.550 | 0.515 |
| semantic | 0.857 | 0.901 | 0.877 | 0.844 |
| hybrid | 0.869 | 0.923 | 0.878 | 0.852 |

## By tag

| Tag | Queries | keyword | semantic | hybrid |
| --- | --- | --- | --- | --- |
| compound | 4 | 0.958 | 0.750 | 0.854 |
| conjugation | 4 | 0.125 | 0.917 | 0.917 |
| exact | 20 | 1.000 | 1.000 | 1.000 |
| false-positive | 3 | 1.000 | 1.000 | 1.000 |
| long-vowel | 4 | 0.750 | 1.000 | 1.000 |
| notation | 11 | 0.182 | 0.364 | 0.364 |
| okurigana | 4 | 0.458 | 1.000 | 1.000 |
| paraphrase | 10 | 0.100 | 0.855 | 0.855 |
| particle | 4 | 0.250 | 1.000 | 1.000 |
| proper-noun | 18 | 0.722 | 0.944 | 0.944 |
| short-term | 4 | 0.938 | 0.688 | 0.812 |
| synonym | 9 | 0.000 | 1.000 | 1.000 |
| tokenization | 27 | 0.627 | 0.904 | 0.938 |
| unseen | 6 | 0.667 | 1.000 | 1.000 |

## Latency

Latency is per query. semantic and hybrid include embedding the query, keyword does not. Disputed queries are counted.

| Mode | p50 | p95 |
| --- | --- | --- |
| keyword | 4.2 ms | 6.9 ms |
| semantic | 307.4 ms | 729.9 ms |
| hybrid | 320.0 ms | 703.9 ms |
