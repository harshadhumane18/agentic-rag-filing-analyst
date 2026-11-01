"""Agent operations CLI.

replay --run-id ID     re-run a recorded run from its LLM responses; exit 1 if it diverges
"""

import argparse
import asyncio
import json
import sys
from typing import Any
from uuid import UUID

from sqlalchemy import text

from filing_analyst.agent.factory import build_agent_deps
from filing_analyst.agent.replay import ReplayMissError, replay_run
from filing_analyst.auth.principal import Principal, Role
from filing_analyst.config import get_settings
from filing_analyst.db.engine import make_engine, make_sessionmaker


class _NoLiveLlm:
    async def chat(self, req: Any, **kw: Any) -> Any:
        raise RuntimeError("replay must not call a live LLM")


async def replay(run_id: UUID) -> int:
    s = get_settings()
    if s.db_owner_url is None:
        sys.exit("FA_DB_OWNER_URL is required to find the run's owner")
    owner, app = (
        make_engine(s.db_owner_url.get_secret_value()),
        make_engine(s.db_app_url.get_secret_value()),
    )
    try:
        async with owner.connect() as c:
            row = (
                await c.execute(
                    text("select tenant_id, user_id from agent_runs where id = :r"), {"r": run_id}
                )
            ).first()
        if row is None:
            sys.exit(f"no run {run_id}")
        principal = Principal(row.user_id, row.tenant_id, Role.ANALYST, "session")
        sm = make_sessionmaker(app)
        deps = build_agent_deps(s, sm, _NoLiveLlm(), sec=None)
        try:
            stored, replayed = await replay_run(deps, sm, principal, run_id)
        except ReplayMissError as exc:
            print(f"DIVERGED: {exc}")
            return 1
    finally:
        await owner.dispose()
        await app.dispose()
    same = stored == replayed
    print("identical" if same else "DIFFERENT")
    if not same:
        print(json.dumps({"stored": stored, "replayed": replayed}, indent=1, default=str))
    return 0 if same else 1


def main() -> None:
    parser = argparse.ArgumentParser(prog="filing_analyst.scripts.agent")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("replay")
    r.add_argument("--run-id", type=UUID, required=True)
    args = parser.parse_args()
    sys.exit(asyncio.run(replay(args.run_id)))


if __name__ == "__main__":
    main()
