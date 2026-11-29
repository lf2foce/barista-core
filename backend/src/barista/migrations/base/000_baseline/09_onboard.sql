-- module: onboard
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA onboard;
GRANT USAGE ON SCHEMA onboard TO barista_app;

-- ── onboard.runs ───────────────────────────────────────────────────────────
CREATE TABLE onboard.runs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    source text NOT NULL,
    kind text NOT NULL,
    source_cut_at timestamp with time zone,
    mapping_version text DEFAULT ''::text NOT NULL,
    status text DEFAULT 'running'::text NOT NULL,
    error text DEFAULT ''::text NOT NULL,
    counts jsonb DEFAULT '{}'::jsonb NOT NULL,
    by_user uuid,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    finished_at timestamp with time zone,
    CONSTRAINT runs_counts_check CHECK ((jsonb_typeof(counts) = 'object'::text)),
    CONSTRAINT runs_error_check CHECK ((length(error) <= 2000)),
    CONSTRAINT runs_kind_check CHECK ((kind = ANY (ARRAY['mock'::text, 'final'::text]))),
    CONSTRAINT runs_mapping_version_check CHECK ((length(mapping_version) <= 80)),
    CONSTRAINT runs_source_check CHECK ((source ~ '^[a-z][a-z0-9_]{0,39}$'::text)),
    CONSTRAINT runs_status_check CHECK ((status = ANY (ARRAY['running'::text, 'done'::text, 'failed'::text])))
);

ALTER TABLE onboard.runs FORCE ROW LEVEL SECURITY;
ALTER TABLE onboard.runs ADD CONSTRAINT runs_pkey PRIMARY KEY (id);
ALTER TABLE onboard.runs ADD CONSTRAINT runs_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_onboard_runs ON onboard.runs USING btree (tenant_id, started_at DESC);
ALTER TABLE onboard.runs ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON onboard.runs AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON onboard.runs USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE onboard.runs ADD CONSTRAINT runs_by_user_fkey FOREIGN KEY (by_user) REFERENCES core.users(id);
ALTER TABLE onboard.runs ADD CONSTRAINT runs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE onboard.runs TO barista_app;

-- ── onboard.checklist ──────────────────────────────────────────────────────
CREATE TABLE onboard.checklist (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    status text NOT NULL,
    evidence text DEFAULT ''::text NOT NULL,
    run_id uuid,
    confirmed_by uuid,
    confirmed_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT checklist_evidence_check CHECK ((length(evidence) <= 500)),
    CONSTRAINT checklist_key_check CHECK ((key ~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$'::text)),
    CONSTRAINT checklist_status_check CHECK ((status = ANY (ARRAY['todo'::text, 'done'::text, 'skipped'::text])))
);

ALTER TABLE onboard.checklist FORCE ROW LEVEL SECURITY;
ALTER TABLE onboard.checklist ADD CONSTRAINT checklist_pkey PRIMARY KEY (tenant_id, key);
ALTER TABLE onboard.checklist ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON onboard.checklist AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON onboard.checklist USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE onboard.checklist ADD CONSTRAINT checklist_confirmed_by_fkey FOREIGN KEY (confirmed_by) REFERENCES core.users(id);
ALTER TABLE onboard.checklist ADD CONSTRAINT checklist_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE onboard.checklist ADD CONSTRAINT checklist_tenant_id_run_id_fkey FOREIGN KEY (tenant_id, run_id) REFERENCES onboard.runs(tenant_id, id);
GRANT SELECT,INSERT,UPDATE ON TABLE onboard.checklist TO barista_app;

-- ── onboard.exceptions ─────────────────────────────────────────────────────
CREATE TABLE onboard.exceptions (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    run_id uuid NOT NULL,
    entity text NOT NULL,
    source_id text DEFAULT ''::text NOT NULL,
    reason text NOT NULL,
    detail text DEFAULT ''::text NOT NULL,
    at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT exceptions_detail_check CHECK ((length(detail) <= 2000)),
    CONSTRAINT exceptions_entity_check CHECK ((entity ~ '^[a-z][a-z0-9_]{0,39}$'::text)),
    CONSTRAINT exceptions_reason_check CHECK ((reason = ANY (ARRAY['bad_source'::text, 'missing_ref'::text, 'duplicate'::text, 'rejected'::text, 'needs_approval'::text, 'changed_after_load'::text, 'missing_at_source'::text, 'retry_conflict'::text]))),
    CONSTRAINT exceptions_source_id_check CHECK ((length(source_id) <= 200))
);

ALTER TABLE onboard.exceptions FORCE ROW LEVEL SECURITY;
CREATE SEQUENCE onboard.exceptions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE onboard.exceptions_id_seq OWNED BY onboard.exceptions.id;
ALTER TABLE onboard.exceptions ALTER COLUMN id SET DEFAULT nextval('onboard.exceptions_id_seq'::regclass);
ALTER TABLE onboard.exceptions ADD CONSTRAINT exceptions_pkey PRIMARY KEY (id);
CREATE INDEX idx_onboard_exceptions ON onboard.exceptions USING btree (tenant_id, run_id, entity, id);
ALTER TABLE onboard.exceptions ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON onboard.exceptions AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON onboard.exceptions USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE onboard.exceptions ADD CONSTRAINT exceptions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE onboard.exceptions ADD CONSTRAINT exceptions_tenant_id_run_id_fkey FOREIGN KEY (tenant_id, run_id) REFERENCES onboard.runs(tenant_id, id);
GRANT SELECT,INSERT ON TABLE onboard.exceptions TO barista_app;
GRANT USAGE ON SEQUENCE onboard.exceptions_id_seq TO barista_app;

-- ── onboard.live ───────────────────────────────────────────────────────────
CREATE TABLE onboard.live (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    cut_date date NOT NULL,
    live_at timestamp with time zone DEFAULT now() NOT NULL,
    by_user uuid NOT NULL,
    approved_by uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    run_id uuid,
    steps jsonb DEFAULT '[]'::jsonb NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    CONSTRAINT live_note_check CHECK ((length(note) <= 1000)),
    CONSTRAINT live_steps_check CHECK ((jsonb_typeof(steps) = 'array'::text))
);

ALTER TABLE onboard.live FORCE ROW LEVEL SECURITY;
ALTER TABLE onboard.live ADD CONSTRAINT live_pkey PRIMARY KEY (tenant_id);
ALTER TABLE onboard.live ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON onboard.live AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON onboard.live USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE onboard.live ADD CONSTRAINT live_by_user_fkey FOREIGN KEY (by_user) REFERENCES core.users(id);
ALTER TABLE onboard.live ADD CONSTRAINT live_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE onboard.live ADD CONSTRAINT live_tenant_id_run_id_fkey FOREIGN KEY (tenant_id, run_id) REFERENCES onboard.runs(tenant_id, id);
GRANT SELECT,INSERT ON TABLE onboard.live TO barista_app;

-- ── onboard.pending ────────────────────────────────────────────────────────
CREATE TABLE onboard.pending (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    source text NOT NULL,
    entity text NOT NULL,
    source_id text NOT NULL,
    approval_id uuid NOT NULL,
    fingerprint text NOT NULL,
    version integer DEFAULT 0 NOT NULL,
    attempt integer DEFAULT 0 NOT NULL,
    state text DEFAULT 'waiting'::text NOT NULL,
    run_id uuid NOT NULL,
    at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT pending_attempt_check CHECK ((attempt >= 0)),
    CONSTRAINT pending_entity_check CHECK ((entity ~ '^[a-z][a-z0-9_]{0,39}$'::text)),
    CONSTRAINT pending_fingerprint_check CHECK ((fingerprint ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT pending_source_check CHECK ((source ~ '^[a-z][a-z0-9_]{0,39}$'::text)),
    CONSTRAINT pending_source_id_check CHECK (((btrim(source_id) <> ''::text) AND (length(source_id) <= 200))),
    CONSTRAINT pending_state_check CHECK ((state = ANY (ARRAY['waiting'::text, 'done'::text]))),
    CONSTRAINT pending_version_check CHECK ((version >= 0))
);

ALTER TABLE onboard.pending FORCE ROW LEVEL SECURITY;
ALTER TABLE onboard.pending ADD CONSTRAINT pending_pkey PRIMARY KEY (tenant_id, source, entity, source_id);
ALTER TABLE onboard.pending ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON onboard.pending AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON onboard.pending USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE onboard.pending ADD CONSTRAINT pending_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE onboard.pending ADD CONSTRAINT pending_tenant_id_run_id_fkey FOREIGN KEY (tenant_id, run_id) REFERENCES onboard.runs(tenant_id, id);
GRANT SELECT,INSERT,UPDATE ON TABLE onboard.pending TO barista_app;

-- ── onboard.recon ──────────────────────────────────────────────────────────
CREATE TABLE onboard.recon (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    run_id uuid NOT NULL,
    metric text NOT NULL,
    label text DEFAULT ''::text NOT NULL,
    period text DEFAULT ''::text NOT NULL,
    source_value numeric NOT NULL,
    target_value numeric NOT NULL,
    tolerance_pct numeric DEFAULT 0 NOT NULL,
    status text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    CONSTRAINT recon_label_check CHECK ((length(label) <= 160)),
    CONSTRAINT recon_metric_check CHECK ((metric ~ '^[a-z][a-z0-9_.]{0,79}$'::text)),
    CONSTRAINT recon_note_check CHECK ((length(note) <= 500)),
    CONSTRAINT recon_period_check CHECK (((period = ''::text) OR (period ~ '^[0-9]{4}-[0-9]{2}$'::text))),
    CONSTRAINT recon_status_check CHECK ((status = ANY (ARRAY['khop'::text, 'lech'::text, 'loi'::text]))),
    CONSTRAINT recon_tolerance_pct_check CHECK (((tolerance_pct >= (0)::numeric) AND (tolerance_pct <= (100)::numeric)))
);

ALTER TABLE onboard.recon FORCE ROW LEVEL SECURITY;
ALTER TABLE onboard.recon ADD CONSTRAINT recon_pkey PRIMARY KEY (tenant_id, run_id, metric, period);
ALTER TABLE onboard.recon ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON onboard.recon AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON onboard.recon USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE onboard.recon ADD CONSTRAINT recon_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE onboard.recon ADD CONSTRAINT recon_tenant_id_run_id_fkey FOREIGN KEY (tenant_id, run_id) REFERENCES onboard.runs(tenant_id, id);
GRANT SELECT,INSERT ON TABLE onboard.recon TO barista_app;

-- ── onboard.signoffs ───────────────────────────────────────────────────────
CREATE TABLE onboard.signoffs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    run_id uuid NOT NULL,
    signed_by uuid NOT NULL,
    approved_by uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    mismatches integer DEFAULT 0 NOT NULL,
    exceptions integer DEFAULT 0 NOT NULL,
    signed_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT signoffs_note_check CHECK ((length(note) <= 1000))
);

ALTER TABLE onboard.signoffs FORCE ROW LEVEL SECURITY;
ALTER TABLE onboard.signoffs ADD CONSTRAINT signoffs_pkey PRIMARY KEY (id);
ALTER TABLE onboard.signoffs ADD CONSTRAINT signoffs_tenant_id_run_id_key UNIQUE (tenant_id, run_id);
ALTER TABLE onboard.signoffs ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON onboard.signoffs AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON onboard.signoffs USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE onboard.signoffs ADD CONSTRAINT signoffs_signed_by_fkey FOREIGN KEY (signed_by) REFERENCES core.users(id);
ALTER TABLE onboard.signoffs ADD CONSTRAINT signoffs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE onboard.signoffs ADD CONSTRAINT signoffs_tenant_id_run_id_fkey FOREIGN KEY (tenant_id, run_id) REFERENCES onboard.runs(tenant_id, id);
GRANT SELECT,INSERT ON TABLE onboard.signoffs TO barista_app;

-- ── onboard.source_ids ─────────────────────────────────────────────────────
CREATE TABLE onboard.source_ids (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    source text NOT NULL,
    entity text NOT NULL,
    source_id text NOT NULL,
    target_id uuid,
    fingerprint text NOT NULL,
    version integer DEFAULT 0 NOT NULL,
    run_id uuid NOT NULL,
    loaded_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone,
    CONSTRAINT source_ids_entity_check CHECK ((entity ~ '^[a-z][a-z0-9_]{0,39}$'::text)),
    CONSTRAINT source_ids_fingerprint_check CHECK ((fingerprint ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT source_ids_source_check CHECK ((source ~ '^[a-z][a-z0-9_]{0,39}$'::text)),
    CONSTRAINT source_ids_source_id_check CHECK (((btrim(source_id) <> ''::text) AND (length(source_id) <= 200))),
    CONSTRAINT source_ids_version_check CHECK ((version >= 0))
);

ALTER TABLE onboard.source_ids FORCE ROW LEVEL SECURITY;
ALTER TABLE onboard.source_ids ADD CONSTRAINT source_ids_pkey PRIMARY KEY (tenant_id, source, entity, source_id);
ALTER TABLE onboard.source_ids ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON onboard.source_ids AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON onboard.source_ids USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE onboard.source_ids ADD CONSTRAINT source_ids_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE onboard.source_ids ADD CONSTRAINT source_ids_tenant_id_run_id_fkey FOREIGN KEY (tenant_id, run_id) REFERENCES onboard.runs(tenant_id, id);
GRANT SELECT,INSERT,UPDATE ON TABLE onboard.source_ids TO barista_app;
