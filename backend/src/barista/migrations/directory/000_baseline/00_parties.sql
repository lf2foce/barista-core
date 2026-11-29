-- module: parties
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA parties;
GRANT USAGE ON SCHEMA parties TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION parties.ensure_for_membership() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$ BEGIN
 INSERT INTO parties.parties(tenant_id,kind,display_name,user_id)
 SELECT NEW.tenant_id,'person',u.name,u.id FROM core.users u WHERE u.id=NEW.user_id
 ON CONFLICT (tenant_id,user_id) DO NOTHING;
 RETURN NEW;
END $$;

CREATE FUNCTION parties.no_merge_cycle() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$ BEGIN
 IF NEW.merged_into IS NOT NULL AND EXISTS (
   WITH RECURSIVE up AS (SELECT id, merged_into FROM parties.parties WHERE id = NEW.merged_into
                         UNION SELECT p.id, p.merged_into FROM parties.parties p JOIN up ON p.id = up.merged_into)
   SELECT 1 FROM up WHERE id = NEW.id) THEN
  RAISE EXCEPTION 'Gộp này tạo vòng giữa các định danh' USING ERRCODE = 'check_violation';
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION parties.subject_visible_party(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT core.can_see('parties.contacts', NULL::uuid, NULL::uuid) AND EXISTS (SELECT 1 FROM parties.parties p WHERE p.id = $1) $_$;

-- ── parties.parties ────────────────────────────────────────────────────────
CREATE TABLE parties.parties (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    kind text NOT NULL,
    display_name text NOT NULL,
    user_id uuid,
    active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    merged_into uuid,
    listed boolean DEFAULT true NOT NULL,
    CONSTRAINT parties_display_name_check CHECK ((btrim(display_name) <> ''::text)),
    CONSTRAINT parties_kind_check CHECK ((kind = ANY (ARRAY['person'::text, 'organization'::text]))),
    CONSTRAINT parties_not_merged_into_self CHECK (((merged_into IS NULL) OR (merged_into <> id)))
);

ALTER TABLE parties.parties FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE parties.parties IS 'resource=parties';
COMMENT ON COLUMN parties.parties.merged_into IS 'Gộp bằng con trỏ (0111): dòng ở module khác giữ nguyên party_id; tra người qua parties.cluster';
COMMENT ON COLUMN parties.parties.listed IS 'Hiện trong danh mục chọn. Định danh tự tạo từ khách = false để không ngập danh mục bên nhận tiền';
ALTER TABLE parties.parties ADD CONSTRAINT parties_pkey PRIMARY KEY (id);
ALTER TABLE parties.parties ADD CONSTRAINT parties_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE parties.parties ADD CONSTRAINT parties_tenant_id_user_id_key UNIQUE (tenant_id, user_id);
CREATE INDEX idx_parties_merged_into ON parties.parties USING btree (tenant_id, merged_into) WHERE (merged_into IS NOT NULL);
ALTER TABLE parties.parties ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON parties.parties USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER no_merge_cycle BEFORE UPDATE OF merged_into ON parties.parties FOR EACH ROW EXECUTE FUNCTION parties.no_merge_cycle();
ALTER TABLE parties.parties ADD CONSTRAINT parties_merged_into_fk FOREIGN KEY (tenant_id, merged_into) REFERENCES parties.parties(tenant_id, id);
GRANT SELECT,INSERT,UPDATE ON TABLE parties.parties TO barista_app;

-- ── parties.addresses ──────────────────────────────────────────────────────
CREATE TABLE parties.addresses (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    kind text NOT NULL,
    address text NOT NULL,
    source text DEFAULT ''::text NOT NULL,
    recorded_by uuid,
    at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT addresses_address_check CHECK ((btrim(address) <> ''::text)),
    CONSTRAINT addresses_kind_check CHECK ((kind = ANY (ARRAY['permanent'::text, 'contact'::text, 'other'::text])))
);

ALTER TABLE parties.addresses FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE parties.addresses IS 'resource=parties.identity';
ALTER TABLE parties.addresses ADD CONSTRAINT addresses_pkey PRIMARY KEY (id);
ALTER TABLE parties.addresses ADD CONSTRAINT addresses_tenant_id_party_id_kind_key UNIQUE (tenant_id, party_id, kind);
ALTER TABLE parties.addresses ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON parties.addresses USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.identity'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.identity'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE parties.addresses ADD CONSTRAINT addresses_tenant_id_party_id_fkey FOREIGN KEY (tenant_id, party_id) REFERENCES parties.parties(tenant_id, id);
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE parties.addresses TO barista_app;

-- ── parties.birth_dates ────────────────────────────────────────────────────
CREATE TABLE parties.birth_dates (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    born_on date NOT NULL,
    source text DEFAULT ''::text NOT NULL,
    recorded_by uuid,
    at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT birth_dates_born_on_check CHECK ((born_on >= '1900-01-01'::date))
);

ALTER TABLE parties.birth_dates FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE parties.birth_dates IS 'resource=parties.contacts';
ALTER TABLE parties.birth_dates ADD CONSTRAINT birth_dates_pkey PRIMARY KEY (tenant_id, party_id);
ALTER TABLE parties.birth_dates ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON parties.birth_dates USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.contacts'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.contacts'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE parties.birth_dates ADD CONSTRAINT birth_dates_tenant_id_party_id_fkey FOREIGN KEY (tenant_id, party_id) REFERENCES parties.parties(tenant_id, id);
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE parties.birth_dates TO barista_app;

-- ── parties.consents ───────────────────────────────────────────────────────
CREATE TABLE parties.consents (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    purpose text NOT NULL,
    granted boolean NOT NULL,
    given_by_party_id uuid,
    source text DEFAULT ''::text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    recorded_by uuid,
    at timestamp with time zone DEFAULT now() NOT NULL,
    given_as text GENERATED ALWAYS AS (
CASE
    WHEN (given_by_party_id IS NULL) THEN 'subject'::text
    ELSE 'guardian'::text
END) STORED,
    CONSTRAINT consents_giver_is_someone_else CHECK (((given_by_party_id IS NULL) OR (given_by_party_id <> party_id))),
    CONSTRAINT consents_purpose_check CHECK ((purpose ~ '^[a-z][a-z0-9_]*$'::text))
);

ALTER TABLE parties.consents FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE parties.consents IS 'resource=parties.contacts';
COMMENT ON COLUMN parties.consents.given_as IS 'subject = chính người này; guardian = người giám hộ đồng ý thay. Dòng của người không còn là giám hộ vẫn giữ làm vết, nhưng không tính khi xét trạng thái (0112)';
ALTER TABLE parties.consents ADD CONSTRAINT consents_pkey PRIMARY KEY (id);
CREATE INDEX idx_consents_latest ON parties.consents USING btree (tenant_id, party_id, purpose, at DESC);
ALTER TABLE parties.consents ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON parties.consents USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.contacts'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.contacts'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE parties.consents ADD CONSTRAINT consents_tenant_id_given_by_party_id_fkey FOREIGN KEY (tenant_id, given_by_party_id) REFERENCES parties.parties(tenant_id, id);
ALTER TABLE parties.consents ADD CONSTRAINT consents_tenant_id_party_id_fkey FOREIGN KEY (tenant_id, party_id) REFERENCES parties.parties(tenant_id, id);
GRANT SELECT,INSERT ON TABLE parties.consents TO barista_app;

-- ── parties.id_documents ───────────────────────────────────────────────────
CREATE TABLE parties.id_documents (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    kind text NOT NULL,
    number text NOT NULL,
    label text DEFAULT ''::text NOT NULL,
    issued_on date,
    issued_by text DEFAULT ''::text NOT NULL,
    expires_on date,
    source text DEFAULT ''::text NOT NULL,
    recorded_by uuid,
    at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT id_documents_check CHECK (((expires_on IS NULL) OR (issued_on IS NULL) OR (expires_on >= issued_on))),
    CONSTRAINT id_documents_issued_on_check CHECK (((issued_on IS NULL) OR (issued_on >= '1900-01-01'::date))),
    CONSTRAINT id_documents_kind_check CHECK ((kind = ANY (ARRAY['national_id'::text, 'passport'::text, 'other'::text]))),
    CONSTRAINT id_documents_number_check CHECK (((btrim(number) <> ''::text) AND (number = btrim(number))))
);

ALTER TABLE parties.id_documents FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE parties.id_documents IS 'resource=parties.identity';
COMMENT ON COLUMN parties.id_documents.number IS 'Dữ liệu cá nhân nhạy cảm: không chép vào nhật ký thao tác (ô khai audit=False), không đưa vào payload sự kiện';
ALTER TABLE parties.id_documents ADD CONSTRAINT id_documents_pkey PRIMARY KEY (id);
ALTER TABLE parties.id_documents ADD CONSTRAINT id_documents_tenant_id_party_id_kind_number_key UNIQUE (tenant_id, party_id, kind, number);
ALTER TABLE parties.id_documents ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON parties.id_documents USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.identity'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.identity'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE parties.id_documents ADD CONSTRAINT id_documents_tenant_id_party_id_fkey FOREIGN KEY (tenant_id, party_id) REFERENCES parties.parties(tenant_id, id);
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE parties.id_documents TO barista_app;

-- ── parties.identifiers ────────────────────────────────────────────────────
CREATE TABLE parties.identifiers (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    kind text NOT NULL,
    value text NOT NULL,
    source text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT identifiers_kind_check CHECK ((kind ~ '^[a-z][a-z0-9_]*$'::text)),
    CONSTRAINT identifiers_value_check CHECK ((btrim(value) <> ''::text))
);

ALTER TABLE parties.identifiers FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE parties.identifiers IS 'resource=parties.contacts';
ALTER TABLE parties.identifiers ADD CONSTRAINT identifiers_pkey PRIMARY KEY (id);
ALTER TABLE parties.identifiers ADD CONSTRAINT identifiers_tenant_id_kind_value_key UNIQUE (tenant_id, kind, value);
CREATE INDEX idx_identifiers_party ON parties.identifiers USING btree (tenant_id, party_id);
ALTER TABLE parties.identifiers ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON parties.identifiers USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.contacts'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.contacts'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE parties.identifiers ADD CONSTRAINT identifiers_tenant_id_party_id_fkey FOREIGN KEY (tenant_id, party_id) REFERENCES parties.parties(tenant_id, id);
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE parties.identifiers TO barista_app;

-- ── parties.merge_candidates ───────────────────────────────────────────────
CREATE TABLE parties.merge_candidates (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    other_party_id uuid NOT NULL,
    reason text DEFAULT ''::text NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    decided_by uuid,
    decided_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT merge_candidates_check CHECK ((party_id < other_party_id)),
    CONSTRAINT merge_candidates_status_check CHECK ((status = ANY (ARRAY['open'::text, 'merged'::text, 'dismissed'::text])))
);

ALTER TABLE parties.merge_candidates FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE parties.merge_candidates IS 'resource=parties.contacts';
ALTER TABLE parties.merge_candidates ADD CONSTRAINT merge_candidates_pkey PRIMARY KEY (id);
ALTER TABLE parties.merge_candidates ADD CONSTRAINT merge_candidates_tenant_id_party_id_other_party_id_key UNIQUE (tenant_id, party_id, other_party_id);
ALTER TABLE parties.merge_candidates ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON parties.merge_candidates USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.contacts'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.contacts'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE parties.merge_candidates ADD CONSTRAINT merge_candidates_tenant_id_other_party_id_fkey FOREIGN KEY (tenant_id, other_party_id) REFERENCES parties.parties(tenant_id, id);
ALTER TABLE parties.merge_candidates ADD CONSTRAINT merge_candidates_tenant_id_party_id_fkey FOREIGN KEY (tenant_id, party_id) REFERENCES parties.parties(tenant_id, id);
GRANT SELECT,INSERT,UPDATE ON TABLE parties.merge_candidates TO barista_app;

-- ── parties.relations ──────────────────────────────────────────────────────
CREATE TABLE parties.relations (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    related_party_id uuid NOT NULL,
    kind text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    started_on date DEFAULT core.today() NOT NULL,
    ended_on date,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    ended_by uuid,
    ended_reason text DEFAULT ''::text NOT NULL,
    ended_rule text DEFAULT ''::text NOT NULL,
    CONSTRAINT relations_check CHECK ((party_id <> related_party_id)),
    CONSTRAINT relations_check1 CHECK (((ended_on IS NULL) OR (ended_on >= started_on))),
    CONSTRAINT relations_kind_check CHECK ((kind = ANY (ARRAY['guardian_of'::text, 'pays_for'::text, 'represents'::text, 'refers'::text])))
);

ALTER TABLE parties.relations FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE parties.relations IS 'resource=parties.contacts';
ALTER TABLE parties.relations ADD CONSTRAINT relations_pkey PRIMARY KEY (id);
CREATE INDEX idx_relations_open_guardian ON parties.relations USING btree (tenant_id, related_party_id) WHERE ((kind = 'guardian_of'::text) AND (ended_on IS NULL));
CREATE INDEX idx_relations_related ON parties.relations USING btree (tenant_id, related_party_id);
CREATE UNIQUE INDEX uq_relations_open ON parties.relations USING btree (tenant_id, party_id, related_party_id, kind) WHERE (ended_on IS NULL);
ALTER TABLE parties.relations ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON parties.relations USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.contacts'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('parties.contacts'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE parties.relations ADD CONSTRAINT relations_tenant_id_party_id_fkey FOREIGN KEY (tenant_id, party_id) REFERENCES parties.parties(tenant_id, id);
ALTER TABLE parties.relations ADD CONSTRAINT relations_tenant_id_related_party_id_fkey FOREIGN KEY (tenant_id, related_party_id) REFERENCES parties.parties(tenant_id, id);
GRANT SELECT,INSERT,UPDATE ON TABLE parties.relations TO barista_app;

-- ── Phần gói này đặt ở schema của gói khác ───────────────────────────────────
CREATE TRIGGER party_for_member AFTER INSERT ON core.memberships FOR EACH ROW EXECUTE FUNCTION parties.ensure_for_membership();

-- ── Dòng hệ thống ────────────────────────────────────────────────────────────
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('parties.party', 'parties.subject_visible_party', 'directory');
