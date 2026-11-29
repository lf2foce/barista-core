-- module: apps
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA apps;
GRANT USAGE ON SCHEMA apps TO barista_app;

-- ── apps.items ─────────────────────────────────────────────────────────────
CREATE TABLE apps.items (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    owner_id uuid DEFAULT core.me() NOT NULL,
    title text NOT NULL,
    icon text DEFAULT 'square.grid.2x2'::text NOT NULL,
    tint text DEFAULT ''::text NOT NULL,
    spec jsonb NOT NULL,
    version integer DEFAULT 1 NOT NULL,
    via text DEFAULT 'human'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    published boolean DEFAULT false NOT NULL,
    published_by uuid,
    published_at timestamp with time zone,
    unpublished_at timestamp with time zone,
    removed_at timestamp with time zone,
    CONSTRAINT items_title_check CHECK (((btrim(title) <> ''::text) AND (length(title) <= 80))),
    CONSTRAINT items_version_check CHECK ((version > 0))
);

ALTER TABLE apps.items FORCE ROW LEVEL SECURITY;
ALTER TABLE apps.items ADD CONSTRAINT items_pkey PRIMARY KEY (id);
ALTER TABLE apps.items ADD CONSTRAINT items_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE apps.items ADD CONSTRAINT items_via_check CHECK ((via = ANY (ARRAY['human'::text, 'agent'::text, 'app'::text]))) NOT VALID;
CREATE INDEX idx_apps_owner ON apps.items USING btree (tenant_id, owner_id);
CREATE INDEX idx_apps_published ON apps.items USING btree (tenant_id) WHERE (published OR (unpublished_at IS NOT NULL));
ALTER TABLE apps.items ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_own ON apps.items USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (owner_id = ( SELECT core.me() AS me)))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (owner_id = ( SELECT core.me() AS me))));
CREATE POLICY p_shared_read ON apps.items FOR SELECT USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (published OR (unpublished_at IS NOT NULL))));
ALTER TABLE apps.items ADD CONSTRAINT items_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES core.users(id) ON DELETE CASCADE;
ALTER TABLE apps.items ADD CONSTRAINT items_published_by_fkey FOREIGN KEY (published_by) REFERENCES core.users(id);
ALTER TABLE apps.items ADD CONSTRAINT items_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE apps.items TO barista_app;

-- ── apps.versions ──────────────────────────────────────────────────────────
CREATE TABLE apps.versions (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    app_id uuid NOT NULL,
    version integer NOT NULL,
    title text NOT NULL,
    spec jsonb NOT NULL,
    via text NOT NULL,
    trace text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE apps.versions FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE apps.versions IS 'parent=apps.items';
ALTER TABLE apps.versions ADD CONSTRAINT versions_pkey PRIMARY KEY (app_id, version);
ALTER TABLE apps.versions ADD CONSTRAINT versions_via_check CHECK ((via = ANY (ARRAY['human'::text, 'agent'::text, 'app'::text]))) NOT VALID;
ALTER TABLE apps.versions ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_owner_delete ON apps.versions AS RESTRICTIVE FOR DELETE USING ((EXISTS ( SELECT 1
   FROM apps.items i
  WHERE ((i.id = versions.app_id) AND (i.owner_id = ( SELECT core.me() AS me))))));
CREATE POLICY p_owner_insert ON apps.versions AS RESTRICTIVE FOR INSERT WITH CHECK ((EXISTS ( SELECT 1
   FROM apps.items i
  WHERE ((i.id = versions.app_id) AND (i.owner_id = ( SELECT core.me() AS me))))));
CREATE POLICY p_scope ON apps.versions USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM apps.items p
  WHERE (p.id = versions.app_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM apps.items p
  WHERE (p.id = versions.app_id)))));
ALTER TABLE apps.versions ADD CONSTRAINT versions_app_id_fkey FOREIGN KEY (tenant_id, app_id) REFERENCES apps.items(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE apps.versions ADD CONSTRAINT versions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE ON TABLE apps.versions TO barista_app;
