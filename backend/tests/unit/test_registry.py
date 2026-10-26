import pytest

import filing_analyst.jobs.registry as registry
from tests.embedders import HashEmbedder
from tests.helpers import test_settings


async def test_registry_exposes_every_job_kind(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "get_embedder", lambda settings: HashEmbedder())
    handlers = await registry.build_handlers(
        test_settings(sec_user_agent="Jane jane@example.com"), None
    )  # type: ignore[arg-type]
    assert set(handlers) == {"ingest_company", "ingest_filing", "load_xbrl", "ingest_note"}
