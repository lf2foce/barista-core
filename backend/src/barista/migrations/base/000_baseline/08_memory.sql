-- module: memory
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA memory;
GRANT USAGE ON SCHEMA memory TO barista_app;

-- ── memory.items ───────────────────────────────────────────────────────────
CREATE TABLE memory.items (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    scope text NOT NULL,
    kind text NOT NULL,
    text text NOT NULL,
    search tsvector NOT NULL,
    owner_id uuid,
    subject_kind text,
    subject_id uuid,
    subject_title text DEFAULT ''::text NOT NULL,
    sources jsonb DEFAULT '[]'::jsonb NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    valid_until date,
    reviewed_at timestamp with time zone,
    created_by uuid,
    via text DEFAULT 'human'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    retired_at timestamp with time zone,
    retired_by uuid,
    CONSTRAINT items_check CHECK (((scope = 'person'::text) = (owner_id IS NOT NULL))),
    CONSTRAINT items_check1 CHECK (((scope = 'subject'::text) = ((subject_kind IS NOT NULL) AND (subject_id IS NOT NULL)))),
    CONSTRAINT items_check2 CHECK (((scope = 'subject'::text) OR ((subject_kind IS NULL) AND (subject_id IS NULL)))),
    CONSTRAINT items_kind_check CHECK ((kind = ANY (ARRAY['fact'::text, 'preference'::text, 'procedure'::text, 'lesson'::text]))),
    CONSTRAINT items_scope_check CHECK ((scope = ANY (ARRAY['person'::text, 'subject'::text, 'company'::text]))),
    CONSTRAINT items_status_check CHECK ((status = ANY (ARRAY['active'::text, 'retired'::text]))),
    CONSTRAINT items_subject_kind_check CHECK ((subject_kind ~ '^[a-z_]+\.[a-z_]+$'::text)),
    CONSTRAINT items_text_check CHECK (((btrim(text) <> ''::text) AND (length(text) <= 1000)))
);

ALTER TABLE memory.items FORCE ROW LEVEL SECURITY;
ALTER TABLE memory.items ADD CONSTRAINT items_pkey PRIMARY KEY (id);
ALTER TABLE memory.items ADD CONSTRAINT items_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE memory.items ADD CONSTRAINT items_sources_check CHECK (((via = 'human'::text) OR (jsonb_array_length(sources) > 0))) NOT VALID;
ALTER TABLE memory.items ADD CONSTRAINT items_via_check CHECK ((via = ANY (ARRAY['human'::text, 'agent'::text, 'app'::text]))) NOT VALID;
CREATE INDEX idx_memory_owner ON memory.items USING btree (tenant_id, owner_id) WHERE (scope = 'person'::text);
CREATE INDEX idx_memory_search ON memory.items USING gin (search) WHERE (status = 'active'::text);
CREATE INDEX idx_memory_subject ON memory.items USING btree (tenant_id, subject_kind, subject_id) WHERE (subject_id IS NOT NULL);
ALTER TABLE memory.items ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_delete_person ON memory.items AS RESTRICTIVE FOR DELETE USING ((scope = 'person'::text));
CREATE POLICY p_scope ON memory.items USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (((scope = 'person'::text) AND ((owner_id = ( SELECT core.me() AS me)) OR ((( SELECT core.scope('memory.legacy'::text) AS scope) = 'all'::text) AND (NOT (EXISTS ( SELECT 1
   FROM core.memberships ms
  WHERE ((ms.tenant_id = ( SELECT core.tenant() AS tenant)) AND (ms.user_id = items.owner_id) AND ms.active))))))) OR (scope = 'company'::text) OR ((scope = 'subject'::text) AND (COALESCE((NOT (subject_kind = ANY (( SELECT core.kinds_off() AS kinds_off)::text[]))), true) AND core.subject_visible(subject_kind, subject_id)))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (((scope = 'person'::text) AND ((owner_id = ( SELECT core.me() AS me)) OR ((( SELECT core.scope('memory.legacy'::text) AS scope) = 'all'::text) AND (NOT (EXISTS ( SELECT 1
   FROM core.memberships ms
  WHERE ((ms.tenant_id = ( SELECT core.tenant() AS tenant)) AND (ms.user_id = items.owner_id) AND ms.active))))))) OR (scope = 'company'::text) OR ((scope = 'subject'::text) AND (COALESCE((NOT (subject_kind = ANY (( SELECT core.kinds_off() AS kinds_off)::text[]))), true) AND core.subject_visible(subject_kind, subject_id))))));
ALTER TABLE memory.items ADD CONSTRAINT items_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE memory.items ADD CONSTRAINT items_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES core.users(id);
ALTER TABLE memory.items ADD CONSTRAINT items_retired_by_fkey FOREIGN KEY (retired_by) REFERENCES core.users(id);
ALTER TABLE memory.items ADD CONSTRAINT items_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE memory.items TO barista_app;

-- ── memory.uses ────────────────────────────────────────────────────────────
CREATE TABLE memory.uses (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    item_id uuid NOT NULL,
    trace text DEFAULT ''::text NOT NULL,
    at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE memory.uses FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE memory.uses IS 'parent=memory.items';
ALTER TABLE memory.uses ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME memory.uses_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);
ALTER TABLE memory.uses ADD CONSTRAINT uses_pkey PRIMARY KEY (id);
CREATE INDEX idx_memory_uses_item ON memory.uses USING btree (item_id, at DESC);
ALTER TABLE memory.uses ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON memory.uses USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM memory.items p
  WHERE (p.id = uses.item_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM memory.items p
  WHERE (p.id = uses.item_id)))));
ALTER TABLE memory.uses ADD CONSTRAINT uses_item_id_fkey FOREIGN KEY (tenant_id, item_id) REFERENCES memory.items(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE memory.uses ADD CONSTRAINT uses_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE memory.uses TO barista_app;
