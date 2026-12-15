## Run

| Item | Value |
| --- | --- |
| Suite | search |
| Label | v4-sudachi-k30-w0.5 |
| Started at | 2026-12-15T02:51:07.152217+09:00 |
| Commit | 0a8ac8399e0590e635102e3b3ba763abdc4c4f6d |
| Implementation | provider |
| Model | text-embedding-3-small |
| Base URL host | api.openai.com |
| Prompt version | - |
| Temperature | - |
| Repeats | 1 |
| Dimensions | 256 |
| RRF k | 30 |
| Keyword weight | 0.5 |
| Keyword method | sudachi |
| Dataset | docs/ai/evals/capture-search-corpus-v4.jsonl (sha256:b20e0197f172) |
| Dataset | docs/ai/evals/capture-search-queries-v4.jsonl (sha256:aa5d92b9d132) |

## Comparison

Documents: 145. Queries: 118 scored, 0 disputed (excluded).

| Mode | Recall@5 | Recall@10 | MRR | nDCG@5 |
| --- | --- | --- | --- | --- |
| keyword | 0.775 | 0.777 | 0.763 | 0.763 |
| semantic | 0.820 | 0.868 | 0.821 | 0.793 |
| hybrid | 0.855 | 0.964 | 0.831 | 0.816 |

## By tag

| Tag | Queries | keyword | semantic | hybrid |
| --- | --- | --- | --- | --- |
| compound | 4 | 0.958 | 0.750 | 0.958 |
| conjugation | 4 | 1.000 | 0.917 | 0.917 |
| exact | 20 | 1.000 | 1.000 | 1.000 |
| false-positive | 3 | 1.000 | 1.000 | 1.000 |
| long-text | 41 | 0.866 | 0.756 | 0.817 |
| long-vowel | 4 | 1.000 | 1.000 | 1.000 |
| lt-compound | 6 | 1.000 | 0.667 | 0.833 |
| lt-conjugation | 5 | 0.900 | 0.700 | 0.800 |
| lt-detail | 7 | 1.000 | 0.429 | 0.571 |
| lt-false-positive | 5 | 1.000 | 1.000 | 1.000 |
| lt-long-vowel | 3 | 1.000 | 0.833 | 0.833 |
| lt-natural | 7 | 1.000 | 1.000 | 1.000 |
| lt-okurigana | 3 | 0.333 | 0.667 | 0.667 |
| lt-paraphrase | 5 | 0.400 | 0.800 | 0.800 |
| notation | 11 | 0.636 | 0.364 | 0.636 |
| okurigana | 4 | 1.000 | 1.000 | 1.000 |
| paraphrase | 10 | 0.200 | 0.830 | 0.560 |
| particle | 4 | 1.000 | 1.000 | 1.000 |
| proper-noun | 18 | 0.833 | 0.944 | 0.944 |
| short-term | 4 | 0.792 | 0.688 | 0.812 |
| synonym | 9 | 0.111 | 1.000 | 1.000 |
| tokenization | 27 | 0.963 | 0.904 | 0.954 |
| unseen | 6 | 0.833 | 1.000 | 1.000 |

## Latency

Latency is per query. semantic and hybrid include embedding the query, keyword does not. Disputed queries are counted.

| Mode | p50 | p95 |
| --- | --- | --- |
| keyword | 12.2 ms | 14.0 ms |
| semantic | 306.4 ms | 772.7 ms |
| hybrid | 326.1 ms | 614.0 ms |
