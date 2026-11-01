# Retrieval benchmark, M9 re-baseline (v1, golden `de30b0531db8`)

Retrieval tier, k=10, CPU (query embedding, DB, reranking). Values are point estimates with 95% intervals; n counts questions with gold evidence. Latency is per search, measured on an otherwise idle laptop.

**What changed since the [2026-10-27 benchmark](2026-10-27-retrieval-benchmark.md):** only the grader (M9).
- Gold table chunks are matched by rounding-aware cell values instead of text substrings. EPS 6.08 no longer "matches" tables of contents or a $0.00001 par value.
- hit@k needs every company's evidence for a comparison. A comparison whose other company's evidence can't be located at all is now *unscorable* rather than scored on one side. That's why n is 108, not 112.

hit@10 moved by at most 0.04 per row (vector only 0.14 → 0.14, + filters 0.29 → 0.30, bge rerank 0.38 → 0.37). The inflation was real for small per-share figures but rare in this set. The stage ranking and the ADR-0008 defaults (filters on; keyword, rerank and rewrite off) are unchanged.

### Stage grid (all questions, section_tables)

| Configuration | hit@5 | hit@10 | MRR | p50 ms | p95 ms | Run |
|---|---|---|---|---|---|---|
| 1 naive: vector only | 0.10 [0.06, 0.17] (n=108) | 0.14 [0.09, 0.22] (n=108) | 0.07 [0.03, 0.12] (n=108) | 26 | 59 | `22042c29-318d-4e0b-8d3d-427765eb1679` |
| 2 + metadata filters | 0.19 [0.13, 0.28] (n=108) | 0.30 [0.22, 0.39] (n=108) | 0.13 [0.08, 0.19] (n=108) | 20 | 49 | `567f5a99-3ce2-4c23-9346-583d2b4ad8ce` |
| 3 + keyword search (hybrid, RRF) | 0.22 [0.15, 0.31] (n=108) | 0.30 [0.22, 0.39] (n=108) | 0.13 [0.08, 0.17] (n=108) | 62 | 317 | `193226a8-f895-457d-9d3a-dedf6968547d` |
| 4a + rerank (MiniLM-L6) | 0.21 [0.15, 0.30] (n=108) | 0.27 [0.19, 0.36] (n=108) | 0.15 [0.09, 0.21] (n=108) | 1104 | 1628 | `7db356c1-3c18-4527-be56-9d1e4de90fa2` |
| 4b + rerank (bge-reranker-base) | 0.28 [0.20, 0.37] (n=108) | 0.37 [0.29, 0.46] (n=108) | 0.20 [0.14, 0.26] (n=108) | 6120 | 7725 | `2230ec9f-1e1f-4797-93bb-2503323660c8` |
| 5 + rules rewrite | 0.21 [0.15, 0.30] (n=108) | 0.26 [0.19, 0.35] (n=108) | 0.16 [0.10, 0.22] (n=108) | 1029 | 1443 | `3ae36a94-d472-4108-a745-b28b97912aa7` |
| 6 + LLM rewrite | 0.20 [0.14, 0.29] (n=108) | 0.28 [0.20, 0.37] (n=108) | 0.15 [0.09, 0.21] (n=108) | 1189 | 2978 | `63de5450-cadd-4f10-8f16-c646f76dd83d` |

### Chunking strategies (big-tech subset, n=45)

| Configuration | hit@5 | hit@10 | MRR | p50 ms | p95 ms | Run |
|---|---|---|---|---|---|---|
| + rerank (bge-reranker-base) · fixed | 0.67 [0.21, 0.94] (n=3) | 0.67 [0.21, 0.94] (n=3) | 0.67 [0.00, 1.00] (n=3) | 6418 | 7578 | `8fa26afb-5510-4a4b-b7d1-0a19221645df` |
| + rerank (bge-reranker-base) · section | 0.56 [0.27, 0.81] (n=9) | 0.67 [0.35, 0.88] (n=9) | 0.52 [0.22, 0.80] (n=9) | 6100 | 7189 | `14eef3fc-386f-4742-b7a1-fc1819063051` |
| + rerank (bge-reranker-base) · section_tables | 0.30 [0.17, 0.46] (n=37) | 0.38 [0.24, 0.54] (n=37) | 0.15 [0.07, 0.25] (n=37) | 5050 | 7314 | `e3d373a8-9e07-436d-8303-aa2faffa8e28` |

