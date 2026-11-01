# Retrieval benchmark (v1, golden `de30b0531db8`)

Retrieval tier, k=10, CPU (query embedding, DB, reranking). Values are point estimates with 95% intervals; n counts questions with gold evidence. Latency is per search.

### Stage grid (all questions, section_tables)

| Configuration | hit@5 | hit@10 | MRR | p50 ms | p95 ms | Run |
|---|---|---|---|---|---|---|
| 1 naive: vector only | 0.10 [0.06, 0.17] (n=112) | 0.14 [0.09, 0.22] (n=112) | 0.07 [0.04, 0.12] (n=112) | 22 | 49 | `174d43b0-e4a7-4b4b-a257-c3b342a4a738` |
| 2 + metadata filters | 0.19 [0.13, 0.27] (n=112) | 0.29 [0.22, 0.38] (n=112) | 0.13 [0.08, 0.18] (n=112) | 18 | 39 | `0dfd139e-bff1-42bf-b336-818bda636d14` |
| 3 + keyword search (hybrid, RRF) | 0.21 [0.15, 0.30] (n=112) | 0.29 [0.22, 0.38] (n=112) | 0.12 [0.08, 0.17] (n=112) | 58 | 337 | `96800124-ebc0-43d3-883e-070582ebcbe4` |
| 4a + rerank (MiniLM-L6) | 0.21 [0.15, 0.30] (n=112) | 0.31 [0.23, 0.40] (n=112) | 0.15 [0.10, 0.20] (n=112) | 884 | 1219 | `57459366-4b44-417e-a471-cb3f87cb4c92` |
| 4b + rerank (bge-reranker-base) | 0.28 [0.20, 0.37] (n=112) | 0.38 [0.30, 0.48] (n=112) | 0.19 [0.13, 0.25] (n=112) | 5505 | 6752 | `db678fc4-f1af-49a3-b62b-d0817510d024` |
| 5 + rules rewrite | 0.22 [0.16, 0.31] (n=112) | 0.30 [0.23, 0.39] (n=112) | 0.16 [0.10, 0.21] (n=112) | 892 | 1310 | `02b4021e-7bcb-44e0-98fd-a2d91737eddc` |
| 6 + LLM rewrite | 0.21 [0.14, 0.29] (n=112) | 0.30 [0.23, 0.39] (n=112) | 0.14 [0.09, 0.19] (n=112) | 2096 | 5480 | `ff269561-9e7b-4a64-a436-3836a42256ba` |

### Chunking strategies (big-tech subset, n=45)

| Configuration | hit@5 | hit@10 | MRR | p50 ms | p95 ms | Run |
|---|---|---|---|---|---|---|
| + rerank (bge-reranker-base) · fixed | 0.67 [0.21, 0.94] (n=3) | 0.67 [0.21, 0.94] (n=3) | 0.67 [0.00, 1.00] (n=3) | 9038 | 10701 | `9421b245-1902-421f-848b-f8992e3500b3` |
| + rerank (bge-reranker-base) · section | 0.56 [0.27, 0.81] (n=9) | 0.67 [0.35, 0.88] (n=9) | 0.52 [0.22, 0.80] (n=9) | 5659 | 6644 | `c30e791e-b29d-423c-a88d-d11047a3f6f5` |
| + rerank (bge-reranker-base) · section_tables | 0.30 [0.17, 0.46] (n=37) | 0.38 [0.24, 0.54] (n=37) | 0.16 [0.07, 0.25] (n=37) | 4723 | 6800 | `38ae3008-78b6-41cb-94d8-6610da7b5c5c` |


### Paired strategy comparison

The table above scores each strategy on different questions: numeric questions only have gold evidence as a whole table chunk, which only `section_tables` produces. Restricted to questions scorable under every compared strategy:

| Questions | n | fixed hit@10 | section hit@10 | section_tables hit@10 |
|---|---:|---:|---:|---:|
| Gold under all three | 3 | 0.67 | 0.67 | 0.67 |
| Gold under section and section_tables | 9 | — | 0.67 (MRR 0.52) | 0.67 (MRR 0.43) |

There's no measurable difference where a comparison is possible. Decisions: [ADR-0007](../../adr/0007-chunking-strategy.md) (chunking) and [ADR-0008](../../adr/0008-retrieval-stages.md) (stages). Defaults: `backend/config/retrieval.yaml`.
