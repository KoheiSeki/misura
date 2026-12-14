## Run

| Item | Value |
| --- | --- |
| Suite | search |
| Label | v4-tfidf-k30-w0.25 |
| Started at | 2026-12-15T03:14:46.291545+09:00 |
| Commit | 10a776cd9c25ed837701dd4a9faca4a2ed2d5496 |
| Implementation | provider |
| Model | text-embedding-3-small |
| Base URL host | api.openai.com |
| Prompt version | - |
| Temperature | - |
| Repeats | 1 |
| Dimensions | 256 |
| RRF k | 30 |
| Keyword weight | 0.25 |
| Keyword method | tfidf |
| Dataset | docs/ai/evals/capture-search-corpus-v4.jsonl (sha256:b20e0197f172) |
| Dataset | docs/ai/evals/capture-search-queries-v4.jsonl (sha256:aa5d92b9d132) |

## Comparison

Documents: 145. Queries: 118 scored, 0 disputed (excluded).

| Mode | Recall@5 | Recall@10 | MRR | nDCG@5 |
| --- | --- | --- | --- | --- |
| keyword | 0.572 | 0.613 | 0.630 | 0.565 |
| semantic | 0.821 | 0.868 | 0.821 | 0.794 |
| hybrid | 0.839 | 0.905 | 0.856 | 0.821 |

## By tag

| Tag | Queries | keyword | semantic | hybrid |
| --- | --- | --- | --- | --- |
| compound | 4 | 0.292 | 0.792 | 0.854 |
| conjugation | 4 | 0.917 | 0.917 | 0.917 |
| exact | 20 | 0.900 | 1.000 | 1.000 |
| false-positive | 3 | 1.000 | 1.000 | 1.000 |
| long-text | 41 | 0.720 | 0.756 | 0.829 |
| long-vowel | 4 | 0.500 | 1.000 | 1.000 |
| lt-compound | 6 | 0.667 | 0.667 | 0.667 |
| lt-conjugation | 5 | 1.000 | 0.700 | 0.700 |
| lt-detail | 7 | 1.000 | 0.429 | 0.571 |
| lt-false-positive | 5 | 0.600 | 1.000 | 1.000 |
| lt-long-vowel | 3 | 0.500 | 0.833 | 0.833 |
| lt-natural | 7 | 0.929 | 1.000 | 1.000 |
| lt-okurigana | 3 | 0.500 | 0.667 | 1.000 |
| lt-paraphrase | 5 | 0.200 | 0.800 | 1.000 |
| notation | 11 | 0.273 | 0.364 | 0.409 |
| okurigana | 4 | 0.458 | 1.000 | 1.000 |
| paraphrase | 10 | 0.200 | 0.830 | 0.640 |
| particle | 4 | 0.250 | 1.000 | 1.000 |
| proper-noun | 18 | 0.722 | 0.944 | 0.944 |
| short-term | 4 | 0.583 | 0.688 | 0.750 |
| synonym | 9 | 0.000 | 1.000 | 1.000 |
| tokenization | 27 | 0.556 | 0.910 | 0.929 |
| unseen | 6 | 0.833 | 1.000 | 1.000 |

## Latency

Latency is per query. semantic and hybrid include embedding the query, keyword does not. Disputed queries are counted.

| Mode | p50 | p95 |
| --- | --- | --- |
| keyword | 1.3 ms | 2.0 ms |
| semantic | 304.0 ms | 974.3 ms |
| hybrid | 311.5 ms | 451.5 ms |
