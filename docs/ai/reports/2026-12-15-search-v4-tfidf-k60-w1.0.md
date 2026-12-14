## Run

| Item | Value |
| --- | --- |
| Suite | search |
| Label | v4-tfidf-k60-w1.0 |
| Started at | 2026-12-15T03:30:41.710239+09:00 |
| Commit | 6abbe48123cb95d9634d6cf7777d899b530becea |
| Implementation | provider |
| Model | text-embedding-3-small |
| Base URL host | api.openai.com |
| Prompt version | - |
| Temperature | - |
| Repeats | 1 |
| Dimensions | 256 |
| RRF k | 60 |
| Keyword weight | 1.0 |
| Keyword method | tfidf |
| Dataset | docs/ai/evals/capture-search-corpus-v4.jsonl (sha256:b20e0197f172) |
| Dataset | docs/ai/evals/capture-search-queries-v4.jsonl (sha256:aa5d92b9d132) |

## Comparison

Documents: 145. Queries: 118 scored, 0 disputed (excluded).

| Mode | Recall@5 | Recall@10 | MRR | nDCG@5 |
| --- | --- | --- | --- | --- |
| keyword | 0.572 | 0.613 | 0.630 | 0.565 |
| semantic | 0.820 | 0.868 | 0.821 | 0.793 |
| hybrid | 0.862 | 0.915 | 0.862 | 0.838 |

## By tag

| Tag | Queries | keyword | semantic | hybrid |
| --- | --- | --- | --- | --- |
| compound | 4 | 0.292 | 0.750 | 0.896 |
| conjugation | 4 | 0.917 | 0.917 | 0.917 |
| exact | 20 | 0.900 | 1.000 | 1.000 |
| false-positive | 3 | 1.000 | 1.000 | 1.000 |
| long-text | 41 | 0.720 | 0.756 | 0.915 |
| long-vowel | 4 | 0.500 | 1.000 | 1.000 |
| lt-compound | 6 | 0.667 | 0.667 | 1.000 |
| lt-conjugation | 5 | 1.000 | 0.700 | 0.900 |
| lt-detail | 7 | 1.000 | 0.429 | 1.000 |
| lt-false-positive | 5 | 0.600 | 1.000 | 1.000 |
| lt-long-vowel | 3 | 0.500 | 0.833 | 0.833 |
| lt-natural | 7 | 0.929 | 1.000 | 0.929 |
| lt-okurigana | 3 | 0.500 | 0.667 | 1.000 |
| lt-paraphrase | 5 | 0.200 | 0.800 | 0.600 |
| notation | 11 | 0.273 | 0.364 | 0.455 |
| okurigana | 4 | 0.458 | 1.000 | 0.875 |
| paraphrase | 10 | 0.200 | 0.830 | 0.500 |
| particle | 4 | 0.250 | 1.000 | 1.000 |
| proper-noun | 18 | 0.722 | 0.944 | 0.944 |
| short-term | 4 | 0.583 | 0.688 | 0.875 |
| synonym | 9 | 0.000 | 1.000 | 1.000 |
| tokenization | 27 | 0.556 | 0.904 | 0.935 |
| unseen | 6 | 0.833 | 1.000 | 1.000 |

## Latency

Latency is per query. semantic and hybrid include embedding the query, keyword does not. Disputed queries are counted.

| Mode | p50 | p95 |
| --- | --- | --- |
| keyword | 1.3 ms | 2.0 ms |
| semantic | 319.1 ms | 1,326.4 ms |
| hybrid | 321.7 ms | 1,025.1 ms |
