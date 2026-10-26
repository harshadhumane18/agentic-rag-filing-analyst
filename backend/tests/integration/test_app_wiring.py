from pathlib import Path

from filing_analyst.api.app import create_app
from filing_analyst.llm.client import LlmClient
from tests.conftest import DbUrls
from tests.helpers import client_for, test_settings

CONFIG = Path(__file__).resolve().parents[2] / "config" / "llm.yaml"


async def test_app_exposes_llm_client_and_is_ready(migrated_db: DbUrls) -> None:
    app = create_app(test_settings(db_app_url=migrated_db.app, llm_config_path=CONFIG))
    assert isinstance(app.state.llm, LlmClient)
    async with client_for(app) as c:
        assert (await c.get("/health/ready")).status_code == 200
