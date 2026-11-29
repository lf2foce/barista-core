-- module: admin
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA admin;
GRANT USAGE ON SCHEMA admin TO barista_app;

-- ── admin.brand ────────────────────────────────────────────────────────────
CREATE TABLE admin.brand (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    primary_color text DEFAULT '1F4E79'::text NOT NULL,
    font text DEFAULT 'Arial'::text NOT NULL,
    footer text DEFAULT ''::text NOT NULL,
    logo_file_id uuid,
    logo_filename text DEFAULT ''::text NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT brand_font_check CHECK ((font = ANY (ARRAY['Arial'::text, 'Calibri'::text, 'Times New Roman'::text, 'Roboto'::text, 'Be Vietnam Pro'::text]))),
    CONSTRAINT brand_footer_check CHECK ((length(footer) <= 200)),
    CONSTRAINT brand_logo_filename_check CHECK ((length(logo_filename) <= 120)),
    CONSTRAINT brand_primary_color_check CHECK ((primary_color ~ '^[0-9A-F]{6}$'::text))
);

ALTER TABLE admin.brand FORCE ROW LEVEL SECURITY;
COMMENT ON COLUMN admin.brand.logo_file_id IS 'Tệp logo ở kho tệp (0122) — module admin sở hữu; đọc qua admin.brand';
ALTER TABLE admin.brand ADD CONSTRAINT brand_pkey PRIMARY KEY (tenant_id);
ALTER TABLE admin.brand ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON admin.brand AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON admin.brand USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE admin.brand ADD CONSTRAINT brand_logo_file_id_fkey FOREIGN KEY (tenant_id, logo_file_id) REFERENCES core.files(tenant_id, id);
ALTER TABLE admin.brand ADD CONSTRAINT brand_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE admin.brand ADD CONSTRAINT brand_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT,UPDATE ON TABLE admin.brand TO barista_app;

-- ── admin.config_bundles ───────────────────────────────────────────────────
CREATE TABLE admin.config_bundles (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    filename text NOT NULL,
    sha256 text NOT NULL,
    config_version text NOT NULL,
    source_company text DEFAULT ''::text NOT NULL,
    bundle jsonb NOT NULL,
    uploaded_by uuid NOT NULL,
    uploaded_at timestamp with time zone DEFAULT now() NOT NULL,
    applied_by uuid,
    applied_at timestamp with time zone,
    applied jsonb DEFAULT '[]'::jsonb NOT NULL,
    CONSTRAINT config_bundles_applied_check CHECK ((jsonb_typeof(applied) = 'array'::text)),
    CONSTRAINT config_bundles_bundle_check CHECK ((jsonb_typeof(bundle) = 'object'::text)),
    CONSTRAINT config_bundles_config_version_check CHECK ((config_version ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT config_bundles_filename_check CHECK (((btrim(filename) <> ''::text) AND (length(filename) <= 300))),
    CONSTRAINT config_bundles_sha256_check CHECK ((sha256 ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT config_bundles_source_company_check CHECK ((length(source_company) <= 200))
);

ALTER TABLE admin.config_bundles FORCE ROW LEVEL SECURITY;
ALTER TABLE admin.config_bundles ADD CONSTRAINT config_bundles_pkey PRIMARY KEY (id);
CREATE INDEX idx_admin_config_bundles ON admin.config_bundles USING btree (tenant_id, uploaded_at DESC);
ALTER TABLE admin.config_bundles ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON admin.config_bundles AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON admin.config_bundles USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE admin.config_bundles ADD CONSTRAINT config_bundles_applied_by_fkey FOREIGN KEY (applied_by) REFERENCES core.users(id);
ALTER TABLE admin.config_bundles ADD CONSTRAINT config_bundles_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE admin.config_bundles ADD CONSTRAINT config_bundles_uploaded_by_fkey FOREIGN KEY (uploaded_by) REFERENCES core.users(id);
GRANT SELECT,INSERT,UPDATE ON TABLE admin.config_bundles TO barista_app;
