-- module: core
-- ADR 0300. Kỹ năng chat giữ workflow NULL. Không chuyển hay đổi nội dung các bản cũ.
ALTER TABLE core.ai_skills ADD COLUMN workflow jsonb;
CREATE TABLE core.skill_previews (
    tenant_id uuid NOT NULL DEFAULT core.tenant() REFERENCES core.tenants(id) ON DELETE CASCADE,
    owner_id uuid NOT NULL DEFAULT core.me() REFERENCES core.users(id) ON DELETE CASCADE,
    key text NOT NULL,
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    baseline text NOT NULL,
    proposal jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, owner_id, key),
    UNIQUE (tenant_id, id)
);
ALTER TABLE core.skill_previews ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.skill_previews FORCE ROW LEVEL SECURITY;
CREATE POLICY p_own ON core.skill_previews
    USING (tenant_id = (SELECT core.tenant()) AND owner_id = (SELECT core.me()) AND (SELECT core.link_ref()) IS NULL)
    WITH CHECK (tenant_id = (SELECT core.tenant()) AND owner_id = (SELECT core.me()) AND (SELECT core.link_ref()) IS NULL);
GRANT SELECT, INSERT, UPDATE, DELETE ON core.skill_previews TO barista_app;
