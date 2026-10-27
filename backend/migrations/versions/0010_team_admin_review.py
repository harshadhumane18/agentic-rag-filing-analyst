"""Team admin and human review (M5).

Membership writes go through definer functions: the app role only reads memberships, and adding
someone means finding a user outside the team, which RLS rightly hides. Each function checks
that the caller (app.tenant_id / app.user_id) is an admin of that team, and refuses to remove or
demote the team's last admin. Human spot-check labels gain a note and can be revised.

Revision ID: 0010
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

SQL = """
ALTER TABLE human_labels ADD COLUMN note text CHECK (length(note) <= 1000);
GRANT UPDATE (label, labeler, note, created_at) ON human_labels TO fa_app;

CREATE FUNCTION auth.require_team_admin() RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE v_tenant uuid := app_tenant_id();
BEGIN
    IF v_tenant IS NULL OR NOT EXISTS (
        SELECT 1 FROM public.memberships
        WHERE tenant_id = v_tenant AND user_id = app_user_id() AND role = 'admin'
    ) THEN
        RAISE EXCEPTION 'not_team_admin' USING ERRCODE = '42501';
    END IF;
    RETURN v_tenant;
END $$;

CREATE FUNCTION auth.guard_last_admin(p_tenant uuid, p_user uuid) RETURNS void
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.memberships
               WHERE tenant_id = p_tenant AND user_id = p_user AND role = 'admin')
       AND (SELECT count(*) FROM public.memberships
            WHERE tenant_id = p_tenant AND role = 'admin') <= 1 THEN
        RAISE EXCEPTION 'last_admin' USING ERRCODE = 'P0001';
    END IF;
END $$;

CREATE FUNCTION auth.add_member(p_email citext, p_role text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE v_tenant uuid := auth.require_team_admin(); v_user uuid;
BEGIN
    SELECT id INTO v_user FROM public.users WHERE email = p_email;
    IF v_user IS NULL THEN
        RAISE EXCEPTION 'user_not_found' USING ERRCODE = 'P0002';
    END IF;
    INSERT INTO public.memberships (user_id, tenant_id, role) VALUES (v_user, v_tenant, p_role)
    ON CONFLICT (user_id, tenant_id) DO UPDATE SET role = excluded.role;
    RETURN v_user;
END $$;

CREATE FUNCTION auth.set_member_role(p_user uuid, p_role text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE v_tenant uuid := auth.require_team_admin();
BEGIN
    IF p_role <> 'admin' THEN
        PERFORM auth.guard_last_admin(v_tenant, p_user);
    END IF;
    UPDATE public.memberships SET role = p_role WHERE tenant_id = v_tenant AND user_id = p_user;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'not_a_member' USING ERRCODE = 'P0002';
    END IF;
END $$;

CREATE FUNCTION auth.remove_member(p_user uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE v_tenant uuid := auth.require_team_admin();
BEGIN
    PERFORM auth.guard_last_admin(v_tenant, p_user);
    DELETE FROM public.memberships WHERE tenant_id = v_tenant AND user_id = p_user;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'not_a_member' USING ERRCODE = 'P0002';
    END IF;
END $$;
"""
FUNCTIONS = (
    "auth.require_team_admin()",
    "auth.guard_last_admin(uuid, uuid)",
    "auth.add_member(citext, text)",
    "auth.set_member_role(uuid, text)",
    "auth.remove_member(uuid)",
)


def upgrade() -> None:
    op.execute(SQL)
    for fn in FUNCTIONS:
        op.execute(f"REVOKE EXECUTE ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO fa_app")


def downgrade() -> None:
    for fn in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION {fn}")
    op.execute("REVOKE UPDATE (label, labeler, note, created_at) ON human_labels FROM fa_app")
    op.execute("ALTER TABLE human_labels DROP COLUMN note")
