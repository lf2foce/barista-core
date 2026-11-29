-- module: papers
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA papers;
GRANT USAGE ON SCHEMA papers TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION papers.subject_visible_document(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM papers.documents d WHERE d.id = $1 AND (d.subject_id IS NULL OR core.subject_visible(d.subject_kind, d.subject_id))) $_$;

CREATE FUNCTION papers.template_version_frozen() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF OLD.status = 'published' THEN
        RAISE EXCEPTION 'Phiên bản mẫu đã phát hành không sửa được — tạo phiên bản mới' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

-- ── papers.templates ───────────────────────────────────────────────────────
CREATE TABLE papers.templates (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    name text NOT NULL,
    subject_kind text NOT NULL,
    abbr text DEFAULT ''::text NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    authority text DEFAULT ''::text NOT NULL,
    CONSTRAINT templates_abbr_check CHECK ((abbr ~ '^[A-ZĐ0-9]{0,12}$'::text)),
    CONSTRAINT templates_authority_check CHECK (((authority = ''::text) OR (authority ~ '^[a-z_]+(\.[a-z_]+)*$'::text))),
    CONSTRAINT templates_key_check CHECK (((key ~ '^[a-z][a-z_]{1,39}$'::text) AND (key <> 'letter'::text))),
    CONSTRAINT templates_name_check CHECK (((btrim(name) <> ''::text) AND (length(name) <= 120)))
);

ALTER TABLE papers.templates FORCE ROW LEVEL SECURITY;
ALTER TABLE papers.templates ADD CONSTRAINT templates_pkey PRIMARY KEY (id);
ALTER TABLE papers.templates ADD CONSTRAINT templates_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE papers.templates ADD CONSTRAINT templates_tenant_id_key_key UNIQUE (tenant_id, key);
ALTER TABLE papers.templates ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON papers.templates AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON papers.templates USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE papers.templates ADD CONSTRAINT templates_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE papers.templates ADD CONSTRAINT templates_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE papers.templates TO barista_app;
GRANT UPDATE(name) ON TABLE papers.templates TO barista_app;
GRANT UPDATE(abbr) ON TABLE papers.templates TO barista_app;
GRANT UPDATE(active) ON TABLE papers.templates TO barista_app;
GRANT UPDATE(authority) ON TABLE papers.templates TO barista_app;

-- ── papers.template_versions ───────────────────────────────────────────────
CREATE TABLE papers.template_versions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    template_id uuid NOT NULL,
    version integer NOT NULL,
    body text NOT NULL,
    signers text[] DEFAULT '{}'::text[] NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    published_by uuid,
    published_at timestamp with time zone,
    CONSTRAINT template_versions_body_check CHECK (((length(body) >= 1) AND (length(body) <= 60000))),
    CONSTRAINT template_versions_published_check CHECK (((status = 'draft'::text) OR (published_at IS NOT NULL))),
    CONSTRAINT template_versions_signers_check CHECK ((cardinality(signers) <= 3)),
    CONSTRAINT template_versions_status_check CHECK ((status = ANY (ARRAY['draft'::text, 'published'::text]))),
    CONSTRAINT template_versions_version_check CHECK ((version >= 1))
);

ALTER TABLE papers.template_versions FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE papers.template_versions IS 'parent=papers.templates';
ALTER TABLE papers.template_versions ADD CONSTRAINT template_versions_pkey PRIMARY KEY (id);
ALTER TABLE papers.template_versions ADD CONSTRAINT template_versions_template_id_version_key UNIQUE (template_id, version);
ALTER TABLE papers.template_versions ADD CONSTRAINT template_versions_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE UNIQUE INDEX uq_template_versions_one_draft ON papers.template_versions USING btree (template_id) WHERE (status = 'draft'::text);
ALTER TABLE papers.template_versions ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON papers.template_versions USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM papers.templates p
  WHERE (p.id = template_versions.template_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM papers.templates p
  WHERE (p.id = template_versions.template_id)))));
CREATE TRIGGER trg_template_version_frozen BEFORE UPDATE ON papers.template_versions FOR EACH ROW EXECUTE FUNCTION papers.template_version_frozen();
ALTER TABLE papers.template_versions ADD CONSTRAINT template_versions_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE papers.template_versions ADD CONSTRAINT template_versions_published_by_fkey FOREIGN KEY (published_by) REFERENCES core.users(id);
ALTER TABLE papers.template_versions ADD CONSTRAINT template_versions_template_id_fkey FOREIGN KEY (tenant_id, template_id) REFERENCES papers.templates(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE papers.template_versions ADD CONSTRAINT template_versions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE papers.template_versions TO barista_app;
GRANT UPDATE(body) ON TABLE papers.template_versions TO barista_app;
GRANT UPDATE(signers) ON TABLE papers.template_versions TO barista_app;
GRANT UPDATE(status) ON TABLE papers.template_versions TO barista_app;
GRANT UPDATE(published_by) ON TABLE papers.template_versions TO barista_app;
GRANT UPDATE(published_at) ON TABLE papers.template_versions TO barista_app;

-- ── papers.documents ───────────────────────────────────────────────────────
CREATE TABLE papers.documents (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    kind text NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    year integer NOT NULL,
    number integer,
    symbol text DEFAULT ''::text NOT NULL,
    title text NOT NULL,
    summary text DEFAULT ''::text NOT NULL,
    recipient text DEFAULT ''::text NOT NULL,
    content jsonb DEFAULT '{}'::jsonb NOT NULL,
    ref text DEFAULT ''::text NOT NULL,
    created_by uuid,
    team_id uuid,
    issued_by uuid,
    issued_on date,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    kind_label text DEFAULT ''::text NOT NULL,
    abbr text DEFAULT ''::text NOT NULL,
    layout text DEFAULT 'official'::text NOT NULL,
    template_version_id uuid,
    subject_kind text DEFAULT ''::text NOT NULL,
    subject_id uuid,
    authority text DEFAULT 'papers.office'::text NOT NULL,
    sealed jsonb,
    CONSTRAINT documents_authority_check CHECK ((authority ~ '^[a-z_]+(\.[a-z_]+)*$'::text)),
    CONSTRAINT documents_kind_check CHECK ((kind ~ '^[a-z_]+$'::text)),
    CONSTRAINT documents_layout_check CHECK ((layout = ANY (ARRAY['official'::text, 'handout'::text, 'contract'::text]))),
    CONSTRAINT documents_sealed_check CHECK (((sealed IS NULL) OR (jsonb_typeof(sealed) = 'object'::text))),
    CONSTRAINT documents_status_check CHECK ((status = ANY (ARRAY['draft'::text, 'issued'::text, 'void'::text])))
);

ALTER TABLE papers.documents FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE papers.documents IS 'resource=papers';
ALTER TABLE papers.documents ADD CONSTRAINT documents_pkey PRIMARY KEY (id);
ALTER TABLE papers.documents ADD CONSTRAINT documents_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE papers.documents ADD CONSTRAINT documents_tenant_id_kind_year_number_key UNIQUE (tenant_id, kind, year, number);
CREATE INDEX idx_documents_subject ON papers.documents USING btree (tenant_id, subject_kind, subject_id, created_at DESC) WHERE (subject_id IS NOT NULL);
CREATE INDEX idx_documents_template ON papers.documents USING btree (tenant_id, template_version_id) WHERE (template_version_id IS NOT NULL);
ALTER TABLE papers.documents ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON papers.documents USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND ((((status <> 'draft'::text) OR (layout = 'handout'::text)) AND
CASE ( SELECT core.scope('papers'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me)))
    ELSE false
END) OR ((status = 'draft'::text) AND (created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR (( SELECT core.is_system() AS is_system) OR ((( SELECT core.my_scopes() AS my_scopes) ->> authority) = 'all'::text) OR (((( SELECT core.my_scopes() AS my_scopes) ->> authority) = ANY (ARRAY['own'::text, 'team'::text, 'unit'::text])) AND (created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR (((( SELECT core.my_scopes() AS my_scopes) ->> authority) = 'team'::text) AND (team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))) OR (((( SELECT core.my_scopes() AS my_scopes) ->> authority) = 'unit'::text) AND (team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (
CASE ( SELECT core.scope('papers'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me)))
    ELSE false
END OR (( SELECT core.is_system() AS is_system) OR ((( SELECT core.my_scopes() AS my_scopes) ->> authority) = 'all'::text) OR (((( SELECT core.my_scopes() AS my_scopes) ->> authority) = ANY (ARRAY['own'::text, 'team'::text, 'unit'::text])) AND (created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR (((( SELECT core.my_scopes() AS my_scopes) ->> authority) = 'team'::text) AND (team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))) OR (((( SELECT core.my_scopes() AS my_scopes) ->> authority) = 'unit'::text) AND (team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[])))))));
ALTER TABLE papers.documents ADD CONSTRAINT documents_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE papers.documents ADD CONSTRAINT documents_issued_by_fkey FOREIGN KEY (issued_by) REFERENCES core.users(id);
ALTER TABLE papers.documents ADD CONSTRAINT documents_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE papers.documents ADD CONSTRAINT documents_template_version_id_fkey FOREIGN KEY (tenant_id, template_version_id) REFERENCES papers.template_versions(tenant_id, id);
ALTER TABLE papers.documents ADD CONSTRAINT documents_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE papers.documents TO barista_app;

-- ── papers.entries ─────────────────────────────────────────────────────────
CREATE TABLE papers.entries (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    document_id uuid,
    key text NOT NULL,
    value jsonb NOT NULL,
    display text DEFAULT ''::text NOT NULL,
    reason text DEFAULT ''::text NOT NULL,
    entered_by uuid NOT NULL,
    entered_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    subject_kind text DEFAULT ''::text NOT NULL,
    subject_id uuid,
    CONSTRAINT entries_home_check CHECK ((((subject_id IS NULL) = (subject_kind = ''::text)) AND ((subject_id IS NOT NULL) OR (document_id IS NOT NULL)))),
    CONSTRAINT entries_key_check CHECK ((key ~ '^[a-z][a-z0-9_]*$'::text)),
    CONSTRAINT entries_reason_check CHECK ((length(reason) <= 500))
);

ALTER TABLE papers.entries FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE papers.entries IS 'parent=papers.documents';
ALTER TABLE papers.entries ADD CONSTRAINT entries_pkey PRIMARY KEY (id);
CREATE INDEX idx_entries_document ON papers.entries USING btree (document_id, key, entered_at DESC);
CREATE INDEX idx_entries_subject ON papers.entries USING btree (tenant_id, subject_kind, subject_id, key, entered_at DESC) WHERE (subject_id IS NOT NULL);
ALTER TABLE papers.entries ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON papers.entries USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (((subject_id IS NULL) AND (EXISTS ( SELECT 1
   FROM papers.documents p
  WHERE (p.id = entries.document_id)))) OR ((subject_id IS NOT NULL) AND (COALESCE((NOT (subject_kind = ANY (( SELECT core.kinds_off() AS kinds_off)::text[]))), true) AND core.subject_visible(subject_kind, subject_id)))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (((subject_id IS NULL) AND (EXISTS ( SELECT 1
   FROM papers.documents p
  WHERE (p.id = entries.document_id)))) OR ((subject_id IS NOT NULL) AND (COALESCE((NOT (subject_kind = ANY (( SELECT core.kinds_off() AS kinds_off)::text[]))), true) AND core.subject_visible(subject_kind, subject_id))))));
ALTER TABLE papers.entries ADD CONSTRAINT entries_document_id_fkey FOREIGN KEY (tenant_id, document_id) REFERENCES papers.documents(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE papers.entries ADD CONSTRAINT entries_entered_by_fkey FOREIGN KEY (entered_by) REFERENCES core.users(id);
ALTER TABLE papers.entries ADD CONSTRAINT entries_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE papers.entries TO barista_app;

-- ── papers.files ───────────────────────────────────────────────────────────
CREATE TABLE papers.files (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    document_id uuid NOT NULL,
    file_id uuid NOT NULL,
    role text NOT NULL,
    filename text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT files_role_check CHECK ((role = 'issued'::text))
);

ALTER TABLE papers.files FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE papers.files IS 'parent=papers.documents';
ALTER TABLE papers.files ADD CONSTRAINT files_document_id_role_key UNIQUE (document_id, role);
ALTER TABLE papers.files ADD CONSTRAINT files_file_id_key UNIQUE (file_id);
ALTER TABLE papers.files ADD CONSTRAINT files_pkey PRIMARY KEY (id);
ALTER TABLE papers.files ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON papers.files USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM papers.documents p
  WHERE (p.id = files.document_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM papers.documents p
  WHERE (p.id = files.document_id)))));
ALTER TABLE papers.files ADD CONSTRAINT files_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE papers.files ADD CONSTRAINT files_document_id_fkey FOREIGN KEY (tenant_id, document_id) REFERENCES papers.documents(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE papers.files ADD CONSTRAINT files_file_id_fkey FOREIGN KEY (tenant_id, file_id) REFERENCES core.files(tenant_id, id);
ALTER TABLE papers.files ADD CONSTRAINT files_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE papers.files TO barista_app;

-- ── Dòng hệ thống ────────────────────────────────────────────────────────────
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('papers.document', 'papers.subject_visible_document', 'base');
