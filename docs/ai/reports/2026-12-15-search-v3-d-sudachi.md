## Run

| Item | Value |
| --- | --- |
| Suite | search |
| Label | v3-d-sudachi |
| Started at | 2026-12-15T01:08:37.878866+09:00 |
| Commit | 616de8c05203d76bbb1a2badfa413857cca5e174 |
| Implementation | provider |
| Model | text-embedding-3-small |
| Base URL host | api.openai.com |
| Prompt version | - |
| Temperature | - |
| Repeats | 1 |
| Dimensions | 256 |
| RRF k | 10 |
| Keyword weight | 0.25 |
| Keyword method | sudachi |
| Dataset | docs/ai/evals/capture-search-corpus-v3.jsonl (sha256:3d3c1f48b93c) |
| Dataset | docs/ai/evals/capture-search-queries-v3.jsonl (sha256:45b8ae60e75b) |

## Comparison

Documents: 113. Queries: 77 scored, 0 disputed (excluded).

| Mode | Recall@5 | Recall@10 | MRR | nDCG@5 |
| --- | --- | --- | --- | --- |
| keyword | 0.727 | 0.729 | 0.721 | 0.720 |
| semantic | 0.857 | 0.901 | 0.877 | 0.844 |
| hybrid | 0.862 | 0.923 | 0.860 | 0.837 |

## By tag

| Tag | Queries | keyword | semantic | hybrid |
| --- | --- | --- | --- | --- |
| compound | 4 | 0.958 | 0.750 | 0.854 |
| conjugation | 4 | 1.000 | 0.917 | 0.917 |
| exact | 20 | 1.000 | 1.000 | 1.000 |
| false-positive | 3 | 1.000 | 1.000 | 1.000 |
| long-vowel | 4 | 1.000 | 1.000 | 1.000 |
| notation | 11 | 0.636 | 0.364 | 0.364 |
| okurigana | 4 | 1.000 | 1.000 | 1.000 |
| paraphrase | 10 | 0.200 | 0.855 | 0.855 |
| particle | 4 | 1.000 | 1.000 | 1.000 |
| proper-noun | 18 | 0.833 | 0.944 | 0.944 |
| short-term | 4 | 0.792 | 0.688 | 0.688 |
| synonym | 9 | 0.111 | 1.000 | 1.000 |
| tokenization | 27 | 0.963 | 0.904 | 0.920 |
| unseen | 6 | 0.833 | 1.000 | 1.000 |

## Latency

Latency is per query. semantic and hybrid include embedding the query, keyword does not. Disputed queries are counted.

| Mode | p50 | p95 |
| --- | --- | --- |
| keyword | 4.6 ms | 5.8 ms |
| semantic | 302.8 ms | 424.1 ms |
| hybrid | 320.9 ms | 561.0 ms |
