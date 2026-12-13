## Run

| Item | Value |
| --- | --- |
| Suite | search |
| Label | v3-a-baseline |
| Started at | 2026-12-13T19:10:57.010331+09:00 |
| Commit | 7eee59277029a14ba87447edfd51b7e8d36e18ce |
| Implementation | provider |
| Model | text-embedding-3-small |
| Base URL host | api.openai.com |
| Prompt version | - |
| Temperature | - |
| Repeats | 1 |
| Dimensions | 256 |
| RRF k | 10 |
| Keyword weight | 0.25 |
| Dataset | docs/ai/evals/capture-search-corpus-v3.jsonl (sha256:3d3c1f48b93c) |
| Dataset | docs/ai/evals/capture-search-queries-v3.jsonl (sha256:45b8ae60e75b) |

## Comparison

Documents: 113. Queries: 77 scored, 0 disputed (excluded).

| Mode | Recall@5 | Recall@10 | MRR | nDCG@5 |
| --- | --- | --- | --- | --- |
| keyword | 0.556 | 0.556 | 0.627 | 0.562 |
| semantic | 0.859 | 0.901 | 0.877 | 0.846 |
| hybrid | 0.860 | 0.923 | 0.885 | 0.848 |

## By tag

| Tag | Queries | keyword | semantic | hybrid |
| --- | --- | --- | --- | --- |
| compound | 4 | 0.292 | 0.792 | 0.854 |
| conjugation | 4 | 1.000 | 0.917 | 0.917 |
| exact | 20 | 0.900 | 1.000 | 1.000 |
| false-positive | 3 | 1.000 | 1.000 | 1.000 |
| long-vowel | 4 | 0.500 | 1.000 | 1.000 |
| notation | 11 | 0.273 | 0.364 | 0.364 |
| okurigana | 4 | 0.458 | 1.000 | 1.000 |
| paraphrase | 10 | 0.350 | 0.855 | 0.835 |
| particle | 4 | 1.000 | 1.000 | 1.000 |
| proper-noun | 18 | 0.722 | 0.944 | 0.944 |
| short-term | 4 | 0.583 | 0.688 | 0.688 |
| synonym | 9 | 0.000 | 1.000 | 1.000 |
| tokenization | 27 | 0.679 | 0.910 | 0.920 |
| unseen | 6 | 0.833 | 1.000 | 1.000 |

## Latency

Latency is per query. semantic and hybrid include embedding the query, keyword does not. Disputed queries are counted.

| Mode | p50 | p95 |
| --- | --- | --- |
| keyword | 0.7 ms | 1.0 ms |
| semantic | 292.7 ms | 407.8 ms |
| hybrid | 298.2 ms | 387.1 ms |
