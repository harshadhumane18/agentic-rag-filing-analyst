# ADR-0013: Memory is explicit, per user, and built on Postgres

**Status:** Accepted (2026-10-28)

## Context
- Spec §10 asks for two kinds of memory:
  - **short-term:** follow-ups within a conversation
  - **long-term:** facts the user wants kept across sessions
- Memory is also a new way to persist an attack (a planted instruction) and a new way to leak data across users.

## Decision
- **Short-term memory:**
  - Recent turns are kept word for word inside a token budget (`FA_CONTEXT_BUDGET_TOKENS`, at least 2 turns).
  - Older turns are folded into one stored summary per conversation. The summary records how many messages it covers and is only ever *extended*, so each turn is summarised once.
  - If summarisation fails, the agent falls back to the recent turns.
  - A follow-up is rewritten into a standalone question before planning and retrieval.
  - The scope guard checks a follow-up together with the previous user turn. The injection and advice guards see only the new text.
- **Long-term memory:**
  - **Written only by `POST /api/v1/memories`,** which the user triggers by confirming a suggestion or adding a memory on the Memory page.
  - "Remember that …" in chat only *suggests* a memory; nothing is stored silently.
  - **Owner-only RLS (user + team),** so a teammate can't see it either.
  - **Content the injection guard flags is refused at save time.** Whatever is retrieved is given to the LLM HTML-escaped inside `<memory>` tags and labelled untrusted.
  - **Retrieval:** pgvector cosine search over the corpus embedder, top 3 with a distance cutoff.
  - **Eval runs never read memories.**
  - **Delete is a hard delete.**
- **No memory framework.** The whole feature is two tables and about 200 lines of code.

## Consequences
- **Memory is small and inspectable,** and the guarantees are tested:
  - leak probes for a teammate and for another team
  - planted-instruction probes
  - a forget test that checks with the owner role
  - follow-up eval: 15/16
- **No automatic extraction of memories from conversations.** That would be "silent storage", which the spec rules out.
