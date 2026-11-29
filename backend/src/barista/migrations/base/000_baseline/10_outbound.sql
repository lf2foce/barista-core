-- module: outbound
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA outbound;
GRANT USAGE ON SCHEMA outbound TO barista_app;

-- ── outbound.messages ──────────────────────────────────────────────────────
CREATE TABLE outbound.messages (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    channel text DEFAULT 'email'::text NOT NULL,
    purpose text DEFAULT 'transactional'::text NOT NULL,
    party_id uuid,
    to_name text DEFAULT ''::text NOT NULL,
    to_address text NOT NULL,
    subject text NOT NULL,
    body text NOT NULL,
    template text DEFAULT ''::text NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    source text DEFAULT ''::text NOT NULL,
    source_ref text DEFAULT ''::text NOT NULL,
    dedupe_key text,
    status text DEFAULT 'draft'::text NOT NULL,
    attempts integer DEFAULT 0 NOT NULL,
    last_error text DEFAULT ''::text NOT NULL,
    next_at timestamp with time zone DEFAULT now() NOT NULL,
    lease_until timestamp with time zone,
    created_by uuid,
    drafted_by_ai boolean DEFAULT false NOT NULL,
    released_by uuid,
    released_at timestamp with time zone,
    sent_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT messages_body_check CHECK (((btrim(body) <> ''::text) AND (length(body) <= 20000))),
    CONSTRAINT messages_channel_check CHECK ((channel ~ '^[a-z][a-z0-9_]*$'::text)),
    CONSTRAINT messages_check CHECK (((status = ANY (ARRAY['draft'::text, 'cancelled'::text])) OR (released_by IS NOT NULL))),
    CONSTRAINT messages_data_check CHECK ((jsonb_typeof(data) = 'object'::text)),
    CONSTRAINT messages_dedupe_key_check CHECK (((dedupe_key IS NULL) OR ((btrim(dedupe_key) <> ''::text) AND (length(dedupe_key) <= 200)))),
    CONSTRAINT messages_last_error_check CHECK ((length(last_error) <= 500)),
    CONSTRAINT messages_purpose_check CHECK ((purpose = ANY (ARRAY['transactional'::text, 'care'::text, 'marketing'::text]))),
    CONSTRAINT messages_source_check CHECK ((length(source) <= 60)),
    CONSTRAINT messages_source_ref_check CHECK ((length(source_ref) <= 100)),
    CONSTRAINT messages_status_check CHECK ((status = ANY (ARRAY['draft'::text, 'queued'::text, 'sent'::text, 'dead'::text, 'cancelled'::text]))),
    CONSTRAINT messages_subject_check CHECK (((btrim(subject) <> ''::text) AND (length(subject) <= 200))),
    CONSTRAINT messages_template_check CHECK ((length(template) <= 60)),
    CONSTRAINT messages_to_address_check CHECK (((btrim(to_address) <> ''::text) AND (length(to_address) <= 320))),
    CONSTRAINT messages_to_name_check CHECK ((length(to_name) <= 200))
);

ALTER TABLE outbound.messages FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE outbound.messages IS 'resource=outbound';
ALTER TABLE outbound.messages ADD CONSTRAINT messages_pkey PRIMARY KEY (id);
ALTER TABLE outbound.messages ADD CONSTRAINT messages_tenant_id_dedupe_key_key UNIQUE (tenant_id, dedupe_key);
ALTER TABLE outbound.messages ADD CONSTRAINT messages_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_outbound_due ON outbound.messages USING btree (next_at) WHERE (status = 'queued'::text);
CREATE INDEX idx_outbound_recent ON outbound.messages USING btree (tenant_id, created_at DESC);
ALTER TABLE outbound.messages ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON outbound.messages USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('outbound'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('outbound'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE outbound.messages ADD CONSTRAINT messages_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE outbound.messages ADD CONSTRAINT messages_released_by_fkey FOREIGN KEY (released_by) REFERENCES core.users(id);
ALTER TABLE outbound.messages ADD CONSTRAINT messages_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE outbound.messages TO barista_app;

-- ── outbound.attachments ───────────────────────────────────────────────────
CREATE TABLE outbound.attachments (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    message_id uuid NOT NULL,
    file_id uuid NOT NULL,
    filename text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT attachments_filename_check CHECK (((btrim(filename) <> ''::text) AND (length(filename) <= 300)))
);

ALTER TABLE outbound.attachments FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE outbound.attachments IS 'parent=outbound.messages';
ALTER TABLE outbound.attachments ADD CONSTRAINT attachments_message_id_file_id_key UNIQUE (message_id, file_id);
ALTER TABLE outbound.attachments ADD CONSTRAINT attachments_pkey PRIMARY KEY (id);
ALTER TABLE outbound.attachments ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON outbound.attachments USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM outbound.messages p
  WHERE (p.id = attachments.message_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM outbound.messages p
  WHERE (p.id = attachments.message_id)))));
ALTER TABLE outbound.attachments ADD CONSTRAINT attachments_file_id_fkey FOREIGN KEY (tenant_id, file_id) REFERENCES core.files(tenant_id, id);
ALTER TABLE outbound.attachments ADD CONSTRAINT attachments_tenant_id_message_id_fkey FOREIGN KEY (tenant_id, message_id) REFERENCES outbound.messages(tenant_id, id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE ON TABLE outbound.attachments TO barista_app;

-- ── outbound.log ───────────────────────────────────────────────────────────
CREATE TABLE outbound.log (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    message_id uuid NOT NULL,
    at timestamp with time zone DEFAULT now() NOT NULL,
    kind text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    actor uuid,
    CONSTRAINT log_kind_check CHECK ((kind = ANY (ARRAY['drafted'::text, 'released'::text, 'attempt'::text, 'sent'::text, 'dead'::text, 'cancelled'::text, 'retried'::text]))),
    CONSTRAINT log_note_check CHECK ((length(note) <= 500))
);

ALTER TABLE outbound.log FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE outbound.log IS 'parent=outbound.messages';
CREATE SEQUENCE outbound.log_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE outbound.log_id_seq OWNED BY outbound.log.id;
ALTER TABLE outbound.log ALTER COLUMN id SET DEFAULT nextval('outbound.log_id_seq'::regclass);
ALTER TABLE outbound.log ADD CONSTRAINT log_pkey PRIMARY KEY (id);
CREATE INDEX idx_outbound_log ON outbound.log USING btree (tenant_id, message_id, id);
ALTER TABLE outbound.log ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON outbound.log USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM outbound.messages p
  WHERE (p.id = log.message_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM outbound.messages p
  WHERE (p.id = log.message_id)))));
ALTER TABLE outbound.log ADD CONSTRAINT log_actor_fkey FOREIGN KEY (actor) REFERENCES core.users(id);
ALTER TABLE outbound.log ADD CONSTRAINT log_tenant_id_message_id_fkey FOREIGN KEY (tenant_id, message_id) REFERENCES outbound.messages(tenant_id, id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE outbound.log TO barista_app;
GRANT USAGE ON SEQUENCE outbound.log_id_seq TO barista_app;

-- ── outbound.sender ────────────────────────────────────────────────────────
CREATE TABLE outbound.sender (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    from_name text DEFAULT ''::text NOT NULL,
    reply_to text DEFAULT ''::text NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT sender_from_name_check CHECK (((length(from_name) <= 80) AND (from_name !~ '[\r\n<>"]'::text))),
    CONSTRAINT sender_reply_to_check CHECK (((length(reply_to) <= 320) AND (reply_to !~ '[\r\n\s<>,;]'::text)))
);

ALTER TABLE outbound.sender FORCE ROW LEVEL SECURITY;
ALTER TABLE outbound.sender ADD CONSTRAINT sender_pkey PRIMARY KEY (tenant_id);
ALTER TABLE outbound.sender ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON outbound.sender AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON outbound.sender USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE outbound.sender ADD CONSTRAINT sender_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE outbound.sender ADD CONSTRAINT sender_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT,UPDATE ON TABLE outbound.sender TO barista_app;
