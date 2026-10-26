# ADR-0001: pgvector in Postgres over a dedicated vector database

**Status:** Accepted (2026-10-23)

## Context
- The system stores filing chunks with embeddings, keyword indexes, XBRL facts, and **team-private notes**. It must guarantee that one team can never retrieve another team's notes.
- Candidates: Pinecone (managed only), FAISS (library), Weaviate / Qdrant / Milvus (dedicated DBs), and pgvector inside the Postgres we already need.
- Scale: about 30 companies × 3 years of 10-K/10-Q, i.e. a few hundred thousand chunks.
- Budget: $0, local-first.

## Decision
Use **PostgreSQL 16 + pgvector** (HNSW) for vectors, with Postgres full-text search for keywords. One database holds vectors, text, structured facts and access control.

## Consequences
**Positive:**
- **Access control in one place.** Row-level security applies to the same rows that hold the vectors, so a retrieval bug cannot bypass tenant isolation. A separate vector store would need permission metadata kept in sync, which is where leaks happen.
- **One query can combine** keyword ranking, vector similarity, metadata filters and joins to XBRL facts.
- **No dual writes.** A document, its chunks and its embeddings commit in one transaction.
- **One fewer service** to run, back up and secure, at $0.

**Negative:**
- Lower peak vector throughput than dedicated engines at tens of millions of vectors. That's irrelevant at our scale; revisit if the corpus grows by about 100×.
- Postgres full-text ranking isn't true BM25. We describe it as "keyword search".

**Mitigation:** retrieval sits behind a `Retriever` interface (roadmap §2), so the store can be swapped without touching the agent.
