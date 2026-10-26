# ADR-0002: RLS-first multi-team tenancy

**Status:** Accepted (2026-10-26)

## Context
- Teams upload private notes, keep conversations and memories, and manage API keys. A leak between teams is the worst failure this product can have.
- Filtering by `tenant_id` in application code alone means **one forgotten `WHERE` clause leaks data**. That covers retrieval, the agent's tools, MCP, memory, and any future code path.

## Decision
1. **Enforce isolation in Postgres with row-level security, from M0.** Every tenant-scoped table has `ENABLE` and `FORCE ROW LEVEL SECURITY` with a `tenant_isolation` policy. Application filters are defense in depth, never the only guard.
2. **The app connects as `fa_app`** (`NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE`, owns no tables). Migrations and seeding use the owner role.
3. **Context is transaction-scoped.**
   - `tenant_session()` runs `set_config('app.tenant_id', $1, true)` and the same for `app.user_id`, with bind parameters. We use `set_config` and never string-built `SET`, because `SET` can't take parameters.
   - The settings die at commit or rollback, so pooled connections can't carry one request's tenant into the next. This is tested.
4. **Fail closed.** With no context, `app_tenant_id()` is `NULL` and every policy matches nothing. This is tested on every table.
5. **Narrow `SECURITY DEFINER` functions** in schema `auth` are the only queries that run before a tenant is known. Each pins `search_path`, is revoked from `PUBLIC`, and returns the minimum columns:

   | Function | Why it exists |
   |---|---|
   | `login_lookup(email)` | Password check |
   | `user_teams(user_id)` | Team picker after a successful password check |
   | `resolve_session(token_hash)` | Cookie → principal; ignores expired sessions |
   | `resolve_api_key(key_hash)` | Bearer key → team; ignores revoked keys |

6. **Minimal grants.** `fa_app` can read `tenants`, `users` and `memberships`, but can't write them. It can insert and delete its team's `sessions`, insert `api_keys`, and update only `api_keys.revoked_at` and `last_used_at`.
7. **Sessions** are server-side and revocable. The cookie holds a random token; the database stores only its SHA-256. The cookie is `HttpOnly; SameSite=Lax` (plus `Secure` outside local http). SameSite=Lax blocks cross-site form posts carrying the cookie, which covers CSRF for our JSON API.

## Consequences
- **Positive:** a missing filter in app code returns nothing instead of another team's data. The leak suites (M6) attack a database-enforced boundary.
- **Negative:** every data access must go through `tenant_session`, and migrations must add a policy and grants for each new table. A test in each milestone checks new tenant-scoped tables for RLS.
- **Negative:** the definer functions are privileged code, so they're kept tiny and reviewed like auth code.
