-- module: kb
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA kb;
GRANT USAGE ON SCHEMA kb TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION kb.shelf_visible(k text) RETURNS boolean
    LANGUAGE sql STABLE
    AS $$ SELECT coalesce(k = ANY (kb.visible_shelves()), false) $$;

CREATE FUNCTION kb.visible_shelves() RETURNS text[]
    LANGUAGE sql STABLE
    AS $$
    SELECT coalesce(array_agg(s.key), '{}'::text[]) FROM kb.shelves s
    WHERE s.tenant_id = core.tenant() AND (
        s.everyone
        OR core.me() = ANY (s.user_ids)
        OR EXISTS (SELECT 1 FROM core.memberships mb WHERE mb.tenant_id = core.tenant() AND mb.user_id = core.me() AND mb.active
                     AND mb.role = ANY (s.roles))
        OR EXISTS (
            WITH RECURSIVE up AS (
                SELECT t.id, t.parent_id FROM core.teams t JOIN core.team_members tm ON tm.team_id = t.id
                WHERE tm.tenant_id = core.tenant() AND tm.user_id = core.me()
                UNION
                SELECT p.id, p.parent_id FROM core.teams p JOIN up ON p.id = up.parent_id)
            SELECT 1 FROM up WHERE up.id = ANY (s.team_ids)))
$$;
REVOKE ALL ON FUNCTION kb.visible_shelves() FROM PUBLIC;
GRANT ALL ON FUNCTION kb.visible_shelves() TO barista_app;

-- ── kb.shelves ─────────────────────────────────────────────────────────────
CREATE TABLE kb.shelves (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    name text NOT NULL,
    everyone boolean DEFAULT false NOT NULL,
    team_ids uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    roles text[] DEFAULT '{}'::text[] NOT NULL,
    user_ids uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT shelves_key_check CHECK ((key ~ '^[a-z0-9_]{1,40}$'::text)),
    CONSTRAINT shelves_name_check CHECK (((btrim(name) <> ''::text) AND (length(name) <= 80)))
);

ALTER TABLE kb.shelves FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE kb.shelves IS 'resource=kb.common';
ALTER TABLE kb.shelves ADD CONSTRAINT shelves_pkey PRIMARY KEY (id);
ALTER TABLE kb.shelves ADD CONSTRAINT shelves_tenant_id_key_key UNIQUE (tenant_id, key);
ALTER TABLE kb.shelves ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON kb.shelves AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON kb.shelves USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE kb.shelves ADD CONSTRAINT shelves_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE kb.shelves ADD CONSTRAINT shelves_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE kb.shelves TO barista_app;

-- ── kb.acl ─────────────────────────────────────────────────────────────────
CREATE TABLE kb.acl (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    document_id uuid NOT NULL,
    principal_type text NOT NULL,
    principal text NOT NULL,
    CONSTRAINT acl_principal_check CHECK ((principal = lower(principal))),
    CONSTRAINT acl_principal_type_check CHECK ((principal_type = ANY (ARRAY['user'::text, 'group'::text, 'domain'::text])))
);

ALTER TABLE kb.acl FORCE ROW LEVEL SECURITY;
ALTER TABLE kb.acl ADD CONSTRAINT acl_pkey PRIMARY KEY (document_id, principal_type, principal);
CREATE INDEX idx_kb_acl_principal ON kb.acl USING btree (tenant_id, principal_type, principal);
ALTER TABLE kb.acl ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON kb.acl AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON kb.acl USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE kb.acl ADD CONSTRAINT acl_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE kb.acl TO barista_app;

-- ── kb.documents ───────────────────────────────────────────────────────────
CREATE TABLE kb.documents (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    title text NOT NULL,
    shelf text DEFAULT 'common'::text NOT NULL,
    kind text DEFAULT 'other'::text NOT NULL,
    context_code text DEFAULT ''::text CONSTRAINT documents_project_code_not_null NOT NULL,
    source text DEFAULT ''::text NOT NULL,
    effective_from date,
    effective_to date,
    body text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    source_kind text DEFAULT 'internal'::text NOT NULL,
    external_id text,
    synced_at timestamp with time zone,
    supersedes_id uuid,
    suggestion jsonb,
    file_id uuid,
    CONSTRAINT documents_check CHECK (((effective_to IS NULL) OR (effective_from IS NULL) OR (effective_to >= effective_from))),
    CONSTRAINT documents_kind_check CHECK ((kind = ANY (ARRAY['policy'::text, 'project'::text, 'legal'::text, 'process'::text, 'faq'::text, 'script'::text, 'template'::text, 'other'::text]))),
    CONSTRAINT documents_source_kind_check CHECK ((source_kind = ANY (ARRAY['internal'::text, 'gdrive'::text]))),
    CONSTRAINT documents_title_check CHECK ((btrim(title) <> ''::text)),
    CONSTRAINT kb_documents_not_self_superseding CHECK (((supersedes_id IS NULL) OR (supersedes_id <> id)))
);

ALTER TABLE kb.documents FORCE ROW LEVEL SECURITY;
ALTER TABLE kb.documents ADD CONSTRAINT documents_pkey PRIMARY KEY (id);
ALTER TABLE kb.documents ADD CONSTRAINT documents_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE UNIQUE INDEX uq_kb_documents_file ON kb.documents USING btree (file_id) WHERE (file_id IS NOT NULL);
CREATE UNIQUE INDEX uq_kb_documents_supersedes ON kb.documents USING btree (supersedes_id) WHERE (supersedes_id IS NOT NULL);
CREATE UNIQUE INDEX uq_kb_external ON kb.documents USING btree (tenant_id, source_kind, external_id) WHERE (external_id IS NOT NULL);
ALTER TABLE kb.documents ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_shelf ON kb.documents USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('kb.common'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me)))
    ELSE false
END AND (( SELECT core.is_system() AS is_system) OR COALESCE((shelf = ANY (( SELECT kb.visible_shelves() AS visible_shelves)::text[])), false)) AND ((source_kind = 'internal'::text) OR ( SELECT core.is_system() AS is_system) OR (EXISTS ( SELECT 1
   FROM kb.acl a
  WHERE ((a.document_id = documents.id) AND (((a.principal_type = 'user'::text) AND (a.principal = ( SELECT core.my_email() AS my_email))) OR ((a.principal_type = 'domain'::text) AND (a.principal = split_part(( SELECT core.my_email() AS my_email), '@'::text, 2))) OR ((a.principal_type = 'group'::text) AND (EXISTS ( SELECT 1
           FROM core.identity_groups g
          WHERE ((g.group_email = a.principal) AND (g.user_email = ( SELECT core.my_email() AS my_email))))))))))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND ((source_kind = 'internal'::text) OR ( SELECT core.is_system() AS is_system)) AND (( SELECT core.is_system() AS is_system) OR COALESCE((shelf = ANY (( SELECT kb.visible_shelves() AS visible_shelves)::text[])), false))));
ALTER TABLE kb.documents ADD CONSTRAINT documents_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE kb.documents ADD CONSTRAINT documents_file_id_fkey FOREIGN KEY (tenant_id, file_id) REFERENCES core.files(tenant_id, id);
ALTER TABLE kb.documents ADD CONSTRAINT documents_shelf_fk FOREIGN KEY (tenant_id, shelf) REFERENCES kb.shelves(tenant_id, key);
ALTER TABLE kb.documents ADD CONSTRAINT documents_supersedes_id_fkey FOREIGN KEY (tenant_id, supersedes_id) REFERENCES kb.documents(tenant_id, id) ON DELETE SET NULL (supersedes_id);
ALTER TABLE kb.documents ADD CONSTRAINT documents_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE kb.documents TO barista_app;

-- ── kb.chunks ──────────────────────────────────────────────────────────────
CREATE TABLE kb.chunks (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    document_id uuid NOT NULL,
    seq integer NOT NULL,
    heading text DEFAULT ''::text NOT NULL,
    text text NOT NULL,
    folded text NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple'::regconfig, folded)) STORED,
    page integer,
    embed_model text,
    embed_dims integer,
    embed_tried_at timestamp with time zone,
    embed_error text,
    embed_claimed_at timestamp with time zone,
    embedding real[],
    CONSTRAINT chunks_embedding_meta CHECK ((((embedding IS NULL) = (embed_model IS NULL)) AND ((embed_model IS NULL) = (embed_dims IS NULL)))),
    CONSTRAINT chunks_page_check CHECK (((page IS NULL) OR (page >= 1)))
);

ALTER TABLE kb.chunks FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE kb.chunks IS 'parent=kb.documents';
COMMENT ON COLUMN kb.chunks.embed_model IS 'Model đã nhúng (chuỗi cấu hình, vd google:gemini-embedding-001) — khác model đang dùng ⇒ nhúng lại';
COMMENT ON COLUMN kb.chunks.embedding IS 'Vector đã chuẩn hoá (độ dài 1) của tiêu đề + mục + đoạn — 0141; kiểu vector (pgvector) hoặc real[]';
CREATE SEQUENCE kb.chunks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE kb.chunks_id_seq OWNED BY kb.chunks.id;
ALTER TABLE kb.chunks ALTER COLUMN id SET DEFAULT nextval('kb.chunks_id_seq'::regclass);
ALTER TABLE kb.chunks ADD CONSTRAINT chunks_document_id_seq_key UNIQUE (document_id, seq);
ALTER TABLE kb.chunks ADD CONSTRAINT chunks_pkey PRIMARY KEY (id);
CREATE INDEX idx_kb_chunks_embed_model ON kb.chunks USING btree (embed_model, embed_dims, tenant_id) WHERE (embedding IS NOT NULL);
CREATE INDEX idx_kb_chunks_tsv ON kb.chunks USING gin (tsv);
CREATE INDEX idx_kb_chunks_unembedded ON kb.chunks USING btree (tenant_id) WHERE (embedding IS NULL);
ALTER TABLE kb.chunks ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON kb.chunks USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM kb.documents p
  WHERE (p.id = chunks.document_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM kb.documents p
  WHERE (p.id = chunks.document_id)))));
ALTER TABLE kb.chunks ADD CONSTRAINT chunks_document_id_fkey FOREIGN KEY (tenant_id, document_id) REFERENCES kb.documents(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE kb.chunks ADD CONSTRAINT chunks_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE kb.chunks TO barista_app;
GRANT USAGE ON SEQUENCE kb.chunks_id_seq TO barista_app;

-- ── kb.extractions ─────────────────────────────────────────────────────────
CREATE TABLE kb.extractions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    document_id uuid NOT NULL,
    doc_type text NOT NULL,
    fields jsonb NOT NULL,
    from_scan boolean NOT NULL,
    model text DEFAULT ''::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT extractions_doc_type_check CHECK ((doc_type ~ '^[a-z_]+\.[a-z_]+$'::text))
);

ALTER TABLE kb.extractions FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE kb.extractions IS 'parent=kb.documents';
ALTER TABLE kb.extractions ADD CONSTRAINT extractions_pkey PRIMARY KEY (id);
ALTER TABLE kb.extractions ADD CONSTRAINT extractions_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_kb_extractions_doc ON kb.extractions USING btree (document_id, doc_type, created_at DESC);
ALTER TABLE kb.extractions ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON kb.extractions USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM kb.documents p
  WHERE (p.id = extractions.document_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM kb.documents p
  WHERE (p.id = extractions.document_id)))));
ALTER TABLE kb.extractions ADD CONSTRAINT extractions_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE kb.extractions ADD CONSTRAINT extractions_document_id_fkey FOREIGN KEY (tenant_id, document_id) REFERENCES kb.documents(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE kb.extractions ADD CONSTRAINT extractions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE kb.extractions TO barista_app;

-- ── kb.extraction_edits ────────────────────────────────────────────────────
CREATE TABLE kb.extraction_edits (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    extraction_id uuid NOT NULL,
    field text NOT NULL,
    cells jsonb NOT NULL,
    reason text NOT NULL,
    by_user uuid NOT NULL,
    at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT extraction_edits_reason_check CHECK ((btrim(reason) <> ''::text))
);

ALTER TABLE kb.extraction_edits FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE kb.extraction_edits IS 'parent=kb.extractions';
CREATE SEQUENCE kb.extraction_edits_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE kb.extraction_edits_id_seq OWNED BY kb.extraction_edits.id;
ALTER TABLE kb.extraction_edits ALTER COLUMN id SET DEFAULT nextval('kb.extraction_edits_id_seq'::regclass);
ALTER TABLE kb.extraction_edits ADD CONSTRAINT extraction_edits_pkey PRIMARY KEY (id);
CREATE INDEX idx_kb_extraction_edits ON kb.extraction_edits USING btree (extraction_id, field, id DESC);
ALTER TABLE kb.extraction_edits ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON kb.extraction_edits USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM kb.extractions p
  WHERE (p.id = extraction_edits.extraction_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM kb.extractions p
  WHERE (p.id = extraction_edits.extraction_id)))));
ALTER TABLE kb.extraction_edits ADD CONSTRAINT extraction_edits_by_user_fkey FOREIGN KEY (by_user) REFERENCES core.users(id);
ALTER TABLE kb.extraction_edits ADD CONSTRAINT extraction_edits_extraction_id_fkey FOREIGN KEY (tenant_id, extraction_id) REFERENCES kb.extractions(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE kb.extraction_edits ADD CONSTRAINT extraction_edits_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE kb.extraction_edits TO barista_app;
GRANT USAGE ON SEQUENCE kb.extraction_edits_id_seq TO barista_app;

-- ── Khoá ngoại / chính sách / trigger nhắc bảng tạo phía sau trong file ──────
ALTER TABLE kb.acl ADD CONSTRAINT acl_document_id_fkey FOREIGN KEY (tenant_id, document_id) REFERENCES kb.documents(tenant_id, id) ON DELETE CASCADE;

-- ── Vector của đoạn (ADR 0141) — kiểu cột chọn THEO DB ───────────────────────
-- Có extension vector (đã cài, hoặc cài được bằng quyền đang chạy) ⇒ cột vector + HNSW; không ⇒ giữ real[] (cosine tính bằng SQL trên các đoạn người hỏi
-- đọc được). Bản gốc KHÔNG BAO GIỜ hỏng vì thiếu pgvector. Ép nhánh mảng (diễn tập DB không pgvector): đặt biến phiên barista.kb_vector = 'off' cho kết nối
-- chạy migration. Bản cài thêm pgvector về sau: python -m barista.modules.kb.vectors upgrade.
DO $$
DECLARE
    use_vector boolean := false;
    s text;
BEGIN
    IF coalesce(current_setting('barista.kb_vector', true), '') <> 'off' THEN
        IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') THEN
            use_vector := true;
        ELSIF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'vector') THEN
            BEGIN
                CREATE EXTENSION vector SCHEMA public;   -- pgvector không "trusted": chỉ superuser / chủ DB được cấp mới tạo được
                use_vector := true;
            EXCEPTION WHEN insufficient_privilege OR feature_not_supported OR undefined_file THEN
                RAISE NOTICE 'kb: không cài được pgvector (%) — dùng real[]', SQLERRM;
            END;
        END IF;
    END IF;
    IF use_vector THEN
        SELECT n.nspname INTO s FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'vector';
        -- bảng vừa tạo, chưa có dòng: đổi kiểu tại chỗ giữ nguyên vị trí cột
        EXECUTE format('ALTER TABLE kb.chunks ALTER COLUMN embedding TYPE %I.vector USING NULL', s);
        -- cột không cố định số chiều (đổi model không cần migration); chỉ mục là BIỂU THỨC ép về 768 chiều trên phần embed_dims = 768
        EXECUTE format('CREATE INDEX idx_kb_chunks_hnsw ON kb.chunks USING hnsw ((embedding::%1$I.vector(768)) %1$I.vector_cosine_ops) '
                       'WHERE embed_dims = 768', s);
    END IF;
END $$;
