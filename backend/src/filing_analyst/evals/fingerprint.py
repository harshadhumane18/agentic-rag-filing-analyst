"""What the eval measured against: parser version, filing chunks, XBRL facts and model ids.

Part of the eval config hash, so re-ingestion, re-chunking or a model swap makes a run
non-resumable instead of mixing results measured on different evidence. Team notes are left
out: they are per-team test data, seeded separately.
"""

import hashlib
import json

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from filing_analyst.ingest.version import PARSER_VERSION

CHUNKS = text(
    "select count(*) as n, md5(string_agg(c.id::text || md5(c.text), ',' order by c.id)) as h "
    "from chunks c where c.strategy = :s and c.source_kind = 'filing'"
)
FACTS = text(
    "select count(*) as n, md5(string_agg(f.id::text || f.value::text, ',' order by f.id)) as h "
    "from xbrl_facts f"
)


async def corpus_fingerprint(
    sm: async_sessionmaker[AsyncSession], strategy: str, models: dict[str, str]
) -> str:
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        chunks = (await s.execute(CHUNKS, {"s": strategy})).one()
        facts = (await s.execute(FACTS)).one()
    canonical = json.dumps(
        {
            "parser": PARSER_VERSION,
            "models": models,
            "chunks": [chunks.n, chunks.h],
            "facts": [facts.n, facts.h],
        },
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()
