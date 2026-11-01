"""Hybrid retriever: auto-filters → rewrite → keyword + vector per sub-query → RRF → rerank.

Every stage can be switched off in RetrievalConfig, so the benchmark measures each one. All
searches for a question run in one tenant_session, so RLS scopes them to public chunks plus the
principal's own team notes.
"""

import asyncio
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.answers.schema import ChunkRef
from filing_analyst.auth.principal import Principal
from filing_analyst.corpus.manifest import Company
from filing_analyst.db.tenant import tenant_session
from filing_analyst.ingest.embed import Embedder
from filing_analyst.llm.protocols import ChatClient
from filing_analyst.llm.types import DataClass
from filing_analyst.retrieval.filters import extract_filters
from filing_analyst.retrieval.fusion import rrf
from filing_analyst.retrieval.keyword import keyword_search
from filing_analyst.retrieval.rerank import Reranker
from filing_analyst.retrieval.rewrite import Synonyms, llm_rewrite, rule_rewrite
from filing_analyst.retrieval.types import RetrievalConfig, RetrievalQuery, RetrievedChunk
from filing_analyst.retrieval.vector import vector_search

CHUNK_ROWS = text(
    "select id, document_id, char_start, char_end, source_kind, text, embed_text "
    "from chunks where id = any(:ids)"
)


def select_with_quota(order: Sequence[UUID], members: Sequence[set[UUID]], k: int) -> list[UUID]:
    """Top-k of `order`, but each sub-query first gets up to ⌈k/n⌉ of its own best results
    (round-robin), so a comparison keeps evidence for every company."""
    quota = -(-k // len(members))
    chosen: set[UUID] = set()
    own = [[u for u in order if u in m] for m in members]
    for r in range(quota):
        for lst in own:
            have = sum(u in chosen for u in lst)  # overlap with other sub-queries counts
            nxt = next((u for u in lst if u not in chosen), None)
            if len(chosen) < k and have <= r and nxt is not None:
                chosen.add(nxt)
    for u in order:
        if len(chosen) >= k:
            break
        chosen.add(u)
    return [u for u in order if u in chosen]


class Retriever:
    def __init__(
        self,
        sm_app: async_sessionmaker[AsyncSession],
        embedder: Embedder,
        reranker: Reranker,
        companies: list[Company],
        synonyms: Synonyms,
        config: RetrievalConfig,
        llm: ChatClient | None = None,
    ) -> None:
        self._sm, self._embedder, self._reranker = sm_app, embedder, reranker
        self._companies, self._synonyms, self.config, self._llm = (
            companies,
            synonyms,
            config,
            llm,
        )

    async def _subqueries(
        self, q: RetrievalQuery, principal: Principal | None
    ) -> list[RetrievalQuery]:
        filters = q.filters
        if self.config.auto_filters:
            filters = q.filters.merged_over(extract_filters(q.text, self._companies))
        if self.config.rewrite == "off":
            return [RetrievalQuery(q.text, filters, q.k)]
        subs = rule_rewrite(
            q.text, filters, self._synonyms if self.config.rewrite == "rules" else []
        )
        if self.config.rewrite == "llm" and self._llm is not None:
            # questions asked inside a team may carry private context: never to non-private routes
            dc = DataClass.PRIVATE if principal else DataClass.PUBLIC
            extra = await llm_rewrite(self._llm, q.text, dc)
            subs += [RetrievalQuery(t, base.filters) for t in extra for base in list(subs)]
        return subs

    async def search(self, q: RetrievalQuery, principal: Principal | None) -> list[RetrievedChunk]:
        cfg = self.config
        subs = await self._subqueries(q, principal)
        vecs: dict[str, list[float]] = {}
        if cfg.vector:
            for t in dict.fromkeys(s.text for s in subs):
                vecs[t] = await asyncio.to_thread(self._embedder.embed_query, t)
        rankings: dict[str, list[UUID]] = {}
        async with tenant_session(
            self._sm,
            tenant_id=principal.tenant_id if principal else None,
            user_id=principal.user_id if principal else None,
        ) as s:
            for i, sub in enumerate(subs):
                if cfg.keyword:
                    hits = await keyword_search(s, sub, cfg.strategy, cfg.candidates)
                    rankings[f"keyword/{i}"] = [h for h, _ in hits]
                if cfg.vector:
                    hits = await vector_search(s, sub, vecs[sub.text], cfg.strategy, cfg.candidates)
                    rankings[f"vector/{i}"] = [h for h, _ in hits]
            fused = rrf(rankings, cfg.fusion_k)[: cfg.candidates]
            rows = {
                UUID(str(r.id)): r
                for r in (await s.execute(CHUNK_ROWS, {"ids": [cid for cid, _, _ in fused]})).all()
            }

        stage: dict[UUID, dict[str, float]] = {}
        for cid, score, ranks in fused:
            st: dict[str, float] = {"rrf": score}
            for name, rank in ranks.items():
                key = name.split("/")[0]
                st[key] = float(min(rank, st.get(key, rank)))
            stage[cid] = st
        order = [cid for cid, _, _ in fused if cid in rows]
        if cfg.rerank and order:
            scores = await asyncio.to_thread(
                self._reranker.rerank,
                q.text,
                [rows[cid].embed_text[: cfg.rerank_max_chars] for cid in order],
            )
            for cid, sc in zip(order, scores, strict=True):
                stage[cid]["rerank"] = sc
            order.sort(key=lambda cid: -stage[cid]["rerank"])
        members = [
            {cid for name, ids in rankings.items() if name.endswith(f"/{i}") for cid in ids}
            for i in range(len(subs))
        ]
        return [
            RetrievedChunk(
                ChunkRef(
                    chunk_id=cid,
                    document_id=UUID(str(rows[cid].document_id)),
                    char_start=rows[cid].char_start,
                    char_end=rows[cid].char_end,
                    source_kind=rows[cid].source_kind,
                ),
                rows[cid].text,
                stage[cid]["rerank" if cfg.rerank else "rrf"],
                stage[cid],
            )
            for cid in select_with_quota(order, members, q.k)
        ]
