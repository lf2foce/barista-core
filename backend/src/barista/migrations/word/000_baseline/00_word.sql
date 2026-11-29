-- module: word
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA word;
GRANT USAGE ON SCHEMA word TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION word.subject_visible_document(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM word.documents d WHERE d.id = $1) $_$;

-- ── word.documents ─────────────────────────────────────────────────────────
CREATE TABLE word.documents (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    owner_id uuid DEFAULT core.me() NOT NULL,
    title text NOT NULL,
    origin text DEFAULT ''::text NOT NULL,
    version integer DEFAULT 1 NOT NULL,
    archived_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    chat jsonb DEFAULT '[]'::jsonb NOT NULL,
    subject_kind text DEFAULT ''::text NOT NULL,
    subject_id uuid,
    CONSTRAINT documents_chat_check CHECK ((jsonb_typeof(chat) = 'array'::text)),
    CONSTRAINT documents_origin_check CHECK ((length(origin) <= 200)),
    CONSTRAINT documents_subject_check CHECK (((subject_id IS NULL) = (subject_kind = ''::text))),
    CONSTRAINT documents_title_check CHECK (((btrim(title) <> ''::text) AND (length(title) <= 200))),
    CONSTRAINT documents_version_check CHECK ((version >= 1))
);

ALTER TABLE word.documents FORCE ROW LEVEL SECURITY;
ALTER TABLE word.documents ADD CONSTRAINT documents_pkey PRIMARY KEY (id);
ALTER TABLE word.documents ADD CONSTRAINT documents_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_word_documents_owner ON word.documents USING btree (tenant_id, owner_id, updated_at DESC);
CREATE INDEX idx_word_documents_subject ON word.documents USING btree (tenant_id, subject_kind, subject_id) WHERE (subject_id IS NOT NULL);
ALTER TABLE word.documents ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_own ON word.documents USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (owner_id = ( SELECT core.me() AS me)))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (owner_id = ( SELECT core.me() AS me))));
ALTER TABLE word.documents ADD CONSTRAINT documents_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES core.users(id) ON DELETE CASCADE;
ALTER TABLE word.documents ADD CONSTRAINT documents_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE word.documents TO barista_app;

-- ── word.versions ──────────────────────────────────────────────────────────
CREATE TABLE word.versions (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    document_id uuid NOT NULL,
    version integer NOT NULL,
    file_id uuid NOT NULL,
    size_bytes bigint NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    created_by uuid DEFAULT core.me() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT versions_note_check CHECK ((length(note) <= 300)),
    CONSTRAINT versions_size_bytes_check CHECK ((size_bytes > 0)),
    CONSTRAINT versions_version_check CHECK ((version >= 1))
);

ALTER TABLE word.versions FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE word.versions IS 'parent=word.documents';
ALTER TABLE word.versions ADD CONSTRAINT versions_file_id_key UNIQUE (file_id);
ALTER TABLE word.versions ADD CONSTRAINT versions_pkey PRIMARY KEY (document_id, version);
ALTER TABLE word.versions ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON word.versions USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM word.documents p
  WHERE (p.id = versions.document_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM word.documents p
  WHERE (p.id = versions.document_id)))));
ALTER TABLE word.versions ADD CONSTRAINT versions_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE word.versions ADD CONSTRAINT versions_document_id_fkey FOREIGN KEY (tenant_id, document_id) REFERENCES word.documents(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE word.versions ADD CONSTRAINT versions_file_id_fkey FOREIGN KEY (tenant_id, file_id) REFERENCES core.files(tenant_id, id);
ALTER TABLE word.versions ADD CONSTRAINT versions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE word.versions TO barista_app;

-- ── Dòng hệ thống ────────────────────────────────────────────────────────────
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('word.document', 'word.subject_visible_document', 'word');
