-- module: hr
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA hr;
GRANT USAGE ON SCHEMA hr TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION hr.append_close_edit() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
 IF TG_OP = 'DELETE' OR OLD.valid_to IS NOT NULL
    OR (to_jsonb(OLD) - 'valid_to' - 'edited_by' - 'edited_at') <> (to_jsonb(NEW) - 'valid_to' - 'edited_by' - 'edited_at')
 THEN RAISE EXCEPTION 'Lịch sử làm việc chỉ thêm và đóng, không sửa'; END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION hr.append_only() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ DECLARE closing TEXT := TG_ARGV[0]; BEGIN
 IF TG_OP='DELETE' OR (to_jsonb(OLD)->>closing) IS NOT NULL OR (to_jsonb(OLD)-closing)<>(to_jsonb(NEW)-closing)
 THEN RAISE EXCEPTION 'Lịch sử làm việc chỉ thêm và đóng, không sửa'; END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION hr.credential_private_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
 IF TG_OP = 'DELETE' OR NEW.number <> OLD.number OR NEW.credential_id <> OLD.credential_id THEN
  RAISE EXCEPTION 'Số chứng chỉ không sửa: sai thì thu hồi rồi ghi dòng mới';
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION hr.credentials_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
 IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Chứng chỉ chỉ thêm: sai thì thu hồi rồi ghi dòng mới'; END IF;
 IF (to_jsonb(NEW) - 'user_id' - 'team_id' - 'verified_on' - 'verified_by' - 'revoked_at' - 'revoked_by' - 'revoke_reason')
    <> (to_jsonb(OLD) - 'user_id' - 'team_id' - 'verified_on' - 'verified_by' - 'revoked_at' - 'revoked_by' - 'revoke_reason')
    OR (OLD.revoked_at IS NOT NULL AND (NEW.revoked_at, NEW.revoked_by, NEW.revoke_reason) IS DISTINCT FROM (OLD.revoked_at, OLD.revoked_by, OLD.revoke_reason))
    OR (OLD.verified_on IS NOT NULL AND (NEW.verified_on, NEW.verified_by) IS DISTINCT FROM (OLD.verified_on, OLD.verified_by))
 THEN RAISE EXCEPTION 'Chứng chỉ chỉ thêm: sai thì thu hồi rồi ghi dòng mới (thu hồi / xác nhận chỉ một lần)'; END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION hr.dependants_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
 IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Người phụ thuộc chỉ thêm: thôi đăng ký = ghi ngày kết thúc'; END IF;
 IF OLD.registered_to IS NOT NULL OR (to_jsonb(NEW) - 'registered_to') <> (to_jsonb(OLD) - 'registered_to') THEN
  RAISE EXCEPTION 'Người phụ thuộc: chỉ ghi ngày thôi đăng ký một lần';
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION hr.terms_append_only() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
 RAISE EXCEPTION 'Điều kiện trả chỉ thêm: đổi = dòng mới có ngày hiệu lực';
END $$;

-- ── hr.assignments ─────────────────────────────────────────────────────────
CREATE TABLE hr.assignments (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    manager_party_id uuid NOT NULL,
    valid_from date NOT NULL,
    valid_to date,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    edited_by uuid,
    edited_at timestamp with time zone DEFAULT now() NOT NULL,
    backdate_reason text DEFAULT ''::text NOT NULL,
    CONSTRAINT assignments_check1 CHECK ((manager_party_id IS DISTINCT FROM party_id)),
    CONSTRAINT assignments_check2 CHECK (((valid_to IS NULL) OR (valid_to >= valid_from)))
);

ALTER TABLE hr.assignments FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE hr.assignments IS 'resource=hr';
ALTER TABLE hr.assignments ADD CONSTRAINT assignments_one_per_day EXCLUDE USING gist (tenant_id WITH =, party_id WITH =, daterange(valid_from, valid_to, '[]'::text) WITH &&);
ALTER TABLE hr.assignments ADD CONSTRAINT assignments_pkey PRIMARY KEY (id);
ALTER TABLE hr.assignments ADD CONSTRAINT assignments_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX assignments_party ON hr.assignments USING btree (tenant_id, party_id, valid_from);
ALTER TABLE hr.assignments ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON hr.assignments USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
CREATE TRIGGER assignment_append_only BEFORE DELETE OR UPDATE ON hr.assignments FOR EACH ROW EXECUTE FUNCTION hr.append_close_edit();
GRANT SELECT,INSERT ON TABLE hr.assignments TO barista_app;
GRANT UPDATE(valid_to) ON TABLE hr.assignments TO barista_app;
GRANT UPDATE(edited_by) ON TABLE hr.assignments TO barista_app;
GRANT UPDATE(edited_at) ON TABLE hr.assignments TO barista_app;

-- ── hr.credential_kinds ────────────────────────────────────────────────────
CREATE TABLE hr.credential_kinds (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    name text NOT NULL,
    issuer_hint text DEFAULT ''::text NOT NULL,
    expires boolean DEFAULT true NOT NULL,
    validity_months integer,
    remind_days integer DEFAULT 30 NOT NULL,
    required_roles text[] DEFAULT '{}'::text[] NOT NULL,
    required_teams uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT credential_kinds_check CHECK ((expires OR (validity_months IS NULL))),
    CONSTRAINT credential_kinds_issuer_hint_check CHECK ((length(issuer_hint) <= 200)),
    CONSTRAINT credential_kinds_key_check CHECK ((key ~ '^[a-z][a-z0-9_]{0,39}$'::text)),
    CONSTRAINT credential_kinds_name_check CHECK (((btrim(name) <> ''::text) AND (length(name) <= 120))),
    CONSTRAINT credential_kinds_remind_days_check CHECK (((remind_days >= 0) AND (remind_days <= 365))),
    CONSTRAINT credential_kinds_validity_months_check CHECK (((validity_months IS NULL) OR ((validity_months >= 1) AND (validity_months <= 600))))
);

ALTER TABLE hr.credential_kinds FORCE ROW LEVEL SECURITY;
ALTER TABLE hr.credential_kinds ADD CONSTRAINT credential_kinds_pkey PRIMARY KEY (id);
ALTER TABLE hr.credential_kinds ADD CONSTRAINT credential_kinds_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE hr.credential_kinds ADD CONSTRAINT credential_kinds_tenant_id_key_key UNIQUE (tenant_id, key);
ALTER TABLE hr.credential_kinds ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON hr.credential_kinds AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON hr.credential_kinds USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE hr.credential_kinds ADD CONSTRAINT credential_kinds_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE hr.credential_kinds TO barista_app;

-- ── hr.credentials ─────────────────────────────────────────────────────────
CREATE TABLE hr.credentials (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    user_id uuid,
    team_id uuid,
    kind_id uuid NOT NULL,
    issued_on date,
    expires_on date,
    issuer text DEFAULT ''::text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    recorded_on date DEFAULT core.today() NOT NULL,
    loaded_at timestamp with time zone,
    verified_on date,
    verified_by uuid,
    revoked_at timestamp with time zone,
    revoked_by uuid,
    revoke_reason text DEFAULT ''::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT credentials_check CHECK (((expires_on IS NULL) OR (issued_on IS NULL) OR (expires_on >= issued_on))),
    CONSTRAINT credentials_check1 CHECK (((revoked_at IS NULL) = (revoked_by IS NULL))),
    CONSTRAINT credentials_check2 CHECK (((verified_on IS NULL) OR (loaded_at IS NOT NULL))),
    CONSTRAINT credentials_issuer_check CHECK ((length(issuer) <= 200)),
    CONSTRAINT credentials_note_check CHECK ((length(note) <= 500)),
    CONSTRAINT credentials_revoke_reason_check CHECK ((length(revoke_reason) <= 300))
);

ALTER TABLE hr.credentials FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE hr.credentials IS 'resource=hr.credentials';
ALTER TABLE hr.credentials ADD CONSTRAINT credentials_pkey PRIMARY KEY (id);
ALTER TABLE hr.credentials ADD CONSTRAINT credentials_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX credentials_due ON hr.credentials USING btree (tenant_id, expires_on) WHERE ((revoked_at IS NULL) AND (expires_on IS NOT NULL));
CREATE INDEX credentials_party ON hr.credentials USING btree (tenant_id, party_id, kind_id);
CREATE INDEX credentials_user ON hr.credentials USING btree (tenant_id, user_id) WHERE (user_id IS NOT NULL);
ALTER TABLE hr.credentials ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON hr.credentials USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr.credentials'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr.credentials'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER credentials_guard BEFORE DELETE OR UPDATE ON hr.credentials FOR EACH ROW EXECUTE FUNCTION hr.credentials_guard();
ALTER TABLE hr.credentials ADD CONSTRAINT credentials_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE hr.credentials ADD CONSTRAINT credentials_tenant_id_kind_id_fkey FOREIGN KEY (tenant_id, kind_id) REFERENCES hr.credential_kinds(tenant_id, id);
ALTER TABLE hr.credentials ADD CONSTRAINT credentials_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE hr.credentials TO barista_app;
GRANT UPDATE(user_id) ON TABLE hr.credentials TO barista_app;
GRANT UPDATE(team_id) ON TABLE hr.credentials TO barista_app;
GRANT UPDATE(verified_on) ON TABLE hr.credentials TO barista_app;
GRANT UPDATE(verified_by) ON TABLE hr.credentials TO barista_app;
GRANT UPDATE(revoked_at) ON TABLE hr.credentials TO barista_app;
GRANT UPDATE(revoked_by) ON TABLE hr.credentials TO barista_app;
GRANT UPDATE(revoke_reason) ON TABLE hr.credentials TO barista_app;

-- ── hr.credential_notices ──────────────────────────────────────────────────
CREATE TABLE hr.credential_notices (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    credential_id uuid NOT NULL,
    milestone text NOT NULL,
    recipients integer DEFAULT 0 NOT NULL,
    sent_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT credential_notices_milestone_check CHECK ((milestone = ANY (ARRAY['expiring'::text, 'expired'::text])))
);

ALTER TABLE hr.credential_notices FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE hr.credential_notices IS 'resource=hr.credentials';
ALTER TABLE hr.credential_notices ADD CONSTRAINT credential_notices_pkey PRIMARY KEY (tenant_id, credential_id, milestone);
ALTER TABLE hr.credential_notices ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON hr.credential_notices USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr.credentials'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr.credentials'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE hr.credential_notices ADD CONSTRAINT credential_notices_tenant_id_credential_id_fkey FOREIGN KEY (tenant_id, credential_id) REFERENCES hr.credentials(tenant_id, id);
ALTER TABLE hr.credential_notices ADD CONSTRAINT credential_notices_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE hr.credential_notices TO barista_app;

-- ── hr.credential_private ──────────────────────────────────────────────────
CREATE TABLE hr.credential_private (
    credential_id uuid NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid,
    number text DEFAULT ''::text NOT NULL,
    file_id uuid,
    file_name text DEFAULT ''::text NOT NULL,
    file_type text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT credential_private_file_name_check CHECK ((length(file_name) <= 300)),
    CONSTRAINT credential_private_file_type_check CHECK ((length(file_type) <= 120)),
    CONSTRAINT credential_private_number_check CHECK ((length(number) <= 80))
);

ALTER TABLE hr.credential_private FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE hr.credential_private IS 'resource=hr.credential_private';
ALTER TABLE hr.credential_private ADD CONSTRAINT credential_private_pkey PRIMARY KEY (credential_id);
CREATE INDEX credential_private_file ON hr.credential_private USING btree (file_id) WHERE (file_id IS NOT NULL);
ALTER TABLE hr.credential_private ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON hr.credential_private USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr.credential_private'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr.credential_private'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER credential_private_guard BEFORE DELETE OR UPDATE ON hr.credential_private FOR EACH ROW EXECUTE FUNCTION hr.credential_private_guard();
ALTER TABLE hr.credential_private ADD CONSTRAINT credential_private_file_id_fkey FOREIGN KEY (tenant_id, file_id) REFERENCES core.files(tenant_id, id);
ALTER TABLE hr.credential_private ADD CONSTRAINT credential_private_tenant_id_credential_id_fkey FOREIGN KEY (tenant_id, credential_id) REFERENCES hr.credentials(tenant_id, id);
ALTER TABLE hr.credential_private ADD CONSTRAINT credential_private_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE hr.credential_private ADD CONSTRAINT credential_private_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE hr.credential_private TO barista_app;
GRANT UPDATE(user_id) ON TABLE hr.credential_private TO barista_app;
GRANT UPDATE(file_id) ON TABLE hr.credential_private TO barista_app;
GRANT UPDATE(file_name) ON TABLE hr.credential_private TO barista_app;
GRANT UPDATE(file_type) ON TABLE hr.credential_private TO barista_app;

-- ── hr.employments ─────────────────────────────────────────────────────────
CREATE TABLE hr.employments (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    entity_id uuid,
    employee_code text NOT NULL,
    title text DEFAULT ''::text NOT NULL,
    started_on date NOT NULL,
    ended_on date,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT employments_check CHECK (((ended_on IS NULL) OR (ended_on >= started_on))),
    CONSTRAINT employments_employee_code_check CHECK ((btrim(employee_code) <> ''::text))
);

ALTER TABLE hr.employments FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE hr.employments IS 'resource=hr';
ALTER TABLE hr.employments ADD CONSTRAINT employments_code_one_person EXCLUDE USING gist (tenant_id WITH =, COALESCE(entity_id, '00000000-0000-0000-0000-000000000000'::uuid) WITH =, employee_code WITH =, party_id WITH <>);
ALTER TABLE hr.employments ADD CONSTRAINT employments_one_per_day EXCLUDE USING gist (tenant_id WITH =, party_id WITH =, COALESCE(entity_id, '00000000-0000-0000-0000-000000000000'::uuid) WITH =, daterange(started_on, ended_on, '[]'::text) WITH &&);
ALTER TABLE hr.employments ADD CONSTRAINT employments_pkey PRIMARY KEY (id);
ALTER TABLE hr.employments ADD CONSTRAINT employments_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX employments_code ON hr.employments USING btree (tenant_id, employee_code);
CREATE INDEX employments_party ON hr.employments USING btree (tenant_id, party_id, started_on);
ALTER TABLE hr.employments ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON hr.employments USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
CREATE TRIGGER employment_append_only BEFORE DELETE OR UPDATE ON hr.employments FOR EACH ROW EXECUTE FUNCTION hr.append_only('ended_on');
GRANT SELECT,INSERT ON TABLE hr.employments TO barista_app;
GRANT UPDATE(ended_on) ON TABLE hr.employments TO barista_app;

-- ── hr.terms ───────────────────────────────────────────────────────────────
CREATE TABLE hr.terms (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    user_id uuid,
    contract_kind text NOT NULL,
    term_months integer,
    effective_from date NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    insured_vnd bigint,
    work_region text,
    union_member boolean DEFAULT false NOT NULL,
    CONSTRAINT terms_check CHECK (((contract_kind = 'fixed_term'::text) = (term_months IS NOT NULL))),
    CONSTRAINT terms_contract_kind_check CHECK ((contract_kind = ANY (ARRAY['indefinite'::text, 'fixed_term'::text, 'probation'::text, 'service'::text]))),
    CONSTRAINT terms_insured_vnd_check CHECK (((insured_vnd IS NULL) OR (insured_vnd > 0))),
    CONSTRAINT terms_note_check CHECK ((length(note) <= 500)),
    CONSTRAINT terms_term_months_check CHECK (((term_months IS NULL) OR ((term_months >= 1) AND (term_months <= 36)))),
    CONSTRAINT terms_work_region_check CHECK (((work_region IS NULL) OR (work_region = ANY (ARRAY['I'::text, 'II'::text, 'III'::text, 'IV'::text]))))
);

ALTER TABLE hr.terms FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE hr.terms IS 'resource=hr.terms';
ALTER TABLE hr.terms ADD CONSTRAINT terms_pkey PRIMARY KEY (id);
ALTER TABLE hr.terms ADD CONSTRAINT terms_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE hr.terms ADD CONSTRAINT terms_tenant_id_party_id_effective_from_key UNIQUE (tenant_id, party_id, effective_from);
CREATE INDEX terms_party ON hr.terms USING btree (tenant_id, party_id, effective_from DESC);
ALTER TABLE hr.terms ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON hr.terms USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr.terms'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr.terms'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER terms_append_only BEFORE DELETE OR UPDATE ON hr.terms FOR EACH ROW EXECUTE FUNCTION hr.terms_append_only();
ALTER TABLE hr.terms ADD CONSTRAINT terms_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE hr.terms TO barista_app;

-- ── hr.dependants ──────────────────────────────────────────────────────────
CREATE TABLE hr.dependants (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    user_id uuid,
    name text NOT NULL,
    relation text NOT NULL,
    registered_from date NOT NULL,
    registered_to date,
    note text DEFAULT ''::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT dependants_check CHECK (((registered_to IS NULL) OR (registered_to >= registered_from))),
    CONSTRAINT dependants_name_check CHECK (((btrim(name) <> ''::text) AND (length(name) <= 120))),
    CONSTRAINT dependants_note_check CHECK ((length(note) <= 300)),
    CONSTRAINT dependants_relation_check CHECK ((relation = ANY (ARRAY['child'::text, 'spouse'::text, 'parent'::text, 'other'::text])))
);

ALTER TABLE hr.dependants FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE hr.dependants IS 'resource=hr.terms';
ALTER TABLE hr.dependants ADD CONSTRAINT dependants_pkey PRIMARY KEY (id);
ALTER TABLE hr.dependants ADD CONSTRAINT dependants_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE UNIQUE INDEX dependants_once ON hr.dependants USING btree (tenant_id, party_id, lower(btrim(name)), relation) WHERE (registered_to IS NULL);
CREATE INDEX dependants_party ON hr.dependants USING btree (tenant_id, party_id, registered_from);
ALTER TABLE hr.dependants ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON hr.dependants USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr.terms'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('hr.terms'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER dependants_guard BEFORE DELETE OR UPDATE ON hr.dependants FOR EACH ROW EXECUTE FUNCTION hr.dependants_guard();
ALTER TABLE hr.dependants ADD CONSTRAINT dependants_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE hr.dependants ADD CONSTRAINT dependants_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE hr.dependants TO barista_app;
GRANT UPDATE(registered_to) ON TABLE hr.dependants TO barista_app;
