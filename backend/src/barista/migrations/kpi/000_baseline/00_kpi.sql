-- module: kpi
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA kpi;
GRANT USAGE ON SCHEMA kpi TO barista_app;

-- ── kpi.closings ───────────────────────────────────────────────────────────
CREATE TABLE kpi.closings (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    period date NOT NULL,
    metric text NOT NULL,
    user_id uuid,
    team_id uuid,
    target numeric(18,2) NOT NULL,
    actual numeric(18,2) NOT NULL,
    closed_by uuid NOT NULL,
    closed_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE kpi.closings FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE kpi.closings IS 'resource=kpi';
CREATE SEQUENCE kpi.closings_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE kpi.closings_id_seq OWNED BY kpi.closings.id;
ALTER TABLE kpi.closings ALTER COLUMN id SET DEFAULT nextval('kpi.closings_id_seq'::regclass);
ALTER TABLE kpi.closings ADD CONSTRAINT closings_pkey PRIMARY KEY (id);
CREATE INDEX idx_kpi_closings ON kpi.closings USING btree (tenant_id, period, closed_at DESC);
ALTER TABLE kpi.closings ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON kpi.closings USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('kpi'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('kpi'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE kpi.closings ADD CONSTRAINT closings_closed_by_fkey FOREIGN KEY (closed_by) REFERENCES core.users(id);
ALTER TABLE kpi.closings ADD CONSTRAINT closings_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE kpi.closings ADD CONSTRAINT closings_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE kpi.closings ADD CONSTRAINT closings_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE kpi.closings TO barista_app;
GRANT USAGE ON SEQUENCE kpi.closings_id_seq TO barista_app;

-- ── kpi.policy ─────────────────────────────────────────────────────────────
CREATE TABLE kpi.policy (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    show_names boolean DEFAULT false NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE kpi.policy FORCE ROW LEVEL SECURITY;
ALTER TABLE kpi.policy ADD CONSTRAINT policy_pkey PRIMARY KEY (tenant_id);
ALTER TABLE kpi.policy ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON kpi.policy AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON kpi.policy USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE kpi.policy ADD CONSTRAINT policy_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE kpi.policy ADD CONSTRAINT policy_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT,UPDATE ON TABLE kpi.policy TO barista_app;

-- ── kpi.targets ────────────────────────────────────────────────────────────
CREATE TABLE kpi.targets (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    period date NOT NULL,
    metric text NOT NULL,
    user_id uuid,
    team_id uuid,
    target numeric(18,2) NOT NULL,
    set_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT targets_check CHECK (((user_id IS NOT NULL) OR (team_id IS NOT NULL))),
    CONSTRAINT targets_metric_check CHECK ((metric ~ '^[a-z_]+\.[a-z_]+$'::text)),
    CONSTRAINT targets_period_check CHECK ((EXTRACT(day FROM period) = (1)::numeric)),
    CONSTRAINT targets_target_check CHECK ((target > (0)::numeric))
);

ALTER TABLE kpi.targets FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE kpi.targets IS 'resource=kpi';
ALTER TABLE kpi.targets ADD CONSTRAINT targets_pkey PRIMARY KEY (id);
CREATE UNIQUE INDEX uq_kpi_person ON kpi.targets USING btree (tenant_id, period, metric, user_id) WHERE (user_id IS NOT NULL);
CREATE UNIQUE INDEX uq_kpi_team ON kpi.targets USING btree (tenant_id, period, metric, team_id) WHERE (user_id IS NULL);
ALTER TABLE kpi.targets ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON kpi.targets USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('kpi'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('kpi'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE kpi.targets ADD CONSTRAINT targets_set_by_fkey FOREIGN KEY (set_by) REFERENCES core.users(id);
ALTER TABLE kpi.targets ADD CONSTRAINT targets_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE kpi.targets ADD CONSTRAINT targets_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE kpi.targets ADD CONSTRAINT targets_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE kpi.targets TO barista_app;
