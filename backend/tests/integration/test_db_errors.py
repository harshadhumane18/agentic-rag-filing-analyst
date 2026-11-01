import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from filing_analyst.db.engine import make_engine
from tests.conftest import DbUrls


async def test_sql_errors_never_dump_bound_values(migrated_db: DbUrls) -> None:
    """A failing statement's message ends up in logs and traces: SQLAlchemy must not append the
    values bound to it (questions, notes, emails). Postgres's own text can still quote a value
    it rejects (a failed cast, a duplicate key): that residual is noted in docs/hardening.md."""
    engine = make_engine(migrated_db.app)
    try:
        async with engine.connect() as c:
            with pytest.raises(DBAPIError) as exc:
                await c.execute(text("select length(:v) / 0"), {"v": "secret-question-text"})
    finally:
        await engine.dispose()
    assert "secret-question-text" not in str(exc.value)
    assert "parameters hidden" in str(exc.value)
