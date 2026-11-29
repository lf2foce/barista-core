-- module: connectors
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA connectors;
GRANT USAGE ON SCHEMA connectors TO barista_app;

-- ── connectors.connections ─────────────────────────────────────────────────
CREATE TABLE connectors.connections (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    owner text NOT NULL,
    kind text NOT NULL,
    label text NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    mode text DEFAULT 'live'::text NOT NULL,
    settings jsonb DEFAULT '{}'::jsonb NOT NULL,
    cursor text DEFAULT ''::text NOT NULL,
    last_sync_at timestamp with time zone,
    last_ok_at timestamp with time zone,
    last_error text DEFAULT ''::text NOT NULL,
    error_kind text DEFAULT ''::text NOT NULL,
    fails integer DEFAULT 0 NOT NULL,
    next_try_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT connections_cursor_check CHECK ((length(cursor) <= 2000)),
    CONSTRAINT connections_kind_check CHECK ((kind ~ '^[a-z][a-z0-9_]*$'::text)),
    CONSTRAINT connections_label_check CHECK (((btrim(label) <> ''::text) AND (length(label) <= 120))),
    CONSTRAINT connections_last_error_check CHECK ((length(last_error) <= 500)),
    CONSTRAINT connections_mode_check CHECK ((mode = ANY (ARRAY['live'::text, 'record_only'::text]))),
    CONSTRAINT connections_owner_check CHECK ((owner ~ '^[a-z][a-z0-9_]*$'::text)),
    CONSTRAINT connections_settings_check CHECK ((jsonb_typeof(settings) = 'object'::text)),
    CONSTRAINT connections_status_check CHECK ((status = ANY (ARRAY['active'::text, 'paused'::text])))
);

ALTER TABLE connectors.connections FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE connectors.connections IS 'resource=connectors';
ALTER TABLE connectors.connections ADD CONSTRAINT connections_pkey PRIMARY KEY (id);
ALTER TABLE connectors.connections ADD CONSTRAINT connections_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_connections_due ON connectors.connections USING btree (next_try_at) WHERE (status = 'active'::text);
ALTER TABLE connectors.connections ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON connectors.connections USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('connectors'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('connectors'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE connectors.connections ADD CONSTRAINT connections_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE connectors.connections ADD CONSTRAINT connections_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE connectors.connections TO barista_app;

-- ── connectors.events ──────────────────────────────────────────────────────
CREATE TABLE connectors.events (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    connection_id uuid NOT NULL,
    event_id text NOT NULL,
    received_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT events_event_id_check CHECK (((btrim(event_id) <> ''::text) AND (length(event_id) <= 200)))
);

ALTER TABLE connectors.events FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE connectors.events IS 'parent=connectors.connections';
ALTER TABLE connectors.events ADD CONSTRAINT events_pkey PRIMARY KEY (tenant_id, connection_id, event_id);
CREATE INDEX idx_connector_events_at ON connectors.events USING btree (tenant_id, received_at);
ALTER TABLE connectors.events ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON connectors.events USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM connectors.connections p
  WHERE (p.id = events.connection_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM connectors.connections p
  WHERE (p.id = events.connection_id)))));
ALTER TABLE connectors.events ADD CONSTRAINT events_tenant_id_connection_id_fkey FOREIGN KEY (tenant_id, connection_id) REFERENCES connectors.connections(tenant_id, id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE ON TABLE connectors.events TO barista_app;

-- ── connectors.pending ─────────────────────────────────────────────────────
CREATE TABLE connectors.pending (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    connection_id uuid NOT NULL,
    item jsonb NOT NULL,
    via text NOT NULL,
    state text DEFAULT 'retry'::text NOT NULL,
    attempts integer DEFAULT 1 NOT NULL,
    error text DEFAULT ''::text NOT NULL,
    next_try_at timestamp with time zone DEFAULT now() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT pending_error_check CHECK ((length(error) <= 500)),
    CONSTRAINT pending_state_check CHECK ((state = ANY (ARRAY['retry'::text, 'failed'::text]))),
    CONSTRAINT pending_via_check CHECK ((via = ANY (ARRAY['pull'::text, 'hook'::text])))
);

ALTER TABLE connectors.pending FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE connectors.pending IS 'parent=connectors.connections';
CREATE SEQUENCE connectors.pending_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE connectors.pending_id_seq OWNED BY connectors.pending.id;
ALTER TABLE connectors.pending ALTER COLUMN id SET DEFAULT nextval('connectors.pending_id_seq'::regclass);
ALTER TABLE connectors.pending ADD CONSTRAINT pending_pkey PRIMARY KEY (id);
CREATE INDEX idx_connector_pending ON connectors.pending USING btree (tenant_id, connection_id, next_try_at) WHERE (state = 'retry'::text);
ALTER TABLE connectors.pending ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON connectors.pending USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM connectors.connections p
  WHERE (p.id = pending.connection_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM connectors.connections p
  WHERE (p.id = pending.connection_id)))));
ALTER TABLE connectors.pending ADD CONSTRAINT pending_tenant_id_connection_id_fkey FOREIGN KEY (tenant_id, connection_id) REFERENCES connectors.connections(tenant_id, id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE connectors.pending TO barista_app;
GRANT USAGE ON SEQUENCE connectors.pending_id_seq TO barista_app;

-- ── connectors.routes ──────────────────────────────────────────────────────
CREATE TABLE connectors.routes (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    connection_id uuid NOT NULL,
    kind text NOT NULL,
    route_key text NOT NULL,
    verified_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT routes_kind_check CHECK ((kind ~ '^[a-z][a-z0-9_]*$'::text)),
    CONSTRAINT routes_route_key_check CHECK ((route_key ~ '^[A-Za-z0-9_.:-]{1,120}$'::text))
);

ALTER TABLE connectors.routes FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE connectors.routes IS 'parent=connectors.connections';
ALTER TABLE connectors.routes ADD CONSTRAINT routes_pkey PRIMARY KEY (tenant_id, connection_id, route_key);
CREATE UNIQUE INDEX connector_routes_one_owner ON connectors.routes USING btree (kind, route_key) WHERE (verified_at IS NOT NULL);
CREATE INDEX idx_connector_routes_key ON connectors.routes USING btree (kind, route_key);
ALTER TABLE connectors.routes ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON connectors.routes USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM connectors.connections p
  WHERE (p.id = routes.connection_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM connectors.connections p
  WHERE (p.id = routes.connection_id)))));
ALTER TABLE connectors.routes ADD CONSTRAINT routes_tenant_id_connection_id_fkey FOREIGN KEY (tenant_id, connection_id) REFERENCES connectors.connections(tenant_id, id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE connectors.routes TO barista_app;

-- ── connectors.runs ────────────────────────────────────────────────────────
CREATE TABLE connectors.runs (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    connection_id uuid NOT NULL,
    via text NOT NULL,
    at timestamp with time zone DEFAULT now() NOT NULL,
    ok boolean NOT NULL,
    items integer DEFAULT 0 NOT NULL,
    error_kind text DEFAULT ''::text NOT NULL,
    error text DEFAULT ''::text NOT NULL,
    CONSTRAINT runs_error_check CHECK ((length(error) <= 500)),
    CONSTRAINT runs_via_check CHECK ((via = ANY (ARRAY['pull'::text, 'hook'::text, 'check'::text])))
);

ALTER TABLE connectors.runs FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE connectors.runs IS 'parent=connectors.connections';
CREATE SEQUENCE connectors.runs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE connectors.runs_id_seq OWNED BY connectors.runs.id;
ALTER TABLE connectors.runs ALTER COLUMN id SET DEFAULT nextval('connectors.runs_id_seq'::regclass);
ALTER TABLE connectors.runs ADD CONSTRAINT runs_pkey PRIMARY KEY (id);
CREATE INDEX idx_connector_runs ON connectors.runs USING btree (tenant_id, connection_id, at DESC);
ALTER TABLE connectors.runs ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON connectors.runs USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM connectors.connections p
  WHERE (p.id = runs.connection_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM connectors.connections p
  WHERE (p.id = runs.connection_id)))));
ALTER TABLE connectors.runs ADD CONSTRAINT runs_tenant_id_connection_id_fkey FOREIGN KEY (tenant_id, connection_id) REFERENCES connectors.connections(tenant_id, id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE ON TABLE connectors.runs TO barista_app;
GRANT USAGE ON SEQUENCE connectors.runs_id_seq TO barista_app;

-- ── connectors.secrets ─────────────────────────────────────────────────────
CREATE TABLE connectors.secrets (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    connection_id uuid NOT NULL,
    name text NOT NULL,
    sealed bytea NOT NULL,
    hint text DEFAULT ''::text NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT secrets_hint_check CHECK ((length(hint) <= 12)),
    CONSTRAINT secrets_name_check CHECK ((name ~ '^[a-z][a-z0-9_]*$'::text))
);

ALTER TABLE connectors.secrets FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE connectors.secrets IS 'parent=connectors.connections';
ALTER TABLE connectors.secrets ADD CONSTRAINT secrets_pkey PRIMARY KEY (tenant_id, connection_id, name);
ALTER TABLE connectors.secrets ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON connectors.secrets USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM connectors.connections p
  WHERE (p.id = secrets.connection_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM connectors.connections p
  WHERE (p.id = secrets.connection_id)))));
ALTER TABLE connectors.secrets ADD CONSTRAINT secrets_tenant_id_connection_id_fkey FOREIGN KEY (tenant_id, connection_id) REFERENCES connectors.connections(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE connectors.secrets ADD CONSTRAINT secrets_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE connectors.secrets TO barista_app;
