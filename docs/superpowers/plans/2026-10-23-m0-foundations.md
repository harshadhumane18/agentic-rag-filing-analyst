# M0 Foundations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A one-command local stack (Postgres + migrations + API) with multi-team tenancy enforced by Postgres RLS, session and API-key auth, and a resilient OpenAI-compatible LLM client (routing policy, retries, circuit breaker, fallback, cache, cost accounting, GenAI tracing), all covered by tests and a CI workflow.

**Architecture:**
- **Backend:** a Python package `filing_analyst` under `backend/`: FastAPI app factory, async SQLAlchemy over psycopg 3, and Alembic migrations that create a non-superuser app role (`fa_app`). The app always connects as that role.
- **Tenant isolation:** per-transaction `set_config('app.tenant_id', …, true)` plus `FORCE ROW LEVEL SECURITY` policies. The few lookups that must happen before a tenant is known go through narrow `SECURITY DEFINER` functions in an `auth` schema.
- **LLM traffic:** every call goes through `LlmClient`, which picks providers by role and data class from `config/llm.yaml`.

**Tech Stack:**
- Python 3.12, `uv`, FastAPI, Pydantic v2 + pydantic-settings
- SQLAlchemy 2 (async) + psycopg 3, Alembic, PostgreSQL 16 + pgvector
- argon2-cffi, httpx, PyYAML, OpenTelemetry SDK + OTLP/HTTP exporter
- Tests: pytest + pytest-asyncio, testcontainers, respx
- Static checks: ruff, mypy
- Docker Compose, GitHub Actions

**Spec:** `docs/superpowers/specs/2026-10-23-agentic-rag-filing-analyst-design.md` (M0 row in §21; §3, §4, §6, §12, §14, §18, §19).

## Global Constraints

- Python **3.12**. Packages via **uv**; `backend/uv.lock` is committed. Install with `uv sync --frozen` in CI and Docker.
- Postgres image pinned to **`pgvector/pgvector:0.8.6-pg16`** everywhere: Compose, tests and CI.
- **Database roles:**
  - The app connects as **`fa_app`**: `NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE`. It never owns tables.
  - Migrations and seeding run as the owner role from `POSTGRES_USER`.
- Every tenant-scoped table has `ENABLE` + `FORCE ROW LEVEL SECURITY`. No context means **zero rows** (fail closed).
- Tenant context is set **only** with `set_config(name, value, true)` (transaction-local, bind parameters). Never with string-built `SET`.
- **Model ids never appear in Python code.** They live only in `backend/config/llm.yaml`.
- **Private data never goes to `gemini` or `openrouter`.** A request with data class `PRIVATE` may only go to providers with `allows_private: true`.
- **No secrets in the repo.** `.env` is gitignored. `.env.example` lists every variable with a safe placeholder.
- **$0:** no paid services. Nothing needs a GPU.
- **Env-var prefix:** `FA_` for app settings. Provider keys use their conventional names: `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`.
- **Error body shape** for every API error: `{"error": {"code": "<snake_case>", "message": "<human text>"}}`.
- **Out of scope for M0** (later milestones): streaming LLM calls (M4), the Langfuse Compose profile (M8), the `worker` and `web` services (M1/M5), LangGraph tables (M4), eval gates in CI (M2).

## Review Focus

1. **Pooled connections reused across requests.** Tenant A's context must not be visible to the next transaction on the same pooled connection. That transaction sees zero rows. Test: Task 5 `test_tenant_context_does_not_leak_across_transactions`.
2. **A user who belongs to two teams logs in.** Login must ask which team. The session is bound to exactly that team, and the other team's data is invisible with that session. Test: Task 6 `test_login_multi_team_requires_team_and_scopes_session`.
3. **Email case differs at login** (`Alice@Northwind.test` vs `alice@northwind.test`). Login succeeds. Test: Task 6 `test_login_email_is_case_insensitive`.
4. **A provider returns 429 with a `Retry-After` larger than the configured max wait.** The client must not sleep for minutes. It moves straight to the next provider. Test: Task 13 `test_retry_after_beyond_max_wait_falls_back_without_sleeping`.
5. **A provider returns HTTP 200 with a malformed body** (empty `choices`, tool-call arguments that aren't JSON, missing `usage`). Empty choices or bad JSON are a retryable `MALFORMED` error, and missing usage gives `usage=None`. Never an unhandled exception. Test: Task 9 `test_parse_malformed_responses`.

---

## File Structure

```
agentic-rag-filing-analyst/
├── Makefile                         # up/down/seed/test/lint/ci (Task 15)
├── docker-compose.yml               # db, migrate, api, ollama profile (Tasks 4, 15)
├── .env.example  .gitignore  .dockerignore
├── README.md                        # quickstart (Task 15)
├── docs/adr/
│   ├── 0001-pgvector-over-dedicated-vector-db.md   (Task 4)
│   ├── 0002-rls-first-tenancy.md                   (Task 5)
│   └── 0003-llm-routing-and-fallback.md            (Task 10)
├── .github/workflows/ci.yml         # (Task 16)
└── backend/
    ├── pyproject.toml  uv.lock  .python-version  Dockerfile  alembic.ini
    ├── config/llm.yaml              # providers, roles, prices (Task 9)
    ├── migrations/
    │   ├── env.py
    │   └── versions/
    │       ├── 0001_foundation.py   # extensions, fa_app role, helper fns (Task 4)
    │       ├── 0002_tenancy.py      # tenancy tables, RLS, auth.* fns (Task 5)
    │       └── 0003_llm.py          # llm_calls, llm_cache (Task 12)
    ├── src/filing_analyst/
    │   ├── __init__.py
    │   ├── config.py                # Settings (Task 1)
    │   ├── logging.py               # JSON logs (Task 2)
    │   ├── telemetry.py             # OTel setup (Task 3)
    │   ├── api/
    │   │   ├── app.py               # create_app (Task 2)
    │   │   ├── errors.py            # error model (Task 2)
    │   │   ├── middleware.py        # request id (Task 2)
    │   │   └── health.py            # live/ready (Tasks 2, 4)
    │   ├── db/
    │   │   ├── engine.py            # engines, sessionmakers (Task 4)
    │   │   ├── tenant.py            # tenant_session (Task 5)
    │   │   └── models.py            # ORM models (Tasks 5, 12)
    │   ├── auth/
    │   │   ├── passwords.py  tokens.py  principal.py  router.py  (Task 6)
    │   │   └── api_keys.py  api_keys_router.py                   (Task 7)
    │   ├── scripts/seed.py          # (Task 8)
    │   └── llm/
    │       ├── types.py  errors.py  config.py  provider.py   (Task 9)
    │       ├── routing.py                                    (Task 10)
    │       ├── resilience.py                                 (Task 11)
    │       ├── cache.py  accounting.py                       (Task 12)
    │       └── client.py                                     (Task 13)
    └── tests/
        ├── conftest.py              # pg container, migrated db, engines (Task 4)
        ├── factories.py             # make_tenant/make_user helpers (Task 5)
        ├── unit/  integration/  contract/
        └── fixtures/llm/<provider>/*.json   # recorded responses (Task 14)
```

---

### Task 1: Backend scaffold and typed settings

**Files:**
- Create: `backend/pyproject.toml`, `backend/.python-version`, `.gitignore`, `.env.example`, `backend/src/filing_analyst/__init__.py`, `backend/src/filing_analyst/config.py`
- Test: `backend/tests/unit/test_config.py`

**Interfaces:**
- Produces: `Settings` (pydantic-settings, `env_prefix="FA_"`, reads `.env`) and `get_settings() -> Settings` (cached with `lru_cache`).
- `Settings` fields:
  - `env: Literal["dev","test","prod"] = "dev"`
  - `db_owner_url: SecretStr` and `db_app_url: SecretStr`, both SQLAlchemy URLs `postgresql+psycopg://…`
  - `app_db_password: SecretStr`
  - `session_ttl_hours: int = 12`
  - `cookie_secure: bool = True`
  - `llm_config_path: Path = Path("config/llm.yaml")`
  - `llm_cache_enabled: bool = True`
  - `llm_max_retry_wait_s: float = 5.0`
  - `otel_exporter_otlp_endpoint: str | None = None`
  - `otel_service_name: str = "filing-analyst-api"`
  - `log_level: str = "INFO"`

- [ ] **Step 1: Create the scaffold.**
  - Runtime dependencies: `fastapi`, `uvicorn[standard]`, `pydantic>=2`, `pydantic-settings`, `sqlalchemy[asyncio]>=2`, `psycopg[binary]>=3.2`, `alembic`, `argon2-cffi`, `httpx`, `pyyaml`, `opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-http`, `opentelemetry-instrumentation-fastapi`.
  - Dev dependency group: `pytest`, `pytest-asyncio`, `testcontainers[postgres]`, `respx`, `ruff`, `mypy`, `types-PyYAML`.
  - Configure `[tool.pytest.ini_options]` with `asyncio_mode = "auto"`, `testpaths = ["tests"]`, `markers = ["live: hits real LLM providers"]` and `addopts = "-m 'not live'"`.
  - Configure ruff (line length 100; rules `E,F,I,B,UP,S,ASYNC`) and mypy (`strict = true` for `src/`).
  - `.gitignore`: `.env`, `.venv/`, `__pycache__/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `data/`.
  - Run `cd backend && uv sync`.

- [ ] **Step 2: Write the failing test.**

```python
def test_settings_load_from_env(monkeypatch):
    monkeypatch.setenv("FA_DB_OWNER_URL", "postgresql+psycopg://o:p@h/db")
    monkeypatch.setenv("FA_DB_APP_URL", "postgresql+psycopg://fa_app:x@h/db")
    monkeypatch.setenv("FA_APP_DB_PASSWORD", "x")
    s = Settings(_env_file=None)
    assert s.session_ttl_hours == 12 and s.cookie_secure is True
    assert "x@h" not in repr(s)          # secrets never printed

def test_settings_missing_db_url_fails(monkeypatch):
    monkeypatch.delenv("FA_DB_APP_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
```

- [ ] **Step 3: Run it.** `cd backend && uv run pytest tests/unit/test_config.py -v`. Expected: FAIL (`ImportError`).
- [ ] **Step 4: Implement `Settings` and `get_settings()`** in `config.py`. Write `.env.example` with every `FA_*` variable plus `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` and `SEED_DEMO_PASSWORD`, all as placeholders.
- [ ] **Step 5: Run it.** Expected: PASS. Also `uv run ruff check . && uv run mypy src` should be clean.
- [ ] **Step 6: Commit.** `git commit -m "chore: scaffold backend package with typed settings"`

---

### Task 2: App factory, error model, request ID, JSON logs, liveness

**Files:**
- Create: `api/app.py`, `api/errors.py`, `api/middleware.py`, `api/health.py`, `logging.py` (all under `backend/src/filing_analyst/`)
- Test: `backend/tests/unit/test_app.py`

**Interfaces:**
- Consumes: `Settings`.
- Produces:
  - `create_app(settings: Settings | None = None) -> FastAPI`
  - `ApiError(Exception)` with `(status: int, code: str, message: str)`, handled into the global error shape
  - `configure_logging(level: str) -> None`: JSON lines with keys `ts, level, logger, msg, request_id, trace_id, span_id`
  - `request_id_var: ContextVar[str | None]`
  - `GET /health/live` returns 200 `{"status":"ok"}`

- [ ] **Step 1: Write the failing tests.**

```python
async def test_live(client):
    r = await client.get("/health/live")
    assert r.status_code == 200 and r.json() == {"status": "ok"}

async def test_request_id_echoed_and_generated(client):
    r = await client.get("/health/live", headers={"X-Request-ID": "abc"})
    assert r.headers["X-Request-ID"] == "abc"
    assert len((await client.get("/health/live")).headers["X-Request-ID"]) >= 16

async def test_api_error_shape(client_with_failing_route):
    r = await client_with_failing_route.get("/boom")   # route raises ApiError(418, "teapot", "short and stout")
    assert r.status_code == 418
    assert r.json() == {"error": {"code": "teapot", "message": "short and stout"}}

async def test_unhandled_exception_is_500_without_leaking(client_with_crashing_route):
    r = await client_with_crashing_route.get("/crash")  # raises RuntimeError("secret detail")
    assert r.status_code == 500 and "secret detail" not in r.text
    assert r.json()["error"]["code"] == "internal_error"

async def test_validation_error_shape(client_with_typed_route):
    r = await client_with_typed_route.post("/typed", json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"
```

Fixtures use `httpx.AsyncClient(transport=ASGITransport(app))`. The test-only routes are added to the app inside the fixture.

- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement.** Request-ID middleware: use the incoming `X-Request-ID` if it's 1–128 chars of `[A-Za-z0-9._-]`, otherwise `uuid4().hex`. Exception handlers cover `ApiError`, `RequestValidationError` and a catch-all `Exception` (logged with traceback; response is generic).
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(api): app factory, error model, request id, json logging"`

---

### Task 3: OpenTelemetry wiring

**Files:**
- Create: `backend/src/filing_analyst/telemetry.py`
- Modify: `api/app.py` (call setup), `logging.py` (inject trace ids)
- Test: `backend/tests/unit/test_telemetry.py`

**Interfaces:**
- Produces:
  - `setup_telemetry(settings: Settings, *, exporter: SpanExporter | None = None) -> TracerProvider`. If `exporter` is given, use `SimpleSpanProcessor(exporter)` (tests). Else if `settings.otel_exporter_otlp_endpoint` is set, use `BatchSpanProcessor(OTLPSpanExporter(endpoint=…))`. Else no processor. The resource has `service.name = settings.otel_service_name`.
  - `get_tracer(name: str) -> Tracer`
  - `create_app` instruments FastAPI. Log records carry the current `trace_id`/`span_id` as hex, or `None`.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_request_creates_server_span():
    exp = InMemorySpanExporter()
    app = create_app(test_settings(), span_exporter=exp)
    async with client_for(app) as c:
        await c.get("/health/live")
    assert any(s.kind == SpanKind.SERVER for s in exp.get_finished_spans())

def test_log_line_has_trace_id(caplog_json):   # helper: captures formatted JSON lines
    with get_tracer("t").start_as_current_span("x"):
        logging.getLogger("t").info("hi")
    assert len(caplog_json[-1]["trace_id"]) == 32
```

- [ ] **Step 2: Run it.** Expected: FAIL. (`create_app` gains a keyword-only `span_exporter: SpanExporter | None = None` that is passed through.)
- [ ] **Step 3: Implement** as described.
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(observability): wire OpenTelemetry tracing and trace-aware logs"`

---

### Task 4: Database foundation (Compose `db`, Alembic, app role, engines, readiness)

**Files:**
- Create: `docker-compose.yml` (only the `db` service for now), `backend/alembic.ini`, `backend/migrations/env.py`, `backend/migrations/versions/0001_foundation.py`, `backend/src/filing_analyst/db/engine.py`, `backend/tests/conftest.py`, `docs/adr/0001-pgvector-over-dedicated-vector-db.md`
- Modify: `api/health.py` (readiness)
- Test: `backend/tests/integration/test_foundation.py`

**Interfaces:**
- Produces:
  - `make_engine(url: str) -> AsyncEngine` (`pool_pre_ping=True`)
  - `make_sessionmaker(engine) -> async_sessionmaker[AsyncSession]`
  - `create_app` stores the app engine and sessionmaker on `app.state`
  - `GET /health/ready`: 200 `{"status":"ok"}` if `SELECT 1` succeeds as `fa_app`, otherwise 503 with error code `db_unavailable`
- **Migration 0001:**
  - `CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS citext;`
  - Create role `fa_app` idempotently in a `DO` block with `format('… PASSWORD %L', …)`. The password is read from `FA_APP_DB_PASSWORD` via `os.environ` and must be non-empty.
  - Role attributes: `LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE`. Grant `USAGE ON SCHEMA public` to `fa_app`.
  - Helper functions `app_tenant_id()` and `app_user_id()`:

```sql
CREATE FUNCTION app_tenant_id() RETURNS uuid LANGUAGE sql STABLE AS
  $$ SELECT nullif(current_setting('app.tenant_id', true), '')::uuid $$;
-- app_user_id() identical over 'app.user_id'
```

- **Alembic `env.py`:** reads `FA_DB_OWNER_URL` and runs migrations with the sync psycopg URL.
- **Test fixtures in `tests/conftest.py`** (session scope):
  - `pg_container`: `PostgresContainer("pgvector/pgvector:0.8.6-pg16")`
  - `migrated_db` sets env and runs `alembic upgrade head`
  - `owner_engine`, `app_engine` (connects as `fa_app`), `app_sessionmaker`
  - Function scope: an autouse `clean_db` that truncates all non-Alembic tables as owner

- [ ] **Step 1: Write the failing tests.**

```python
async def test_extensions_installed(owner_engine):
    names = await scalars(owner_engine, "select extname from pg_extension")
    assert {"vector", "citext"} <= set(names)

async def test_app_role_is_unprivileged(owner_engine):
    row = await one(owner_engine, "select rolsuper, rolbypassrls, rolcreaterole, rolcreatedb from pg_roles where rolname='fa_app'")
    assert row == (False, False, False, False)

async def test_app_role_can_connect(app_engine):
    assert await scalar(app_engine, "select current_user") == "fa_app"

async def test_ready_ok_and_unavailable(app_with_db, app_with_bad_db_url):
    assert (await get(app_with_db, "/health/ready")).status_code == 200
    r = await get(app_with_bad_db_url, "/health/ready")
    assert r.status_code == 503 and r.json()["error"]["code"] == "db_unavailable"
```

- [ ] **Step 2: Run it.** `uv run pytest tests/integration/test_foundation.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** engine, migration, `env.py`, readiness and fixtures. Compose `db` service: image pinned, env from `.env`, volume `pgdata`, healthcheck `pg_isready`, port `${FA_DB_PORT:-5432}:5432`.
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Write ADR-0001** from spec §4 (pgvector rationale, retriever interface for swapability). Use the standard Context / Decision / Consequences sections.
- [ ] **Step 6: Commit.** `git commit -m "feat(db): postgres foundation, unprivileged app role, readiness probe"`

---

### Task 5: Tenancy schema, RLS and tenant sessions

**Files:**
- Create: `backend/migrations/versions/0002_tenancy.py`, `backend/src/filing_analyst/db/models.py`, `backend/src/filing_analyst/db/tenant.py`, `backend/tests/factories.py`, `docs/adr/0002-rls-first-tenancy.md`
- Test: `backend/tests/integration/test_rls.py`

**Interfaces:**
- **Tables** (UUID PKs with `gen_random_uuid()` default; `created_at timestamptz default now()`):
  - `tenants(id, slug citext unique, name)`
  - `users(id, email citext unique, password_hash text, display_name)`
  - `memberships(user_id → users, tenant_id → tenants, role text check (role in ('admin','analyst')), primary key (user_id, tenant_id))`
  - `sessions(id, token_hash bytea unique, user_id, tenant_id, expires_at timestamptz)`, with a foreign key on `(user_id, tenant_id)` to memberships
  - `api_keys(id, tenant_id, created_by → users, name, prefix text, key_hash bytea unique, revoked_at timestamptz null, last_used_at null)`
- **RLS** (`ENABLE` + `FORCE` on all five):

  | Table | Policy |
  |---|---|
  | `tenants` | `USING (id = app_tenant_id())` |
  | `users` | `USING (id = app_user_id() OR EXISTS (select 1 from memberships m where m.user_id = users.id and m.tenant_id = app_tenant_id()))` |
  | `memberships` | `USING (tenant_id = app_tenant_id() OR user_id = app_user_id()) WITH CHECK (tenant_id = app_tenant_id())` |
  | `sessions`, `api_keys` | `USING (tenant_id = app_tenant_id()) WITH CHECK (tenant_id = app_tenant_id())` |

- **Grants to `fa_app`** (explicit, minimal):
  - `SELECT` on `tenants`, `users`, `memberships`
  - `SELECT, INSERT, DELETE` on `sessions`
  - `SELECT, INSERT, UPDATE(revoked_at, last_used_at)` on `api_keys`
- **`auth` schema, `SECURITY DEFINER` functions** (owned by the owner role, `SET search_path = pg_catalog, public`, `REVOKE EXECUTE … FROM PUBLIC`, `GRANT EXECUTE … TO fa_app`):
  - `auth.login_lookup(p_email citext) RETURNS TABLE(user_id uuid, password_hash text)`
  - `auth.user_teams(p_user_id uuid) RETURNS TABLE(tenant_id uuid, slug citext, role text)`
  - `auth.resolve_session(p_token_hash bytea) RETURNS TABLE(user_id uuid, tenant_id uuid, role text)`. Returns only rows with `expires_at > now()`, joined to memberships for `role`.
  - `auth.resolve_api_key(p_key_hash bytea) RETURNS TABLE(api_key_id uuid, tenant_id uuid)`. Returns only rows with `revoked_at IS NULL`.
- **Produces:**
  - ORM models `Tenant`, `User`, `Membership`, `Session`, `ApiKey`
  - `tenant_session(sm: async_sessionmaker, *, tenant_id: UUID | None, user_id: UUID | None) -> AsyncContextManager[AsyncSession]`. It opens a transaction, runs `select set_config('app.tenant_id', :t, true), set_config('app.user_id', :u, true)` with `''` for `None`, commits on success and rolls back on exception.
  - `tests/factories.py`:
    - `make_tenant(owner_engine, slug) -> UUID`, `make_user(owner_engine, email, password_hash="x") -> UUID`, `add_member(owner_engine, user_id, tenant_id, role) -> None`
    - Fixture `two_tenants`: returns `(a, b)`, each a `TenantWorld(tenant_id, admin_id, admin_email)`.
    - Fixture `two_tenants_with_rows`: the same, plus one live session and one API key per tenant (inserted as owner).
    - Test helper `owner_col(table) -> str`: maps each table to the column identifying its owner (`tenants→id`, `users→id`, others `→tenant_id`).

- [ ] **Step 1: Write the failing tests.** They are table-driven across all five tables.

```python
@pytest.mark.parametrize("table", ["tenants", "memberships", "sessions", "api_keys", "users"])
async def test_tenant_a_cannot_see_tenant_b_rows(app_sessionmaker, two_tenants_with_rows, table):
    a, b = two_tenants_with_rows
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
        ids = {r for r in (await s.execute(text(f"select {owner_col(table)} from {table}"))).scalars()}
    assert b.tenant_id not in ids and b.admin_id not in ids

@pytest.mark.parametrize("table", ["tenants", "memberships", "sessions", "api_keys", "users"])
async def test_no_context_sees_zero_rows(app_sessionmaker, two_tenants_with_rows, table):
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        assert (await s.execute(text(f"select count(*) from {table}"))).scalar() == 0

async def test_cannot_insert_row_for_other_tenant(app_sessionmaker, two_tenants_with_rows):
    a, b = two_tenants_with_rows
    with pytest.raises(DBAPIError, match="row-level security"):
        async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
            await s.execute(insert_session_sql(user_id=b.admin_id, tenant_id=b.tenant_id))

async def test_tenant_context_does_not_leak_across_transactions(app_engine, two_tenants_with_rows):
    sm = make_sessionmaker(app_engine)   # app_engine created with pool_size=1 for this test
    a, _ = two_tenants_with_rows
    async with tenant_session(sm, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
        assert (await s.execute(text("select count(*) from tenants"))).scalar() == 1
    async with sm() as s2:   # same pooled connection, no context
        assert (await s2.execute(text("select count(*) from tenants"))).scalar() == 0

async def test_app_role_cannot_write_tenants_or_users(app_sessionmaker, two_tenants_with_rows):
    a, _ = two_tenants_with_rows
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
            await s.execute(text("update tenants set name='x'"))

async def test_definer_functions_expose_minimum(app_sessionmaker, two_tenants_with_rows):
    a, _ = two_tenants_with_rows
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        rows = (await s.execute(text("select * from auth.login_lookup(:e)"), {"e": a.admin_email.upper()})).all()
    assert len(rows) == 1 and set(rows[0]._fields) == {"user_id", "password_hash"}

async def test_resolve_session_ignores_expired(...):  # expired session row → zero rows
async def test_resolve_api_key_ignores_revoked(...):  # revoked key → zero rows
```

- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement** the migration, models, `tenant_session` and factories.
- [ ] **Step 4: Run it.** `uv run pytest tests/integration/test_rls.py -v`. Expected: all PASS.
- [ ] **Step 5: Write ADR-0002.** Cover:
  - RLS-first from M0, and why not filtering in the app only
  - fail-closed context
  - `set_config(..., true)` versus `SET`
  - definer functions as the only path before context exists, and why each one exists
  - grants are minimal
  - SameSite=Lax cookie note, forward-referencing Task 6
- [ ] **Step 6: Commit.** `git commit -m "feat(tenancy): tenancy schema with forced RLS and transaction-scoped context"`

---

### Task 6: Password login, server-side sessions, principal, role guard

**Files:**
- Create: `auth/passwords.py`, `auth/tokens.py`, `auth/principal.py`, `auth/router.py`
- Modify: `api/app.py` (include router under `/api/v1/auth`)
- Test: `backend/tests/integration/test_auth.py`, `backend/tests/unit/test_passwords.py`

**Interfaces:**
- **Produces:**
  - `hash_password(pw: str) -> str` and `verify_password(hash: str, pw: str) -> bool` (argon2id, `argon2-cffi` defaults); `DUMMY_HASH: str` for unknown emails
  - `new_token() -> str` (`secrets.token_urlsafe(32)`) and `token_hash(token: str) -> bytes` (sha256)
  - `Role(StrEnum)`: `ADMIN="admin"`, `ANALYST="analyst"`
  - `Principal(frozen dataclass)`: `user_id: UUID`, `tenant_id: UUID`, `role: Role`, `via: Literal["session","api_key"]`
  - `get_principal` (FastAPI dependency): cookie `fa_session` → `auth.resolve_session`; 401 `not_authenticated` otherwise. API keys are added in Task 7.
  - `require_role(role: Role)` dependency factory: 403 `forbidden`
  - `principal_session(request, principal) -> AsyncContextManager[AsyncSession]`, i.e. `tenant_session` bound to the principal
- **Endpoints:**
  - `POST /api/v1/auth/login` with body `{"email": str, "password": str, "team": str | None}`:
    - Success: 200 with `{"user_id", "team": {"id","slug"}, "role"}` and a `Set-Cookie: fa_session=…; HttpOnly; SameSite=Lax; Path=/; Max-Age=<ttl>` (+ `Secure` when `settings.cookie_secure`)
    - Wrong email or password: 401 `invalid_credentials`, same message in both cases
    - Several teams and `team` missing: 400 `team_required` with `"teams": [slugs]`
    - `team` not one of the user's: 403 `forbidden`
  - `POST /api/v1/auth/logout`: deletes the session row, clears the cookie, returns 204
  - `GET /api/v1/auth/me`: `{"user_id","email","team":{"id","slug"},"role"}`

- [ ] **Step 1: Write the failing tests.**

```python
async def test_login_success_sets_hardened_cookie(api, seeded_single_team_user):
    r = await api.post("/api/v1/auth/login", json={"email": U.email, "password": U.password})
    assert r.status_code == 200
    c = r.headers["set-cookie"].lower()
    assert "fa_session=" in c and "httponly" in c and "samesite=lax" in c

async def test_login_wrong_password_and_unknown_email_identical(api, seeded_single_team_user):
    r1 = await api.post(LOGIN, json={"email": U.email, "password": "nope"})
    r2 = await api.post(LOGIN, json={"email": "ghost@x.test", "password": "nope"})
    assert r1.status_code == r2.status_code == 401 and r1.json() == r2.json()

async def test_login_email_is_case_insensitive(api, seeded_single_team_user):
    r = await api.post(LOGIN, json={"email": U.email.upper(), "password": U.password})
    assert r.status_code == 200

async def test_login_multi_team_requires_team_and_scopes_session(api, multi_team_user):
    r = await api.post(LOGIN, json={"email": M.email, "password": M.password})
    assert r.status_code == 400 and r.json()["error"]["code"] == "team_required"
    r = await api.post(LOGIN, json={"email": M.email, "password": M.password, "team": "northwind"})
    me = (await api.get("/api/v1/auth/me")).json()
    assert me["team"]["slug"] == "northwind"
    # with this session, the other team's tenant row is invisible
    assert await visible_tenant_slugs(api) == {"northwind"}

async def test_me_requires_auth(api):
    assert (await api.get("/api/v1/auth/me")).status_code == 401

async def test_logout_invalidates_session(api, logged_in):
    assert (await api.post("/api/v1/auth/logout")).status_code == 204
    assert (await api.get("/api/v1/auth/me")).status_code == 401

async def test_expired_session_rejected(api, logged_in, expire_all_sessions):
    assert (await api.get("/api/v1/auth/me")).status_code == 401

async def test_require_role_admin_forbids_analyst(api_with_admin_probe_route, analyst_logged_in):
    assert (await api_with_admin_probe_route.get("/probe/admin")).json()["error"]["code"] == "forbidden"
```

`visible_tenant_slugs` is a test-only route that runs `select slug from tenants` inside `principal_session`.

- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Login: `auth.login_lookup`, then `verify_password` (against `DUMMY_HASH` when the email is unknown), then `auth.user_teams` inside a context with only `user_id` set, then insert the session inside the chosen tenant context.
  - `get_principal`: no-context transaction calling `auth.resolve_session`.
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(auth): password login with server-side sessions and role guard"`

---

### Task 7: Team API keys (admin-managed) and bearer auth

**Files:**
- Create: `auth/api_keys.py`, `auth/api_keys_router.py`
- Modify: `auth/principal.py` (accept `Authorization: Bearer`), `api/app.py`
- Test: `backend/tests/integration/test_api_keys.py`

**Interfaces:**
- **Produces:**
  - `generate_api_key() -> tuple[str, str]`, returning `(full_key, prefix)`. Format: `fa_<8 lowercase alnum prefix>_<token_urlsafe(32)>`.
  - The stored `key_hash = sha256(full_key)`.
- **Endpoints** (admin only, via `require_role(Role.ADMIN)`):
  - `POST /api/v1/api-keys` with `{"name": str}`: 201 `{"id","name","prefix","key"}`. **`key` is returned only here.**
  - `GET /api/v1/api-keys`: list of `{"id","name","prefix","created_at","last_used_at","revoked"}`, never the hash
  - `DELETE /api/v1/api-keys/{id}`: sets `revoked_at`, returns 204
- **Principal from an API key:**
  - `get_principal` checks the cookie first, then `Bearer` via `auth.resolve_api_key`.
  - A key-based principal gets `role=ANALYST`, `via="api_key"` and `user_id = created_by`. An API key never gets admin rights.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_admin_creates_key_and_uses_it(api, admin_logged_in):
    k = (await api.post("/api/v1/api-keys", json={"name": "mcp"})).json()
    assert k["key"].startswith("fa_") and k["prefix"] in k["key"]
    anon = fresh_client()
    r = await anon.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {k['key']}"})
    assert r.status_code == 200 and r.json()["role"] == "analyst"

async def test_list_never_returns_secret(api, admin_logged_in, one_key):
    body = (await api.get("/api/v1/api-keys")).text
    assert one_key.full not in body and "hash" not in body

async def test_revoked_key_rejected(api, admin_logged_in, one_key): ...   # → 401
async def test_analyst_cannot_manage_keys(api, analyst_logged_in): ...    # POST → 403 forbidden
async def test_key_of_team_b_cannot_see_team_a(api, keys_for_both_teams): ...  # /me shows own team only
async def test_malformed_bearer_is_401_not_500(api): ...                   # "Bearer garbage" → 401
```

- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(auth): admin-managed team API keys with bearer auth"`

---

### Task 8: Idempotent demo seed

**Files:**
- Create: `backend/src/filing_analyst/scripts/seed.py`
- Test: `backend/tests/integration/test_seed.py`

**Interfaces:**
- **Produces:** `async def seed(owner_url: str, demo_password: str) -> SeedResult`, plus CLI `python -m filing_analyst.scripts.seed`, which reads `FA_DB_OWNER_URL` and `SEED_DEMO_PASSWORD`. The seed:
  - Teams: `northwind` ("Northwind Capital") and `contoso` ("Contoso Research"). These are fictional names.
  - Users:
    - `ada@northwind.test` (northwind admin)
    - `alan@northwind.test` (northwind analyst)
    - `grace@contoso.test` (contoso admin)
    - `linus@contoso.test` (contoso analyst)
    - `mo@multi.test` (analyst in both teams)
  - All use the same `demo_password`.
- **Idempotent:** an upsert on `slug`/`email`/`(user_id, tenant_id)`. Re-running changes nothing and doesn't rehash passwords that already exist.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_seed_creates_expected_world(owner_engine, db_urls):
    res = await seed(db_urls.owner, "pw-123456")
    assert (res.tenants, res.users, res.memberships) == (2, 5, 6)

async def test_seed_is_idempotent(owner_engine, db_urls):
    await seed(db_urls.owner, "pw-123456"); before = await snapshot(owner_engine)
    await seed(db_urls.owner, "pw-123456"); assert await snapshot(owner_engine) == before

async def test_seeded_user_can_log_in(api, seeded):  # ada logs in with pw-123456 → 200
```

- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement.** The CLI refuses to run if `SEED_DEMO_PASSWORD` is unset or shorter than 8 characters.
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(seed): idempotent demo teams and users"`

---

### Task 9: LLM types, config and the OpenAI-compatible provider adapter

**Files:**
- Create: `llm/types.py`, `llm/errors.py`, `llm/config.py`, `llm/provider.py`, `backend/config/llm.yaml`
- Test: `backend/tests/unit/llm/test_config.py`, `backend/tests/unit/llm/test_provider.py`

**Interfaces:**
- **`types.py`** (Pydantic models, frozen):
  - `DataClass(StrEnum)`: `PUBLIC`, `PRIVATE`
  - `Message(role: Literal["system","user","assistant","tool"], content: str | None = None, tool_calls: list[ToolCall] | None = None, tool_call_id: str | None = None)`
  - `ToolSpec(name: str, description: str, parameters: dict[str, Any])`
  - `ToolCall(id: str, name: str, arguments: dict[str, Any])`
  - `ChatRequest(messages: list[Message], tools: list[ToolSpec] | None = None, tool_choice: Literal["auto","none","required"] | None = None, response_format: Literal["json_object"] | None = None, temperature: float = 0.0, max_tokens: int | None = None)`
  - `Usage(input_tokens: int, output_tokens: int)`
  - `ChatResponse(content: str | None, tool_calls: list[ToolCall], finish_reason: str | None, usage: Usage | None, provider: str, model: str, latency_ms: int, cached: bool = False)`
- **`errors.py`:**
  - `ErrorKind(StrEnum)`: `RATE_LIMITED, SERVER, TIMEOUT, CONNECTION, AUTH, BAD_REQUEST, MALFORMED`
  - `ProviderError(Exception)` with `(provider: str, kind: ErrorKind, status: int | None = None, retry_after_s: float | None = None, detail: str = "")`
  - `RETRYABLE = {RATE_LIMITED, SERVER, TIMEOUT, CONNECTION, MALFORMED}`
  - `FALLBACK_ELIGIBLE = RETRYABLE | {AUTH}`
  - `NoAllowedProviderError(Exception)`
  - `AllProvidersFailedError(Exception)` with `attempts: list[tuple[str, str, ErrorKind]]`, each `(provider, model, kind)`
- **`config.py`:**
  - `ProviderConfig(name, base_url: str, api_key_env: str | None, allows_private: bool, timeout_s: float = 60, max_attempts: int = 2)`
  - `RouteConfig(provider: str, model: str)`
  - `Price(input_per_mtok: float, output_per_mtok: float)`
  - `LlmConfig(providers: dict[str, ProviderConfig], roles: dict[str, list[RouteConfig]], prices: dict[str, Price])`. Price keys are `"<provider>/<model>"`.
  - `load_llm_config(path: Path) -> LlmConfig`. It validates that every role route names a known provider, and that every role has at least one route.
  - `available_providers(cfg: LlmConfig, env: Mapping[str, str]) -> set[str]`: a provider is available if `api_key_env` is `None` or that env var is non-empty.
- **`provider.py`:** `OpenAICompatProvider(cfg: ProviderConfig, api_key: str | None, *, transport: httpx.AsyncBaseTransport | None = None)` with:
  - `async chat(model: str, req: ChatRequest) -> ChatResponse`: POST `{base_url}/chat/completions`
  - `@staticmethod parse_response(provider: str, model: str, body: dict[str, Any], latency_ms: int) -> ChatResponse`
- **Error classification:**

  | Response | Classified as |
  |---|---|
  | 429 | `RATE_LIMITED` (`retry_after_s` parsed from the `Retry-After` header: seconds, or an HTTP date) |
  | 5xx | `SERVER` |
  | 401 / 403 | `AUTH` |
  | other 4xx | `BAD_REQUEST` |
  | `httpx.TimeoutException` | `TIMEOUT` |
  | `httpx.TransportError` | `CONNECTION` |
  | empty `choices`, or tool `arguments` not a JSON object | `MALFORMED` |
  | missing `usage` | `usage=None` (not an error) |

- **`llm.yaml`:**
  - Providers:
    - `groq`: `https://api.groq.com/openai/v1`, `GROQ_API_KEY`, `allows_private: true`
    - `gemini`: `https://generativelanguage.googleapis.com/v1beta/openai`, `GEMINI_API_KEY`, `allows_private: false`
    - `openrouter`: `https://openrouter.ai/api/v1`, `OPENROUTER_API_KEY`, `allows_private: false`
    - `ollama`: `http://ollama:11434/v1`, `api_key_env: null`, `allows_private: true`
  - Roles: `reasoning`, `fast`, `judge`, `judge_secondary`, each with an ordered route list.
  - Model ids must be **checked against each provider's current model list at implementation time**, with a comment carrying the date checked.
  - Prices are "as-if-paid" list prices, with a comment that they're for reporting only.

- [ ] **Step 1: Write the failing tests.** These use `respx` and in-memory bodies.

```python
def test_config_rejects_unknown_provider(tmp_path): ...       # role → provider "nope" → ValueError
def test_available_providers_respects_env():
    assert available_providers(cfg, {"GROQ_API_KEY": "k"}) == {"groq", "ollama"}

def test_parse_tool_call_and_usage():
    r = OpenAICompatProvider.parse_response("groq", "m", BODY_TOOL_CALL, 12)
    assert r.tool_calls[0].name == "get_weather" and r.tool_calls[0].arguments == {"city": "Pune"}
    assert r.usage == Usage(input_tokens=50, output_tokens=12)

@pytest.mark.parametrize("body,expect", [
    ({"choices": []}, ErrorKind.MALFORMED),
    (tool_body(arguments="{not json"), ErrorKind.MALFORMED),
    (tool_body(arguments='"a string"'), ErrorKind.MALFORMED),
])
def test_parse_malformed_responses(body, expect):
    with pytest.raises(ProviderError) as e:
        OpenAICompatProvider.parse_response("p", "m", body, 1)
    assert e.value.kind == expect

def test_parse_missing_usage_is_none():
    assert OpenAICompatProvider.parse_response("p", "m", text_body("hi", usage=None), 1).usage is None

@pytest.mark.parametrize("status,headers,kind,retry_after", [
    (429, {"Retry-After": "7"}, ErrorKind.RATE_LIMITED, 7.0),
    (503, {}, ErrorKind.SERVER, None),
    (401, {}, ErrorKind.AUTH, None),
    (400, {}, ErrorKind.BAD_REQUEST, None),
])
async def test_http_errors_classified(respx_mock, status, headers, kind, retry_after): ...

async def test_timeout_classified(respx_mock): ...   # side_effect=httpx.ReadTimeout → TIMEOUT
async def test_request_body_shape(respx_mock):        # sends model, messages, tools as OpenAI "function" tools,
    ...                                               # response_format {"type":"json_object"} when set; Authorization Bearer
```

- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement.** Serialize tool calls in assistant messages back to OpenAI format, with `arguments` as a JSON string. `latency_ms` is measured around the HTTP call.
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(llm): OpenAI-compatible provider adapter with error classification"`

---

### Task 10: Routing policy (role + data class → ordered routes)

**Files:**
- Create: `llm/routing.py`, `docs/adr/0003-llm-routing-and-fallback.md`
- Test: `backend/tests/unit/llm/test_routing.py`

**Interfaces:**
- **Produces:** `resolve_routes(cfg: LlmConfig, role: str, data_class: DataClass, available: set[str]) -> list[RouteConfig]`. It returns the role's routes in config order, filtered to available providers. For `PRIVATE`, it also filters to providers with `allows_private`.
  - Unknown role: `KeyError`.
  - Empty result: `NoAllowedProviderError(role, data_class)`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_public_keeps_config_order():
    assert [r.provider for r in resolve_routes(CFG, "reasoning", DataClass.PUBLIC, ALL)] == ["groq", "gemini", "openrouter", "ollama"]

def test_private_never_routes_to_training_providers():
    for role in CFG.roles:
        provs = {r.provider for r in resolve_routes(CFG, role, DataClass.PRIVATE, ALL)}
        assert provs.isdisjoint({"gemini", "openrouter"})

def test_unavailable_providers_skipped():
    assert [r.provider for r in resolve_routes(CFG, "reasoning", DataClass.PUBLIC, {"gemini"})] == ["gemini"]

def test_private_with_only_disallowed_available_raises():
    with pytest.raises(NoAllowedProviderError):
        resolve_routes(CFG, "reasoning", DataClass.PRIVATE, {"gemini", "openrouter"})
```

- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Write ADR-0003.** Cover:
  - the OpenAI-compatible client and why
  - the data classification rule (spec §12)
  - Groq's data-use terms checked and cited, with the date
  - error classes and when fallback happens
  - circuit breaker is in-process (a per-process limitation)
  - private requests are never cached
  - the Project 2 hook is a `base_url` change only
- [ ] **Step 6: Commit.** `git commit -m "feat(llm): data-class-aware routing policy"`

---

### Task 11: Retry backoff and circuit breaker

**Files:**
- Create: `llm/resilience.py`
- Test: `backend/tests/unit/llm/test_resilience.py`

**Interfaces:**
- **Produces:**
  - `backoff_delay(attempt: int, *, base: float = 0.5, cap: float = 4.0, rand: Callable[[], float] = random.random) -> float`: full jitter, `rand() * min(cap, base * 2**attempt)`
  - `CircuitBreaker(failure_threshold: int = 5, cooldown_s: float = 60.0, clock: Callable[[], float] = time.monotonic)` with `allow() -> bool`, `record_success() -> None`, `record_failure() -> None` and property `state: Literal["closed","open","half_open"]`
  - **Behaviour:** after `failure_threshold` consecutive failures the breaker opens. After `cooldown_s` it becomes half-open and allows exactly one trial call. Success closes it; failure re-opens it.

- [ ] **Step 1: Write the failing tests.**

```python
def test_backoff_bounded_and_growing():
    assert backoff_delay(0, rand=lambda: 1.0) == 0.5
    assert backoff_delay(10, rand=lambda: 1.0) == 4.0
    assert backoff_delay(3, rand=lambda: 0.0) == 0.0

def test_breaker_opens_after_threshold_and_half_opens_after_cooldown():
    t = [0.0]; b = CircuitBreaker(failure_threshold=2, cooldown_s=10, clock=lambda: t[0])
    b.record_failure(); assert b.allow()
    b.record_failure(); assert b.state == "open" and not b.allow()
    t[0] = 10.0; assert b.allow() and b.state == "half_open"
    assert not b.allow()                       # only one trial while half-open
    b.record_success(); assert b.state == "closed"

def test_half_open_failure_reopens(): ...
def test_success_resets_consecutive_count(): ...  # fail, success, fail → still closed with threshold 2
```

- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(llm): jittered backoff and circuit breaker"`

---

### Task 12: LLM response cache and cost accounting

**Files:**
- Create: `backend/migrations/versions/0003_llm.py`, `llm/cache.py`, `llm/accounting.py`
- Modify: `db/models.py`
- Test: `backend/tests/integration/test_llm_store.py`, `backend/tests/unit/llm/test_accounting.py`

**Interfaces:**
- **Tables:**
  - `llm_cache(key text primary key, provider text, model text, response jsonb, created_at)`. **No RLS:** it only ever holds `PUBLIC` data (enforced in code and tested). `fa_app` gets `SELECT, INSERT`.
  - `llm_calls(id, request_id text, tenant_id uuid null, role text, provider text, model text, data_class text, status text check in ('ok','error','cache_hit'), error_kind text null, attempt int, input_tokens int null, output_tokens int null, latency_ms int, cost_usd numeric(12,6) null, created_at)`. **It holds no prompt or response content.**
    - RLS (`ENABLE` + `FORCE`): `USING (tenant_id IS NOT DISTINCT FROM app_tenant_id()) WITH CHECK (tenant_id IS NOT DISTINCT FROM app_tenant_id())`. System and eval calls (no context) see only `NULL`-tenant rows.
    - `fa_app` gets `SELECT, INSERT`.
- **Produces:**
  - `cache_key(provider: str, model: str, req: ChatRequest) -> str`: sha256 hex of canonical JSON (`sort_keys=True`, compact separators) of `{"p": provider, "m": model, "r": req.model_dump(mode="json")}`
  - `LlmCache(sm: async_sessionmaker)` with `async get(key) -> ChatResponse | None` and `async put(key, resp: ChatResponse) -> None` (upsert-ignore)
  - `cost_usd(prices: dict[str, Price], provider: str, model: str, usage: Usage | None) -> Decimal | None`. Returns `None` if there's no price or no usage.
  - `CallRecord` (dataclass) with the `llm_calls` columns
  - `CallRecorder(sm)` with `async record(rec: CallRecord) -> None`. It inserts inside `tenant_session(tenant_id=rec.tenant_id)`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_cache_key_stable_and_sensitive():
    a = ChatRequest(messages=[Message(role="user", content="x")], temperature=0)
    assert cache_key("groq", "m", a) == cache_key("groq", "m", a.model_copy())
    assert cache_key("groq", "m", a) != cache_key("groq", "m", a.model_copy(update={"temperature": 0.5}))
    assert cache_key("groq", "m", a) != cache_key("gemini", "m", a)

def test_cost_usd():
    assert cost_usd({"groq/m": Price(input_per_mtok=1.0, output_per_mtok=2.0)}, "groq", "m",
                    Usage(input_tokens=1_000_000, output_tokens=500_000)) == Decimal("2.000000")
    assert cost_usd({}, "groq", "m", Usage(input_tokens=1, output_tokens=1)) is None

async def test_cache_roundtrip(app_sessionmaker): ...   # put then get returns equal response with cached=True

async def test_call_records_are_tenant_scoped(app_sessionmaker, two_tenants):
    # record one call for A, one for B, one with tenant_id=None
    # A's context sees 1 (A's); no-context sees 1 (the NULL one)
```

- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement.** `get` returns the stored response with `cached=True`.
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(llm): public-only response cache and per-call cost accounting"`

---

### Task 13: `LlmClient`: fallback orchestration with GenAI spans

**Files:**
- Create: `llm/client.py`
- Test: `backend/tests/unit/llm/test_client.py` (uses fakes for cache and recorder, and respx for HTTP)

**Interfaces:**
- **Consumes:** Tasks 9–12. `get_tracer` from Task 3.
- **Produces:**

```python
class LlmClient:
    def __init__(self, cfg: LlmConfig, providers: Mapping[str, OpenAICompatProvider], *,
                 cache: LlmCache | None, recorder: CallRecorder | None,
                 max_retry_wait_s: float, cache_enabled: bool,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 clock: Callable[[], float] = time.monotonic) -> None: ...
    async def chat(self, req: ChatRequest, *, role: str, data_class: DataClass,
                   tenant_id: UUID | None = None, request_id: str | None = None) -> ChatResponse: ...

def build_llm_client(settings: Settings, sm: async_sessionmaker, *,
                     env: Mapping[str, str] = os.environ,
                     transport: httpx.AsyncBaseTransport | None = None) -> LlmClient: ...
```

- **Algorithm** (the plan fixes this; the tests pin it):
  1. `routes = resolve_routes(cfg, role, data_class, set(providers))`. This raises `NoAllowedProviderError`.
  2. For each route:
     - If the provider's breaker says no: record `status=error`, `error_kind=None`, and continue.
     - If `data_class is PUBLIC and cache_enabled and cache`: look up `cache_key(...)`. On a hit, record `cache_hit` and return the cached response.
     - Make up to `ProviderConfig.max_attempts` attempts: call the provider. On success: `breaker.record_success()`, record `ok` with tokens and cost, put the response in the cache if `PUBLIC`, and return.
     - On `ProviderError e`: `breaker.record_failure()` and record `error` with `e.kind`.
       - `BAD_REQUEST`: re-raise immediately (no fallback).
       - Not in `RETRYABLE` (i.e. `AUTH`): break to the next route.
       - Retryable: if this was the last attempt, break. Otherwise the wait is `e.retry_after_s` if set, else `backoff_delay(attempt)`. If the wait is greater than `max_retry_wait_s`, break without sleeping. Otherwise `await sleep(wait)`.
  3. If no route succeeded: raise `AllProvidersFailedError(attempts)`.
- **Tracing:** one span per provider attempt, named `f"chat {model}"`, with attributes:
  - `gen_ai.operation.name="chat"`, `gen_ai.system=<provider>`, `gen_ai.request.model=<model>`
  - `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` (when known)
  - `fa.data_class`, `fa.role`, `fa.cache_hit` (bool)
  - On error: `error.type=<ErrorKind>`
  - **No prompt or response content in spans.**

- [ ] **Step 1: Write the failing tests.**

```python
async def test_falls_back_when_first_provider_fails(respx_mock, client_groq_gemini):
    respx_mock.post(GROQ).mock(return_value=httpx.Response(503))
    respx_mock.post(GEMINI).mock(return_value=ok_body("hi"))
    r = await client_groq_gemini.chat(REQ, role="reasoning", data_class=DataClass.PUBLIC)
    assert r.provider == "gemini" and r.content == "hi"
    assert [c.status for c in recorder.calls] == ["error", "error", "ok"]   # groq ×2 attempts, then gemini

async def test_private_never_touches_gemini(respx_mock, client_groq_gemini):
    respx_mock.post(GROQ).mock(return_value=httpx.Response(503))
    gem = respx_mock.post(GEMINI).mock(return_value=ok_body("hi"))
    with pytest.raises(AllProvidersFailedError):
        await client_groq_gemini.chat(REQ, role="reasoning", data_class=DataClass.PRIVATE)
    assert gem.call_count == 0

async def test_retry_after_beyond_max_wait_falls_back_without_sleeping(respx_mock, make_client):
    sleeps = []
    c = make_client(max_retry_wait_s=5, sleep=lambda s: sleeps.append(s) or noop())
    respx_mock.post(GROQ).mock(return_value=httpx.Response(429, headers={"Retry-After": "120"}))
    respx_mock.post(GEMINI).mock(return_value=ok_body("hi"))
    assert (await c.chat(REQ, role="reasoning", data_class=DataClass.PUBLIC)).provider == "gemini"
    assert sleeps == []

async def test_bad_request_raises_without_fallback(...): ...       # 400 → ProviderError(kind=BAD_REQUEST), gemini not called
async def test_auth_error_falls_back_without_retry(...): ...       # 401 once on groq → gemini; groq called once
async def test_open_breaker_skips_provider(...): ...               # after threshold failures groq not called
async def test_public_cache_hit_skips_http(...): ...               # second identical PUBLIC call → cached=True, 1 HTTP call total
async def test_private_requests_never_cached(...): ...             # two identical PRIVATE calls → 2 HTTP calls, cache.put never called
async def test_all_fail_reports_attempts(...): ...                 # AllProvidersFailedError.attempts lists provider/model/kind in order
async def test_spans_have_genai_attributes_and_no_content(...):
    # InMemorySpanExporter: span name "chat <model>", gen_ai.system == "groq",
    # usage attrs set; no attribute value contains the prompt text
```

- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement** `LlmClient` and `build_llm_client`. The builder:
  - loads the config
  - computes `available_providers(cfg, env)`
  - builds a provider for each available one
  - logs a warning naming each unavailable provider; it never crashes at startup
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(llm): resilient LlmClient with fallback, cache, accounting and GenAI spans"`

---

### Task 14: Provider contract tests (recorded fixtures + live mode)

**Files:**
- Create: `backend/tests/contract/conftest.py`, `backend/tests/contract/test_provider_contract.py`, `backend/tests/fixtures/llm/<provider>/{tool_call,json_mode}.json`
- Modify: `Makefile` (`record-llm-fixtures` target; the Makefile is created here if Task 15 hasn't run yet)

**Interfaces:**
- **Contract scenarios** (fixed requests in `test_provider_contract.py`):
  - `tool_call`: system prompt plus "What is the weather in Pune? Use the tool.", with tool `get_weather(city: string)` and `tool_choice="required"`
  - `json_mode`: "Return a JSON object with key `answer` set to 4 for 2+2.", with `response_format="json_object"`
- **Offline mode (default, runs in CI):** for each `tests/fixtures/llm/<provider>/<scenario>.json`, `OpenAICompatProvider.parse_response` must give:
  - **tool_call:** exactly one call to `get_weather`, with `arguments["city"]` equal to `"pune"` case-insensitively
  - **json_mode:** `json.loads(content)["answer"] == 4`
  - **both:** usage is either `None` or has positive ints
- **Live mode:** `pytest -m live tests/contract`. For each provider whose key is set (`ollama` only if reachable), it makes the real call with the scenario's model from the `fast` role (or the first route naming that provider), asserts the same contract, and with `--record` writes the raw JSON body to the fixture path. Missing keys mean `pytest.skip` with the reason.
- **Fixture metadata:** each fixture file includes `"_recorded": {"provider", "model", "date"}`, which the parser ignores. **Only real recordings are committed.** There are no hand-written fixtures.

- [ ] **Step 1: Write the offline test**, parametrized over the fixture files on disk. If no fixtures exist, it fails with "no recorded fixtures; run `make record-llm-fixtures`".
- [ ] **Step 2: Write the live test and the `--record` option** in `tests/contract/conftest.py`.
- [ ] **Step 3: Owner action needed. Get API keys** (all free): Groq at console.groq.com, Gemini at aistudio.google.com, and OpenRouter (optional). Put them in `.env`. Then run `make record-llm-fixtures` (= `cd backend && uv run pytest -m live tests/contract --record`).
  - Expected: fixtures written for every provider that has a key, and the live assertions pass.
  - If a provider fails its contract (e.g. it ignores `json_object`), keep the failing recording out of the repo, note it in ADR-0003, and remove that provider from the affected roles in `llm.yaml`.
- [ ] **Step 4: Run offline.** `uv run pytest tests/contract -v`. Expected: PASS for each recorded provider.
- [ ] **Step 5: Commit.** `git commit -m "test(llm): provider contract tests with recorded fixtures"`

---

### Task 15: Containerized one-command stack

**Files:**
- Create: `backend/Dockerfile`, `.dockerignore`, `Makefile`, `README.md`
- Modify: `docker-compose.yml`, `.env.example`
- Test: `backend/tests/integration/test_app_wiring.py`, plus the manual verification steps below

**Interfaces:**
- **Dockerfile:**
  - Multi-stage: a builder with `uv sync --frozen --no-dev`, and a runtime on `python:3.12-slim` (pinned by digest or full patch tag).
  - Runtime runs as a non-root user `app`.
  - `HEALTHCHECK` calls `/health/live`.
  - Command: `uvicorn filing_analyst.api.app:create_app --factory --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 20`
- **Compose services:**
  - `db`: as in Task 4
  - `migrate`: same image, command `alembic upgrade head`, `depends_on: db (service_healthy)`, `restart: "no"`
  - `api`: `depends_on: migrate (service_completed_successfully)`, port `8000:8000`, healthcheck on `/health/ready`, `stop_grace_period: 30s`
  - `ollama` under `profiles: ["ollama"]`: image pinned, volume for models
- **Makefile targets:**
  - `up`: `docker compose up -d --build --wait`, then `docker compose run --rm migrate python -m filing_analyst.scripts.seed`
  - `down`, `logs`, `seed`
  - `test`: `cd backend && uv run pytest`
  - `lint`: `ruff check`, `ruff format --check`, `mypy src`
  - `ci`: `lint` + `test`
  - `record-llm-fixtures`
- **App wiring:** `create_app` builds an `LlmClient` with `build_llm_client` and stores it on `app.state.llm`. No endpoint uses it yet; M4 does.

- [ ] **Step 1: Write the failing test.** `test_app_wiring.py`: `create_app(settings)` against the test DB exposes an `app.state.llm` that is an `LlmClient`, and `/health/ready` returns 200.
- [ ] **Step 2: Run it.** Expected: FAIL. **Step 3: Implement the wiring.** **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Write the Dockerfile, Compose services, Makefile and README.** The README gets a quickstart (`cp .env.example .env`, fill keys, `make up`) and a status line saying M0 is done.
- [ ] **Step 6: Verify end to end.**
  - Run `cp .env.example .env` (fill placeholders), then `make up`. Expected: every service healthy and the seed reporting `2 tenants, 5 users`.
  - `curl -s localhost:8000/health/ready`: expected `{"status":"ok"}`.
  - `curl -s -c /tmp/c -H 'content-type: application/json' -d '{"email":"ada@northwind.test","password":"<SEED_DEMO_PASSWORD>"}' localhost:8000/api/v1/auth/login`: expected 200 with team `northwind`.
  - `curl -s -b /tmp/c localhost:8000/api/v1/auth/me`: expected role `admin`.
  - `docker compose exec api id -u`: expected a non-zero uid.
  - `docker compose stop api`: expected exit within 30s with no error in logs.
- [ ] **Step 7: Commit.** `git commit -m "feat(ops): containerized one-command stack with migrations and seed"`

---

### Task 16: CI workflow

**Files:**
- Create: `.github/workflows/ci.yml`

**Interfaces:**
- **Triggers:** `push` to `main` and `pull_request`.
- **Jobs:**
  1. **`backend`** (ubuntu-latest): `actions/checkout@v4`, `astral-sh/setup-uv@v5` (Python 3.12), `uv sync --frozen`, `ruff check`, `ruff format --check`, `mypy src`, `pytest` (the default `-m 'not live'`; testcontainers uses the runner's Docker).
  2. **`docker`**: `docker build backend`.
  3. **`secrets`**: `gitleaks/gitleaks-action@v2` with full-history checkout.
- **No API keys in CI.** Contract tests run offline against the committed fixtures.

- [ ] **Step 1: Write the workflow.**
- [ ] **Step 2: Verify locally.**
  - Run `make ci`. Expected: lint clean, all tests pass.
  - Run `docker run --rm -v "$PWD:/repo" zricethezav/gitleaks:latest detect --source /repo -v`. Expected: `no leaks found`.
  - **Note:** the workflow itself only runs once the owner pushes to a GitHub remote. That's an owner action, recorded in the README.
- [ ] **Step 3: Commit.** `git commit -m "ci: lint, type-check, tests, docker build and secret scan"`

---

## M0 exit checklist (from spec §21)

- [ ] `make up` starts `db`, `migrate` and `api`, all healthy, and seeds the demo world. Login works for a seeded user (Task 15, Step 6).
- [ ] The RLS suite passes: cross-tenant invisibility, fail-closed with no context, insert `WITH CHECK`, no leakage on pooled connections, minimal definer functions (Task 5).
- [ ] The LLM client falls back when a provider is forced to fail, and never routes `PRIVATE` data to `gemini` or `openrouter` (Task 13).
- [ ] `make ci` is green locally. Provider contract fixtures are recorded for every provider with a key (Task 14).
- [ ] ADR-0001, ADR-0002 and ADR-0003 are written.
- [ ] **Owner walkthrough** (spec §19): the tenancy and RLS design, the auth flow, and the LLM client's routing and fallback. Then M0 merges.
