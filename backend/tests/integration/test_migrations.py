"""Every migration since M10 must downgrade and upgrade cleanly (roadmap M14 asks for this for
all of them; M10's migrations are checked from the start)."""

from alembic import command
from alembic.config import Config

from tests.conftest import BACKEND, DbUrls

FIRST_CHECKED = "0012"  # the revision before M10's first migration


def test_m10_migrations_round_trip(migrated_db: DbUrls) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    command.downgrade(cfg, FIRST_CHECKED)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, FIRST_CHECKED)  # twice: a downgrade must not depend on leftovers
    command.upgrade(cfg, "head")
