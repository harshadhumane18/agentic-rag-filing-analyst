"""Audit log and invitations (M10 10.9).

audit_events: who did what (sign-ins, keys, members, deletes, approvals). Inserted only through
the definer function auth.audit (the app role has no INSERT), readable by the team's admins.
Failed sign-ins have no team, so tenant_id may be null; those rows are for operators only.

Both are written only by definer functions (they run as the owner, which bypasses RLS); the app
role can read them under RLS (admins of the team).

invitations: an admin no longer adds a person to the team silently. They create an invitation
for an email; the invitee opens a one-time link and confirms with their own password. The link's
token is stored only as a hash and expires after 7 days.

Revision ID: 0017
"""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE audit_events (
    id bigserial PRIMARY KEY,
    tenant_id uuid REFERENCES tenants(id) ON DELETE CASCADE,
    actor_user_id uuid REFERENCES users(id) ON DELETE SET NULL,
    action text NOT NULL CHECK (action ~ '^[a-z_]+\\.[a-z_]+$'),
    target text,
    ip text,
    detail jsonb NOT NULL DEFAULT '{}',
    at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_events_tenant_idx ON audit_events (tenant_id, at DESC);
ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_events FORCE ROW LEVEL SECURITY;
CREATE POLICY audit_admin_read ON audit_events FOR SELECT
    USING (tenant_id = app_tenant_id() AND auth.is_team_admin());
GRANT SELECT ON audit_events TO fa_app;

CREATE FUNCTION auth.audit(
    p_tenant uuid, p_actor uuid, p_action text, p_target text, p_ip text, p_detail jsonb
) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    INSERT INTO public.audit_events (tenant_id, actor_user_id, action, target, ip, detail)
    VALUES (p_tenant, p_actor, p_action, p_target, p_ip, coalesce(p_detail, '{}'::jsonb));
$$;

CREATE TABLE invitations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    email citext NOT NULL,
    role text NOT NULL CHECK (role IN ('admin', 'analyst')),
    token_hash bytea NOT NULL UNIQUE,
    invited_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '7 days',
    accepted_at timestamptz,
    revoked_at timestamptz
);
CREATE INDEX invitations_tenant_idx ON invitations (tenant_id, created_at DESC);
ALTER TABLE invitations ENABLE ROW LEVEL SECURITY;
ALTER TABLE invitations FORCE ROW LEVEL SECURITY;
CREATE POLICY invitations_admin ON invitations
    USING (tenant_id = app_tenant_id() AND auth.is_team_admin())
    WITH CHECK (tenant_id = app_tenant_id() AND auth.is_team_admin());
GRANT SELECT ON invitations TO fa_app;
GRANT UPDATE (revoked_at) ON invitations TO fa_app;

CREATE FUNCTION auth.invite_member(p_email citext, p_role text, p_token_hash bytea) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE v_tenant uuid := auth.require_team_admin(); v_id uuid;
BEGIN
    IF EXISTS (SELECT 1 FROM public.memberships m JOIN public.users u ON u.id = m.user_id
               WHERE m.tenant_id = v_tenant AND u.email = p_email) THEN
        RAISE EXCEPTION 'already_member' USING ERRCODE = 'P0003';
    END IF;
    UPDATE public.invitations SET revoked_at = now()  -- one live invitation per email
    WHERE tenant_id = v_tenant AND email = p_email AND accepted_at IS NULL AND revoked_at IS NULL;
    INSERT INTO public.invitations (tenant_id, email, role, token_hash, invited_by)
    VALUES (v_tenant, p_email, p_role, p_token_hash, app_user_id()) RETURNING id INTO v_id;
    RETURN v_id;
END $$;

-- The invitation behind a link: only for the invited person (checked by the caller with their
-- password), so it is looked up by token, never listed.
CREATE FUNCTION auth.invitation_by_token(p_token_hash bytea)
RETURNS TABLE (id uuid, tenant_id uuid, slug citext, email citext, role text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT i.id, i.tenant_id, t.slug, i.email, i.role FROM public.invitations i
    JOIN public.tenants t ON t.id = i.tenant_id
    WHERE i.token_hash = p_token_hash AND i.accepted_at IS NULL AND i.revoked_at IS NULL
      AND i.expires_at > now()
$$;

CREATE FUNCTION auth.accept_invitation(p_token_hash bytea, p_user uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE v_inv record;
BEGIN
    SELECT i.* INTO v_inv FROM public.invitations i JOIN public.users u ON u.email = i.email
    WHERE i.token_hash = p_token_hash AND u.id = p_user AND u.kind = 'human'
      AND i.accepted_at IS NULL AND i.revoked_at IS NULL AND i.expires_at > now()
    FOR UPDATE OF i;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'invitation_invalid' USING ERRCODE = 'P0002';
    END IF;
    INSERT INTO public.memberships (user_id, tenant_id, role)
    VALUES (p_user, v_inv.tenant_id, v_inv.role) ON CONFLICT (user_id, tenant_id) DO NOTHING;
    UPDATE public.invitations SET accepted_at = now() WHERE id = v_inv.id;
    RETURN v_inv.tenant_id;
END $$;

REVOKE EXECUTE ON FUNCTION auth.audit(uuid, uuid, text, text, text, jsonb),
    auth.invite_member(citext, text, bytea), auth.invitation_by_token(bytea),
    auth.accept_invitation(bytea, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth.audit(uuid, uuid, text, text, text, jsonb),
    auth.invite_member(citext, text, bytea), auth.invitation_by_token(bytea),
    auth.accept_invitation(bytea, uuid) TO fa_app;
-- the silent add is gone: joining a team takes the invitee's own password
REVOKE EXECUTE ON FUNCTION auth.add_member(citext, text) FROM fa_app;
"""

DOWN = """
GRANT EXECUTE ON FUNCTION auth.add_member(citext, text) TO fa_app;
DROP FUNCTION auth.accept_invitation(bytea, uuid);
DROP FUNCTION auth.invitation_by_token(bytea);
DROP FUNCTION auth.invite_member(citext, text, bytea);
DROP TABLE invitations;
DROP FUNCTION auth.audit(uuid, uuid, text, text, text, jsonb);
DROP TABLE audit_events;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
