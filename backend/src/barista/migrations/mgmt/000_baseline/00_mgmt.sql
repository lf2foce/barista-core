-- module: mgmt
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA mgmt;
GRANT USAGE ON SCHEMA mgmt TO barista_app;

-- ── mgmt.snapshots ─────────────────────────────────────────────────────────
CREATE TABLE mgmt.snapshots (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    period date NOT NULL,
    version integer NOT NULL,
    screen text NOT NULL,
    title text NOT NULL,
    grp text DEFAULT ''::text NOT NULL,
    page jsonb NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    closed_by uuid NOT NULL,
    closed_at timestamp with time zone DEFAULT now() NOT NULL,
    source jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT snapshots_grp_check CHECK ((length(grp) <= 120)),
    CONSTRAINT snapshots_note_check CHECK ((length(note) <= 500)),
    CONSTRAINT snapshots_period_check CHECK ((EXTRACT(day FROM period) = (1)::numeric)),
    CONSTRAINT snapshots_screen_check CHECK ((screen ~ '^[a-z0-9_-]{1,80}$'::text)),
    CONSTRAINT snapshots_title_check CHECK ((length(title) <= 200)),
    CONSTRAINT snapshots_version_check CHECK ((version >= 1))
);

ALTER TABLE mgmt.snapshots FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE mgmt.snapshots IS 'resource=mgmt';
COMMENT ON COLUMN mgmt.snapshots.source IS 'Nguồn gốc bản chụp: {api, packs: {gói: phiên bản}, query, input, as_of, skipped: [trang (lý do)]} — đủ để biết số lấy theo cách nào';
ALTER TABLE mgmt.snapshots ADD CONSTRAINT snapshots_pkey PRIMARY KEY (id);
ALTER TABLE mgmt.snapshots ADD CONSTRAINT snapshots_tenant_id_period_version_screen_key UNIQUE (tenant_id, period, version, screen);
CREATE INDEX idx_mgmt_snapshots ON mgmt.snapshots USING btree (tenant_id, period DESC, version DESC);
ALTER TABLE mgmt.snapshots ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON mgmt.snapshots USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('mgmt'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('mgmt'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE mgmt.snapshots ADD CONSTRAINT snapshots_closed_by_fkey FOREIGN KEY (closed_by) REFERENCES core.users(id);
ALTER TABLE mgmt.snapshots ADD CONSTRAINT snapshots_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE mgmt.snapshots TO barista_app;
