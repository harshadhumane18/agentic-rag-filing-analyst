"""Idempotent demo world: two fictional teams, five users (one in both teams).

Usage: python -m filing_analyst.scripts.seed   (reads FA_DB_OWNER_URL, SEED_DEMO_PASSWORD)
"""

import asyncio
import os
import sys
from dataclasses import dataclass

from sqlalchemy import text

from filing_analyst.auth.passwords import hash_password
from filing_analyst.db.engine import make_engine

TEAMS = {"northwind": "Northwind Capital", "contoso": "Contoso Research"}
USERS: dict[str, list[tuple[str, str]]] = {
    "ada@northwind.test": [("northwind", "admin")],
    "alan@northwind.test": [("northwind", "analyst")],
    "grace@contoso.test": [("contoso", "admin")],
    "linus@contoso.test": [("contoso", "analyst")],
    "mo@multi.test": [("northwind", "analyst"), ("contoso", "analyst")],
}
MIN_PASSWORD_LEN = 8


@dataclass(frozen=True)
class SeedResult:
    tenants: int
    users: int
    memberships: int


async def seed(owner_url: str, demo_password: str) -> SeedResult:
    if len(demo_password) < MIN_PASSWORD_LEN:
        raise ValueError(f"demo password must be at least {MIN_PASSWORD_LEN} characters")
    engine = make_engine(owner_url)
    try:
        async with engine.begin() as c:
            tenant_ids = {}
            for slug, name in TEAMS.items():
                await c.execute(
                    text(
                        "insert into tenants (slug, name) values (:s, :n) "
                        "on conflict (slug) do nothing"
                    ),
                    {"s": slug, "n": name},
                )
                tenant_ids[slug] = (
                    await c.execute(text("select id from tenants where slug = :s"), {"s": slug})
                ).scalar_one()
            memberships = 0
            for email, teams in USERS.items():
                exists = (
                    await c.execute(text("select id from users where email = :e"), {"e": email})
                ).scalar()
                if exists is None:
                    exists = (
                        await c.execute(
                            text(
                                "insert into users (email, password_hash, display_name) "
                                "values (:e, :h, :d) returning id"
                            ),
                            {
                                "e": email,
                                "h": hash_password(demo_password),
                                "d": email.split("@")[0],
                            },
                        )
                    ).scalar_one()
                for slug, role in teams:
                    await c.execute(
                        text(
                            "insert into memberships (user_id, tenant_id, role) "
                            "values (:u, :t, :r) on conflict do nothing"
                        ),
                        {"u": exists, "t": tenant_ids[slug], "r": role},
                    )
                    memberships += 1
        return SeedResult(tenants=len(TEAMS), users=len(USERS), memberships=memberships)
    finally:
        await engine.dispose()


def main() -> None:
    url, password = os.environ.get("FA_DB_OWNER_URL", ""), os.environ.get("SEED_DEMO_PASSWORD", "")
    if not url or len(password) < MIN_PASSWORD_LEN:
        sys.exit(
            f"FA_DB_OWNER_URL and SEED_DEMO_PASSWORD (>= {MIN_PASSWORD_LEN} chars) are required"
        )
    res = asyncio.run(seed(url, password))
    print(f"seeded: {res.tenants} tenants, {res.users} users, {res.memberships} memberships")


if __name__ == "__main__":
    main()
