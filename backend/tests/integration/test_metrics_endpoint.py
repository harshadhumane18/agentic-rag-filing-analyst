from pathlib import Path

from filing_analyst.api.app import create_app
from tests.conftest import DbUrls
from tests.helpers import client_for, test_settings

CONFIG = Path(__file__).resolve().parents[2] / "config" / "llm.yaml"


async def test_metrics_counts_requests_by_route_template(migrated_db: DbUrls) -> None:
    app = create_app(test_settings(db_app_url=migrated_db.app, llm_config_path=CONFIG))
    async with client_for(app) as c:
        await c.get("/health/live")
        await c.get("/api/v1/notes/00000000-0000-0000-0000-000000000000")  # 401, templated route
        body = (await c.get("/metrics")).text
    assert 'fa_http_requests_total{method="GET",route="/health/live",status="200"}' in body
    assert 'route="/api/v1/notes/{note_id}",status="401"' in body
    assert "00000000-0000" not in body  # raw paths never become labels
