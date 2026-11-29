-- module: pay
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA pay;
GRANT USAGE ON SCHEMA pay TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION pay.append_only() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
 RAISE EXCEPTION 'Sổ công / khoản lương / mức trả chỉ thêm: sửa = dòng mới (dòng đảo, phiên bản mới, mức từ ngày mới)';
END $$;

CREATE FUNCTION pay.runs_guard() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE free CONSTANT text[] := ARRAY['status', 'approval_id', 'approved_by', 'locked_at', 'posted_on'];
BEGIN
 IF TG_OP = 'DELETE' THEN
  IF OLD.status <> 'draft' THEN RAISE EXCEPTION 'Kỳ lương đã gửi duyệt / đã chốt: không xoá được' USING ERRCODE = 'restrict_violation'; END IF;
  RETURN OLD;
 END IF;
 IF OLD.status = 'locked' THEN
  RAISE EXCEPTION 'Kỳ lương đã chốt: không sửa — sửa sai bằng kỳ sau' USING ERRCODE = 'restrict_violation';
 END IF;
 IF OLD.status <> 'draft' AND (to_jsonb(NEW) - free) <> (to_jsonb(OLD) - free) THEN
  RAISE EXCEPTION 'Kỳ lương đã gửi duyệt: đầu vào đóng băng — rút về nháp để sửa' USING ERRCODE = 'restrict_violation';
 END IF;
 IF OLD.status <> 'draft' AND NEW.status <> 'draft' AND NEW.posted_on IS DISTINCT FROM OLD.posted_on THEN
  RAISE EXCEPTION 'Ngày hạch toán chốt lúc gửi duyệt — chỉ đổi khi rút kỳ về nháp' USING ERRCODE = 'restrict_violation';
 END IF;
 IF NEW.status <> OLD.status AND NOT ((OLD.status = 'draft' AND NEW.status = 'submitted') OR (OLD.status = 'submitted' AND NEW.status IN ('draft', 'locked'))) THEN
  RAISE EXCEPTION 'Chuyển trạng thái kỳ lương không hợp lệ: % → %', OLD.status, NEW.status USING ERRCODE = 'restrict_violation';
 END IF;
 IF NEW.status = 'locked' THEN
  IF NEW.posted_on IS DISTINCT FROM OLD.posted_on THEN
   RAISE EXCEPTION 'Chốt kỳ lương phải ghi đúng ngày hạch toán đã gửi duyệt' USING ERRCODE = 'restrict_violation';
  END IF;
  IF cardinality(NEW.approved_by) = 0 THEN
   RAISE EXCEPTION 'Chốt kỳ lương cần người duyệt' USING ERRCODE = 'restrict_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM pay.slips s WHERE s.tenant_id = NEW.tenant_id AND s.run_id = NEW.id AND s.user_id = ANY (NEW.approved_by)) THEN
   RAISE EXCEPTION 'Người duyệt có phiếu trong kỳ lương này — cần người khác duyệt (0150 §8)' USING ERRCODE = 'restrict_violation';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pay.slips s WHERE s.tenant_id = NEW.tenant_id AND s.run_id = NEW.id)
     OR EXISTS (SELECT 1 FROM pay.slips s WHERE s.tenant_id = NEW.tenant_id AND s.run_id = NEW.id AND (s.payable_id IS NULL OR s.held_reason <> '')) THEN
   RAISE EXCEPTION 'Chốt kỳ lương: kỳ rỗng hoặc còn phiếu chưa ghi nghĩa vụ' USING ERRCODE = 'restrict_violation';
  END IF;
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION pay.slip_child_guard() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE r record;
BEGIN
 IF TG_OP = 'UPDATE' THEN
  RAISE EXCEPTION 'Dòng phiếu lương không sửa' USING ERRCODE = 'restrict_violation';
 END IF;
 SELECT x.status, x.kind INTO r FROM pay.slips s JOIN pay.runs x ON x.tenant_id = s.tenant_id AND x.id = s.run_id
 WHERE s.tenant_id = coalesce(NEW.tenant_id, OLD.tenant_id) AND s.id = coalesce(NEW.slip_id, OLD.slip_id) FOR SHARE OF x;
 IF r.status IS DISTINCT FROM 'draft' THEN
  RAISE EXCEPTION 'Kỳ lương đã gửi duyệt / đã chốt: dòng phiếu không thêm / xoá được' USING ERRCODE = 'restrict_violation';
 END IF;
 IF TG_TABLE_NAME = 'slip_entries' AND TG_OP = 'INSERT' AND r.kind = 'shadow' THEN
  RAISE EXCEPTION 'Kỳ chạy bóng không giữ dòng công' USING ERRCODE = 'restrict_violation';
 END IF;
 RETURN coalesce(NEW, OLD);
END $$;

CREATE FUNCTION pay.slips_guard() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE r record;
BEGIN
 SELECT x.status, x.kind INTO r FROM pay.runs x WHERE x.tenant_id = coalesce(NEW.tenant_id, OLD.tenant_id) AND x.id = coalesce(NEW.run_id, OLD.run_id) FOR SHARE;
 IF TG_OP = 'UPDATE' THEN
  IF r.status = 'submitted' AND OLD.owner_id IS NULL AND OLD.payable_id IS NULL AND NEW.payable_id IS NOT NULL
     AND (to_jsonb(NEW) - ARRAY['owner_id', 'payable_id']) = (to_jsonb(OLD) - ARRAY['owner_id', 'payable_id']) THEN
   RETURN NEW;
  END IF;
  RAISE EXCEPTION 'Phiếu lương không sửa: tính lại kỳ nháp, hoặc sửa sai ở kỳ sau' USING ERRCODE = 'restrict_violation';
 END IF;
 IF r.status IS DISTINCT FROM 'draft' THEN
  RAISE EXCEPTION 'Kỳ lương đã gửi duyệt / đã chốt: phiếu không thêm / xoá được' USING ERRCODE = 'restrict_violation';
 END IF;
 IF TG_OP = 'INSERT' AND NEW.run_kind IS DISTINCT FROM r.kind THEN
  RAISE EXCEPTION 'Loại kỳ của phiếu khác loại kỳ' USING ERRCODE = 'restrict_violation';
 END IF;
 RETURN coalesce(NEW, OLD);
END $$;

CREATE FUNCTION pay.work_entries_self() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
 IF NEW.source IN ('pay.import', 'pay.manual') AND NEW.user_id IS NOT NULL AND (NEW.user_id = NEW.created_by OR NEW.user_id = ANY (NEW.approved_by)) THEN
  RAISE EXCEPTION 'Không ghi / duyệt khoản lương cho chính mình — nhờ người khác' USING ERRCODE = 'check_violation';
 END IF;
 IF NEW.source = 'pay.manual' AND cardinality(NEW.approved_by) = 0 THEN
  RAISE EXCEPTION 'Khoản nhập tay cần người duyệt' USING ERRCODE = 'check_violation';
 END IF;
 RETURN NEW;
END $$;

-- ── pay.components ─────────────────────────────────────────────────────────
CREATE TABLE pay.components (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    version integer NOT NULL,
    label text NOT NULL,
    kind text NOT NULL,
    calculator text NOT NULL,
    taxable boolean DEFAULT true NOT NULL,
    expense_account text DEFAULT ''::text NOT NULL,
    source text DEFAULT ''::text NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT components_calculator_known CHECK ((calculator = ANY (ARRAY['fixed'::text, 'prorata'::text, 'rate_x_qty'::text, 'overtime'::text, 'from_source'::text, 'manual'::text, 'advance_offset'::text]))),
    CONSTRAINT components_check1 CHECK (((calculator <> 'advance_offset'::text) OR ((kind = 'deduction'::text) AND (source <> ''::text)))),
    CONSTRAINT components_code_check CHECK ((code ~ '^[A-Z][A-Z0-9_]{1,29}$'::text)),
    CONSTRAINT components_earning_calculators CHECK (((calculator <> ALL (ARRAY['fixed'::text, 'prorata'::text, 'rate_x_qty'::text, 'overtime'::text, 'from_source'::text])) OR (kind = 'earning'::text))),
    CONSTRAINT components_kind_check CHECK ((kind = ANY (ARRAY['earning'::text, 'deduction'::text]))),
    CONSTRAINT components_label_check CHECK (((btrim(label) <> ''::text) AND (length(label) <= 120))),
    CONSTRAINT components_offset_has_no_account CHECK (((calculator = 'advance_offset'::text) OR (expense_account <> ''::text))),
    CONSTRAINT components_source_check CHECK ((source ~ '^[a-z_]{0,40}$'::text)),
    CONSTRAINT components_version_check CHECK ((version >= 1))
);

ALTER TABLE pay.components FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE pay.components IS 'resource=pay.policy';
ALTER TABLE pay.components ADD CONSTRAINT components_pkey PRIMARY KEY (id);
ALTER TABLE pay.components ADD CONSTRAINT components_tenant_id_code_version_key UNIQUE (tenant_id, code, version);
ALTER TABLE pay.components ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON pay.components USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('pay.policy'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('pay.policy'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
CREATE TRIGGER components_append_only BEFORE DELETE OR UPDATE ON pay.components FOR EACH ROW EXECUTE FUNCTION pay.append_only();
ALTER TABLE pay.components ADD CONSTRAINT components_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE pay.components TO barista_app;

-- ── pay.entry_requests ─────────────────────────────────────────────────────
CREATE TABLE pay.entry_requests (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    component text NOT NULL,
    amount_vnd bigint NOT NULL,
    work_date date NOT NULL,
    reason text NOT NULL,
    status text DEFAULT 'requested'::text NOT NULL,
    approval_id uuid,
    entry_id uuid,
    requested_by uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT entry_requests_amount_vnd_check CHECK ((amount_vnd > 0)),
    CONSTRAINT entry_requests_component_check CHECK ((component ~ '^[A-Z][A-Z0-9_]{1,29}$'::text)),
    CONSTRAINT entry_requests_reason_check CHECK (((btrim(reason) <> ''::text) AND (length(reason) <= 500))),
    CONSTRAINT entry_requests_status_check CHECK ((status = ANY (ARRAY['requested'::text, 'recorded'::text, 'rejected'::text])))
);

ALTER TABLE pay.entry_requests FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE pay.entry_requests IS 'resource=pay';
ALTER TABLE pay.entry_requests ADD CONSTRAINT entry_requests_pkey PRIMARY KEY (id);
ALTER TABLE pay.entry_requests ADD CONSTRAINT entry_requests_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE pay.entry_requests ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON pay.entry_requests USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('pay'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('pay'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE pay.entry_requests ADD CONSTRAINT entry_requests_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE pay.entry_requests TO barista_app;
GRANT UPDATE(status) ON TABLE pay.entry_requests TO barista_app;
GRANT UPDATE(approval_id) ON TABLE pay.entry_requests TO barista_app;
GRANT UPDATE(entry_id) ON TABLE pay.entry_requests TO barista_app;

-- ── pay.rates ──────────────────────────────────────────────────────────────
CREATE TABLE pay.rates (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    component text NOT NULL,
    unit text NOT NULL,
    role_key text DEFAULT ''::text NOT NULL,
    party_id uuid,
    amount_vnd bigint NOT NULL,
    effective_from date NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT rates_amount_vnd_check CHECK ((amount_vnd >= 0)),
    CONSTRAINT rates_check CHECK (((unit <> 'month'::text) OR (party_id IS NOT NULL))),
    CONSTRAINT rates_component_check CHECK ((component ~ '^[A-Z][A-Z0-9_]{1,29}$'::text)),
    CONSTRAINT rates_note_check CHECK ((length(note) <= 300)),
    CONSTRAINT rates_role_key_check CHECK ((role_key ~ '^[a-z0-9_.]{0,60}$'::text)),
    CONSTRAINT rates_unit_check CHECK ((unit = ANY (ARRAY['session'::text, 'hour'::text, 'shift'::text, 'day'::text, 'piece'::text, 'month'::text])))
);

ALTER TABLE pay.rates FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE pay.rates IS 'resource=pay.policy';
ALTER TABLE pay.rates ADD CONSTRAINT rates_pkey PRIMARY KEY (id);
CREATE INDEX rates_pick ON pay.rates USING btree (tenant_id, unit, effective_from);
ALTER TABLE pay.rates ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON pay.rates USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('pay.policy'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('pay.policy'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
CREATE TRIGGER rates_append_only BEFORE DELETE OR UPDATE ON pay.rates FOR EACH ROW EXECUTE FUNCTION pay.append_only();
ALTER TABLE pay.rates ADD CONSTRAINT rates_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE pay.rates TO barista_app;

-- ── pay.runs ───────────────────────────────────────────────────────────────
CREATE TABLE pay.runs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    entity_id uuid NOT NULL,
    period date NOT NULL,
    pay_date date NOT NULL,
    kind text NOT NULL,
    seq integer NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    submission integer DEFAULT 0 NOT NULL,
    approval_id uuid,
    approved_by uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    posted_on date,
    locked_at timestamp with time zone,
    computed_at timestamp with time zone,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT runs_check CHECK (((kind <> 'shadow'::text) OR (status = 'draft'::text))),
    CONSTRAINT runs_check1 CHECK (((status = 'locked'::text) = (locked_at IS NOT NULL))),
    CONSTRAINT runs_check2 CHECK (((status = 'draft'::text) = (posted_on IS NULL))),
    CONSTRAINT runs_kind_check CHECK ((kind = ANY (ARRAY['regular'::text, 'offcycle'::text, 'correction'::text, 'shadow'::text]))),
    CONSTRAINT runs_period_check CHECK ((EXTRACT(day FROM period) = (1)::numeric)),
    CONSTRAINT runs_seq_check CHECK ((seq >= 1)),
    CONSTRAINT runs_status_check CHECK ((status = ANY (ARRAY['draft'::text, 'submitted'::text, 'locked'::text])))
);

ALTER TABLE pay.runs FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE pay.runs IS 'resource=pay';
ALTER TABLE pay.runs ADD CONSTRAINT runs_pkey PRIMARY KEY (id);
ALTER TABLE pay.runs ADD CONSTRAINT runs_tenant_id_entity_id_period_kind_seq_key UNIQUE (tenant_id, entity_id, period, kind, seq);
ALTER TABLE pay.runs ADD CONSTRAINT runs_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE UNIQUE INDEX runs_one_open ON pay.runs USING btree (tenant_id, entity_id) WHERE ((kind = 'regular'::text) AND (status <> 'locked'::text));
ALTER TABLE pay.runs ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON pay.runs USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('pay'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('pay'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
CREATE TRIGGER runs_guard BEFORE DELETE OR UPDATE ON pay.runs FOR EACH ROW EXECUTE FUNCTION pay.runs_guard();
ALTER TABLE pay.runs ADD CONSTRAINT runs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE pay.runs TO barista_app;

-- ── pay.slips ──────────────────────────────────────────────────────────────
CREATE TABLE pay.slips (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    run_id uuid NOT NULL,
    run_kind text NOT NULL,
    party_id uuid NOT NULL,
    user_id uuid,
    owner_id uuid,
    entity_id uuid NOT NULL,
    period date NOT NULL,
    pay_date date NOT NULL,
    name text NOT NULL,
    gross_vnd bigint NOT NULL,
    deductions_vnd bigint NOT NULL,
    net_vnd bigint NOT NULL,
    held_reason text DEFAULT ''::text NOT NULL,
    unverified text[] DEFAULT '{}'::text[] NOT NULL,
    inputs jsonb NOT NULL,
    inputs_hash text NOT NULL,
    payable_id uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    figures jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT slips_check CHECK (((run_kind <> 'shadow'::text) OR ((owner_id IS NULL) AND (payable_id IS NULL)))),
    CONSTRAINT slips_check1 CHECK (((owner_id IS NULL) OR (owner_id = user_id))),
    CONSTRAINT slips_check2 CHECK ((net_vnd = (gross_vnd - deductions_vnd))),
    CONSTRAINT slips_figures_check CHECK ((jsonb_typeof(figures) = 'object'::text)),
    CONSTRAINT slips_inputs_hash_check CHECK ((length(inputs_hash) = 64))
);

ALTER TABLE pay.slips FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE pay.slips IS 'resource=pay.slips';
ALTER TABLE pay.slips ADD CONSTRAINT slips_pkey PRIMARY KEY (id);
ALTER TABLE pay.slips ADD CONSTRAINT slips_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE pay.slips ADD CONSTRAINT slips_tenant_id_run_id_party_id_key UNIQUE (tenant_id, run_id, party_id);
CREATE INDEX slips_owner ON pay.slips USING btree (tenant_id, owner_id, pay_date DESC) WHERE (owner_id IS NOT NULL);
CREATE INDEX slips_party_pay_month ON pay.slips USING btree (tenant_id, party_id, pay_date) WHERE (payable_id IS NOT NULL);
ALTER TABLE pay.slips ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON pay.slips USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('pay.slips'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('pay.slips'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER slips_guard BEFORE INSERT OR DELETE OR UPDATE ON pay.slips FOR EACH ROW EXECUTE FUNCTION pay.slips_guard();
ALTER TABLE pay.slips ADD CONSTRAINT slips_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES core.users(id);
ALTER TABLE pay.slips ADD CONSTRAINT slips_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE pay.slips ADD CONSTRAINT slips_tenant_id_run_id_fkey FOREIGN KEY (tenant_id, run_id) REFERENCES pay.runs(tenant_id, id);
ALTER TABLE pay.slips ADD CONSTRAINT slips_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT,DELETE ON TABLE pay.slips TO barista_app;
GRANT UPDATE(owner_id) ON TABLE pay.slips TO barista_app;
GRANT UPDATE(payable_id) ON TABLE pay.slips TO barista_app;

-- ── pay.slip_lines ─────────────────────────────────────────────────────────
CREATE TABLE pay.slip_lines (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    slip_id uuid NOT NULL,
    seq integer NOT NULL,
    component text NOT NULL,
    label text NOT NULL,
    kind text NOT NULL,
    amount_vnd bigint NOT NULL,
    basis text DEFAULT ''::text NOT NULL,
    rule_ref text NOT NULL,
    account text DEFAULT ''::text NOT NULL,
    unverified boolean DEFAULT false NOT NULL,
    CONSTRAINT slip_lines_amount_vnd_check CHECK ((amount_vnd >= 0)),
    CONSTRAINT slip_lines_kind_known CHECK ((kind = ANY (ARRAY['earning'::text, 'deduction'::text, 'withholding'::text, 'offset'::text, 'employer'::text]))),
    CONSTRAINT slip_lines_rule_ref_check CHECK ((btrim(rule_ref) <> ''::text))
);

ALTER TABLE pay.slip_lines FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE pay.slip_lines IS 'parent=pay.slips';
ALTER TABLE pay.slip_lines ADD CONSTRAINT slip_lines_pkey PRIMARY KEY (id);
ALTER TABLE pay.slip_lines ADD CONSTRAINT slip_lines_tenant_id_slip_id_seq_key UNIQUE (tenant_id, slip_id, seq);
ALTER TABLE pay.slip_lines ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON pay.slip_lines USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM pay.slips p
  WHERE (p.id = slip_lines.slip_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM pay.slips p
  WHERE (p.id = slip_lines.slip_id)))));
CREATE TRIGGER slip_lines_guard BEFORE INSERT OR DELETE OR UPDATE ON pay.slip_lines FOR EACH ROW EXECUTE FUNCTION pay.slip_child_guard();
ALTER TABLE pay.slip_lines ADD CONSTRAINT slip_lines_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE pay.slip_lines ADD CONSTRAINT slip_lines_tenant_id_slip_id_fkey FOREIGN KEY (tenant_id, slip_id) REFERENCES pay.slips(tenant_id, id);
GRANT SELECT,INSERT,DELETE ON TABLE pay.slip_lines TO barista_app;

-- ── pay.work_entries ───────────────────────────────────────────────────────
CREATE TABLE pay.work_entries (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    user_id uuid,
    entity_id uuid NOT NULL,
    work_date date NOT NULL,
    kind text NOT NULL,
    unit text DEFAULT ''::text NOT NULL,
    quantity numeric(12,4) DEFAULT 0 NOT NULL,
    amount_vnd bigint,
    component text DEFAULT ''::text NOT NULL,
    role_key text DEFAULT ''::text NOT NULL,
    source text NOT NULL,
    source_ref text NOT NULL,
    key text NOT NULL,
    reverses_id uuid,
    evidence jsonb DEFAULT '{}'::jsonb NOT NULL,
    payload jsonb NOT NULL,
    approved_by uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT work_entries_check CHECK (((kind = 'qty'::text) = (unit <> ''::text))),
    CONSTRAINT work_entries_check1 CHECK ((((kind = 'qty'::text) AND (amount_vnd IS NULL) AND (quantity <> (0)::numeric)) OR ((kind = 'amount'::text) AND (amount_vnd IS NOT NULL) AND (amount_vnd <> 0) AND (quantity = (0)::numeric)))),
    CONSTRAINT work_entries_component_check CHECK ((component ~ '^([A-Z][A-Z0-9_]{1,29})?$'::text)),
    CONSTRAINT work_entries_evidence_check CHECK ((jsonb_typeof(evidence) = 'object'::text)),
    CONSTRAINT work_entries_key_check CHECK (((btrim(key) <> ''::text) AND (length(key) <= 300))),
    CONSTRAINT work_entries_kind_check CHECK ((kind = ANY (ARRAY['qty'::text, 'amount'::text]))),
    CONSTRAINT work_entries_role_key_check CHECK ((role_key ~ '^[a-z0-9_.]{0,60}$'::text)),
    CONSTRAINT work_entries_source_check CHECK ((source ~ '^[a-z_]+\.[a-z_]+$'::text)),
    CONSTRAINT work_entries_source_ref_check CHECK ((btrim(source_ref) <> ''::text)),
    CONSTRAINT work_entries_unit_check CHECK ((unit = ANY (ARRAY[''::text, 'session'::text, 'hour'::text, 'shift'::text, 'day'::text, 'piece'::text])))
);

ALTER TABLE pay.work_entries FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE pay.work_entries IS 'resource=pay';
ALTER TABLE pay.work_entries ADD CONSTRAINT work_entries_pkey PRIMARY KEY (id);
ALTER TABLE pay.work_entries ADD CONSTRAINT work_entries_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE pay.work_entries ADD CONSTRAINT work_entries_tenant_id_key_key UNIQUE (tenant_id, key);
ALTER TABLE pay.work_entries ADD CONSTRAINT work_entries_tenant_id_reverses_id_key UNIQUE (tenant_id, reverses_id);
CREATE INDEX work_entries_open ON pay.work_entries USING btree (tenant_id, entity_id, work_date);
CREATE INDEX work_entries_party ON pay.work_entries USING btree (tenant_id, party_id, work_date DESC);
ALTER TABLE pay.work_entries ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON pay.work_entries USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('pay'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('pay'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER work_entries_append_only BEFORE DELETE OR UPDATE ON pay.work_entries FOR EACH ROW EXECUTE FUNCTION pay.append_only();
CREATE TRIGGER work_entries_self BEFORE INSERT ON pay.work_entries FOR EACH ROW EXECUTE FUNCTION pay.work_entries_self();
ALTER TABLE pay.work_entries ADD CONSTRAINT work_entries_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE pay.work_entries ADD CONSTRAINT work_entries_tenant_id_reverses_id_fkey FOREIGN KEY (tenant_id, reverses_id) REFERENCES pay.work_entries(tenant_id, id);
ALTER TABLE pay.work_entries ADD CONSTRAINT work_entries_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE pay.work_entries TO barista_app;

-- ── pay.slip_entries ───────────────────────────────────────────────────────
CREATE TABLE pay.slip_entries (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    slip_id uuid NOT NULL,
    entry_id uuid NOT NULL
);

ALTER TABLE pay.slip_entries FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE pay.slip_entries IS 'parent=pay.slips';
ALTER TABLE pay.slip_entries ADD CONSTRAINT slip_entries_pkey PRIMARY KEY (id);
ALTER TABLE pay.slip_entries ADD CONSTRAINT slip_entries_tenant_id_entry_id_key UNIQUE (tenant_id, entry_id);
CREATE INDEX slip_entries_slip ON pay.slip_entries USING btree (tenant_id, slip_id);
ALTER TABLE pay.slip_entries ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON pay.slip_entries USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM pay.slips p
  WHERE (p.id = slip_entries.slip_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM pay.slips p
  WHERE (p.id = slip_entries.slip_id)))));
CREATE TRIGGER slip_entries_guard BEFORE INSERT OR DELETE OR UPDATE ON pay.slip_entries FOR EACH ROW EXECUTE FUNCTION pay.slip_child_guard();
ALTER TABLE pay.slip_entries ADD CONSTRAINT slip_entries_tenant_id_entry_id_fkey FOREIGN KEY (tenant_id, entry_id) REFERENCES pay.work_entries(tenant_id, id);
ALTER TABLE pay.slip_entries ADD CONSTRAINT slip_entries_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE pay.slip_entries ADD CONSTRAINT slip_entries_tenant_id_slip_id_fkey FOREIGN KEY (tenant_id, slip_id) REFERENCES pay.slips(tenant_id, id);
GRANT SELECT,INSERT,DELETE ON TABLE pay.slip_entries TO barista_app;
