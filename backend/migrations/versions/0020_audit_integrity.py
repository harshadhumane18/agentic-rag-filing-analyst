"""M10 review fixes: keys and audit rows can't be forged through the app role.

- The app role loses INSERT on api_keys: keys are minted only by auth.create_api_key, which
  checks the caller is a team admin and gives the key its own service user (a direct insert could
  point a key at a human admin).
- auth.audit no longer trusts the tenant and actor it is given: they come from the caller's
  session context (app.tenant_id / app.user_id). Without a context only anonymous sign-in events
  (failed or locked sign-ins, which have no team yet) can be written, with no tenant or actor.

Revision ID: 0020
"""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

UP = """
REVOKE INSERT ON api_keys FROM fa_app;

CREATE OR REPLACE FUNCTION auth.audit(
    p_tenant uuid, p_actor uuid, p_action text, p_target text, p_ip text, p_detail jsonb
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE v_tenant uuid := app_tenant_id(); v_actor uuid := app_user_id();
BEGIN
    IF v_tenant IS NULL THEN
        IF p_action NOT IN ('login.failure', 'login.locked') THEN
            RAISE EXCEPTION 'audit_needs_session' USING ERRCODE = '42501';
        END IF;
        v_actor := NULL;  -- an anonymous attempt: whoever it claims to be is unproven
    END IF;
    INSERT INTO public.audit_events (tenant_id, actor_user_id, action, target, ip, detail)
    VALUES (v_tenant, v_actor, p_action, p_target, p_ip, coalesce(p_detail, '{}'::jsonb));
END $$;
"""

DOWN = """
GRANT INSERT ON api_keys TO fa_app;
CREATE OR REPLACE FUNCTION auth.audit(
    p_tenant uuid, p_actor uuid, p_action text, p_target text, p_ip text, p_detail jsonb
) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    INSERT INTO public.audit_events (tenant_id, actor_user_id, action, target, ip, detail)
    VALUES (p_tenant, p_actor, p_action, p_target, p_ip, coalesce(p_detail, '{}'::jsonb));
$$;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
