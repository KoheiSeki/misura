## Run

| Item | Value |
| --- | --- |
| Suite | search |
| Label | v4-sudachi-k60-w0.25 |
| Started at | 2026-12-15T02:58:04.083112+09:00 |
| Commit | 1caf5d452b7ff7ab4a0dca84c4283cd69cb592f7 |
| Implementation | provider |
| Model | text-embedding-3-small |
| Base URL host | api.openai.com |
| Prompt version | - |
| Temperature | - |
| Repeats | 1 |
| Dimensions | 256 |
| RRF k | 60 |
| Keyword weight | 0.25 |
| Keyword method | sudachi |
| Dataset | docs/ai/evals/capture-search-corpus-v4.jsonl (sha256:b20e0197f172) |
| Dataset | docs/ai/evals/capture-search-queries-v4.jsonl (sha256:aa5d92b9d132) |

## Comparison

Documents: 145. Queries: 118 scored, 0 disputed (excluded).

| Mode | Recall@5 | Recall@10 | MRR | nDCG@5 |
| --- | --- | --- | --- | --- |
| keyword | 0.775 | 0.777 | 0.763 | 0.763 |
| semantic | 0.820 | 0.868 | 0.821 | 0.793 |
| hybrid | 0.848 | 0.931 | 0.827 | 0.812 |

## By tag

| Tag | Queries | keyword | semantic | hybrid |
| --- | --- | --- | --- | --- |
| compound | 4 | 0.958 | 0.750 | 0.958 |
| conjugation | 4 | 1.000 | 0.917 | 0.917 |
| exact | 20 | 1.000 | 1.000 | 1.000 |
| false-positive | 3 | 1.000 | 1.000 | 1.000 |
| long-text | 41 | 0.866 | 0.756 | 0.854 |
| long-vowel | 4 | 1.000 | 1.000 | 1.000 |
| lt-compound | 6 | 1.000 | 0.667 | 0.833 |
| lt-conjugation | 5 | 0.900 | 0.700 | 0.900 |
| lt-detail | 7 | 1.000 | 0.429 | 0.571 |
| lt-false-positive | 5 | 1.000 | 1.000 | 1.000 |
| lt-long-vowel | 3 | 1.000 | 0.833 | 0.833 |
| lt-natural | 7 | 1.000 | 1.000 | 1.000 |
| lt-okurigana | 3 | 0.333 | 0.667 | 0.667 |
| lt-paraphrase | 5 | 0.400 | 0.800 | 1.000 |
| notation | 11 | 0.636 | 0.364 | 0.455 |
| okurigana | 4 | 1.000 | 1.000 | 1.000 |
| paraphrase | 10 | 0.200 | 0.830 | 0.560 |
| particle | 4 | 1.000 | 1.000 | 1.000 |
| proper-noun | 18 | 0.833 | 0.944 | 0.944 |
| short-term | 4 | 0.792 | 0.688 | 0.750 |
| synonym | 9 | 0.111 | 1.000 | 1.000 |
| tokenization | 27 | 0.963 | 0.904 | 0.944 |
| unseen | 6 | 0.833 | 1.000 | 1.000 |

## Latency

Latency is per query. semantic and hybrid include embedding the query, keyword does not. Disputed queries are counted.

| Mode | p50 | p95 |
| --- | --- | --- |
| keyword | 12.1 ms | 13.3 ms |
| semantic | 304.9 ms | 503.4 ms |
| hybrid | 332.0 ms | 512.5 ms |
