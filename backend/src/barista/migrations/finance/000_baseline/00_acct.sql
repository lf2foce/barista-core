-- module: acct
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA acct;
GRANT USAGE ON SCHEMA acct TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION acct.bill_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Phiếu chi phí chỉ thêm — không xoá (huỷ bằng bút toán đảo)';
    END IF;
    IF OLD.cancelled_on IS NOT NULL
       OR NEW.cancelled_on IS NULL
       OR (to_jsonb(NEW) - ARRAY['cancelled_on', 'cancelled_by', 'cancel_reason', 'cancel_journal_id'])
          IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['cancelled_on', 'cancelled_by', 'cancel_reason', 'cancel_journal_id']) THEN
        RAISE EXCEPTION 'Phiếu chi phí chỉ thêm — chỉ được ghi huỷ một lần';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION acct.bill_line_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    RAISE EXCEPTION 'Dòng phiếu chi phí chỉ thêm — không sửa / xoá (huỷ cả phiếu bằng bút toán đảo)';
END $$;

CREATE FUNCTION acct.check_allocation_party() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE p acct.payables; x acct.payouts; BEGIN
 SELECT * INTO p FROM acct.payables WHERE tenant_id=NEW.tenant_id AND id=NEW.payable_id;
 SELECT * INTO x FROM acct.payouts WHERE tenant_id=NEW.tenant_id AND id=NEW.payout_id;
 IF p.id IS NULL OR x.id IS NULL OR x.kind <> 'payout' OR p.party_id IS DISTINCT FROM x.party_id OR p.entity_id IS DISTINCT FROM x.entity_id THEN
   RAISE EXCEPTION 'Phân bổ khác người nhận hoặc pháp nhân'; END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION acct.check_offset_party() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE p acct.payables; a acct.payables; BEGIN
 SELECT * INTO p FROM acct.payables WHERE tenant_id=NEW.tenant_id AND id=NEW.payable_id;
 SELECT * INTO a FROM acct.payables WHERE tenant_id=NEW.tenant_id AND id=NEW.advance_id;
 IF p.id IS NULL OR a.id IS NULL OR p.kind<>'payable' OR a.kind<>'advance' OR p.party_id<>a.party_id OR p.entity_id<>a.entity_id
 THEN RAISE EXCEPTION 'Cấn ứng khác người nhận/pháp nhân hoặc sai loại'; END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION acct.immutable_payable() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
 IF TG_OP='UPDATE' AND OLD.journal_id IS NULL AND NEW.journal_id IS NOT NULL
    AND (to_jsonb(OLD)-'journal_id')=(to_jsonb(NEW)-'journal_id') THEN RETURN NEW; END IF;
 RAISE EXCEPTION 'Nghĩa vụ chỉ thêm; sửa bằng điều chỉnh';
END $$;

CREATE FUNCTION acct.immutable_settlement_fact() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
 RAISE EXCEPTION 'Phân bổ/điều chỉnh chỉ thêm'; END $$;

CREATE FUNCTION acct.opening_line_frozen() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
    IF OLD.batch_id IS NOT NULL THEN RAISE EXCEPTION 'Dòng đầu kỳ đã ghi sổ — sửa bằng đảo lô (mở kỳ có duyệt)'; END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;

CREATE FUNCTION acct.payment_reversal_cap() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE paid BIGINT; done BIGINT;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended('acct.payment_reversal:' || NEW.payment_id::text, 0));
  SELECT amount_vnd INTO paid FROM acct.payments WHERE id = NEW.payment_id;
  SELECT coalesce(sum(amount_vnd), 0) INTO done FROM acct.corrections WHERE payment_id = NEW.payment_id;
  IF paid IS NULL OR done + NEW.amount_vnd > paid THEN
    RAISE EXCEPTION 'Đảo vượt số của phiếu thu' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION acct.protect_payout() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE moving CONSTANT TEXT[] := ARRAY['status', 'bank_ref', 'transferred_on', 'status_note', 'approval_id', 'decided_at'];
BEGIN
 IF (to_jsonb(OLD) - moving) <> (to_jsonb(NEW) - moving)
 THEN RAISE EXCEPTION 'Không sửa bên nhận/số tiền/căn cứ lệnh chi'; END IF;
 IF NEW.status <> 'transferred' AND (NEW.bank_ref <> OLD.bank_ref OR NEW.transferred_on IS DISTINCT FROM OLD.transferred_on)
 THEN RAISE EXCEPTION 'Chuyển trạng thái lệnh chi không hợp lệ'; END IF;
 IF OLD.kind = 'payout' THEN
  IF OLD.status NOT IN ('pending_transfer', 'unknown') OR (OLD.status = 'unknown' AND NEW.status NOT IN ('transferred', 'cancelled'))
  THEN RAISE EXCEPTION 'Chuyển trạng thái lệnh chi không hợp lệ'; END IF;
  IF OLD.status = 'unknown' AND NEW.status = 'cancelled' AND (btrim(NEW.status_note) = '' OR NEW.status_note = OLD.status_note)
  THEN RAISE EXCEPTION 'Huỷ lệnh đang tra soát cần ghi kết quả tra soát'; END IF;
 ELSE
  IF NOT ((OLD.status = 'requested' AND NEW.status IN ('requested', 'pending_transfer', 'rejected'))
          OR (OLD.status = 'pending_transfer' AND NEW.status = 'transferred'))
  THEN RAISE EXCEPTION 'Chuyển trạng thái lệnh chi không hợp lệ'; END IF;
  IF (OLD.approval_id IS NOT NULL AND NEW.approval_id IS DISTINCT FROM OLD.approval_id)
     OR (OLD.decided_at IS NOT NULL AND NEW.decided_at IS DISTINCT FROM OLD.decided_at)
     OR (NEW.status = 'requested' AND NEW.decided_at IS NOT NULL)
  THEN RAISE EXCEPTION 'Không sửa phiếu duyệt / lúc quyết của lệnh chi trả'; END IF;
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION acct.receivable_issued_facts() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.issued_amount_vnd := NEW.amount_vnd;   -- số lúc lập = đúng số được chèn, bên chèn không tự đặt khác
        NEW.issued_fee_vnd := NEW.fee_vnd;
    ELSIF NEW.issued_amount_vnd IS DISTINCT FROM OLD.issued_amount_vnd OR NEW.issued_fee_vnd IS DISTINCT FROM OLD.issued_fee_vnd THEN
        RAISE EXCEPTION 'Số lúc lập của khoản phải thu không sửa được — điều chỉnh bằng giấy báo có';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION acct.request_hash(request jsonb) RETURNS text
    LANGUAGE sql IMMUTABLE PARALLEL SAFE
    AS $$ SELECT encode(sha256(convert_to(request::text, 'UTF8')), 'hex') $$;

COMMENT ON FUNCTION acct.request_hash(request jsonb) IS 'Dấu vân tay của một yêu cầu ghi tiền (dạng chuẩn của jsonb) — so chống lặp mà không lưu lại yêu cầu (ADR 0269)';
GRANT ALL ON FUNCTION acct.request_hash(request jsonb) TO barista_app;

CREATE FUNCTION acct.vat_invoice_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Hoá đơn GTGT chỉ thêm — không xoá (huỷ bằng bút toán đảo)';
    END IF;
    IF OLD.cancelled_on IS NOT NULL
       OR NEW.cancelled_on IS NULL
       OR (to_jsonb(NEW) - ARRAY['cancelled_on', 'cancelled_by', 'cancel_reason', 'cancel_journal_id'])
          IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['cancelled_on', 'cancelled_by', 'cancel_reason', 'cancel_journal_id']) THEN
        RAISE EXCEPTION 'Hoá đơn GTGT chỉ thêm — chỉ được ghi huỷ một lần';
    END IF;
    RETURN NEW;
END $$;

-- ── acct.account_map ───────────────────────────────────────────────────────
CREATE TABLE acct.account_map (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    ledger_prefix text NOT NULL,
    misa_account text NOT NULL,
    label text DEFAULT ''::text NOT NULL,
    CONSTRAINT account_map_misa_account_check CHECK ((misa_account ~ '^[0-9]{3,8}$'::text))
);

ALTER TABLE acct.account_map FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.account_map IS 'resource=acct';
ALTER TABLE acct.account_map ADD CONSTRAINT account_map_pkey PRIMARY KEY (tenant_id, ledger_prefix);
ALTER TABLE acct.account_map ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.account_map USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE acct.account_map ADD CONSTRAINT account_map_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE acct.account_map TO barista_app;

-- ── acct.bank_accounts ─────────────────────────────────────────────────────
CREATE TABLE acct.bank_accounts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    label text NOT NULL,
    bank text DEFAULT ''::text NOT NULL,
    account_no text DEFAULT ''::text NOT NULL,
    entity_id uuid NOT NULL,
    columns jsonb DEFAULT '{}'::jsonb NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    on_papers boolean DEFAULT false NOT NULL,
    CONSTRAINT bank_accounts_account_no_check CHECK ((account_no ~ '^[0-9]{0,30}$'::text)),
    CONSTRAINT bank_accounts_code_check CHECK ((code ~ '^[A-Z0-9][A-Z0-9_-]{1,29}$'::text)),
    CONSTRAINT bank_accounts_columns_check CHECK ((jsonb_typeof(columns) = 'object'::text)),
    CONSTRAINT bank_accounts_label_check CHECK ((btrim(label) <> ''::text))
);

ALTER TABLE acct.bank_accounts FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.bank_accounts IS 'resource=acct';
ALTER TABLE acct.bank_accounts ADD CONSTRAINT bank_accounts_pkey PRIMARY KEY (id);
ALTER TABLE acct.bank_accounts ADD CONSTRAINT bank_accounts_tenant_id_code_key UNIQUE (tenant_id, code);
ALTER TABLE acct.bank_accounts ADD CONSTRAINT bank_accounts_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE UNIQUE INDEX uq_bank_accounts_no ON acct.bank_accounts USING btree (tenant_id, account_no) WHERE (account_no <> ''::text);
CREATE UNIQUE INDEX uq_bank_accounts_on_papers ON acct.bank_accounts USING btree (tenant_id, entity_id) WHERE on_papers;
ALTER TABLE acct.bank_accounts ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.bank_accounts USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
CREATE TRIGGER t_bank_accounts_entity BEFORE INSERT ON acct.bank_accounts FOR EACH ROW EXECUTE FUNCTION core.fill_entity();
ALTER TABLE acct.bank_accounts ADD CONSTRAINT bank_accounts_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE acct.bank_accounts ADD CONSTRAINT bank_accounts_entity_id_fkey FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id);
ALTER TABLE acct.bank_accounts ADD CONSTRAINT bank_accounts_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE acct.bank_accounts TO barista_app;

-- ── acct.bank_lines ────────────────────────────────────────────────────────
CREATE TABLE acct.bank_lines (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    received_on date NOT NULL,
    amount_vnd bigint NOT NULL,
    memo text DEFAULT ''::text NOT NULL,
    payer text DEFAULT ''::text NOT NULL,
    bank_ref text DEFAULT ''::text NOT NULL,
    source text DEFAULT 'excel'::text NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    decided_by uuid,
    decided_at timestamp with time zone,
    allocated_vnd bigint DEFAULT 0 NOT NULL,
    accepted_at timestamp with time zone,
    entity_id uuid NOT NULL,
    bank_account_id uuid,
    deducted_vnd bigint DEFAULT 0 NOT NULL,
    direction text DEFAULT 'in'::text NOT NULL,
    CONSTRAINT bank_lines_allocated_check CHECK (((allocated_vnd >= 0) AND (allocated_vnd <= (amount_vnd + deducted_vnd)))),
    CONSTRAINT bank_lines_amount_vnd_check CHECK ((amount_vnd > 0)),
    CONSTRAINT bank_lines_check CHECK (((status = 'applied'::text) = (allocated_vnd = (amount_vnd + deducted_vnd)))),
    CONSTRAINT bank_lines_deducted_vnd_check CHECK ((deducted_vnd >= 0)),
    CONSTRAINT bank_lines_direction_check CHECK ((direction = ANY (ARRAY['in'::text, 'out'::text]))),
    CONSTRAINT bank_lines_out_check CHECK (((direction = 'in'::text) OR ((allocated_vnd = 0) AND (deducted_vnd = 0) AND (accepted_at IS NULL) AND (status = ANY (ARRAY['open'::text, 'ignored'::text])) AND ((status <> 'ignored'::text) OR (btrim(note) <> ''::text))))),
    CONSTRAINT bank_lines_source_check CHECK ((source = ANY (ARRAY['excel'::text, 'image'::text, 'manual'::text]))),
    CONSTRAINT bank_lines_status_check CHECK ((status = ANY (ARRAY['open'::text, 'applied'::text, 'ignored'::text])))
);

ALTER TABLE acct.bank_lines FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.bank_lines IS 'resource=acct';
COMMENT ON COLUMN acct.bank_lines.received_on IS 'Ngày giao dịch trên sao kê (tiền về / tiền ra)';
COMMENT ON COLUMN acct.bank_lines.payer IS 'Bên đối ứng ghi trên sao kê: bên chuyển (in) / bên nhận (out)';
COMMENT ON COLUMN acct.bank_lines.deducted_vnd IS 'Phần bên trả giữ lại (phí, tiền đã hoàn khách) = tổng acct.line_deductions; dòng phân bổ được amount_vnd + deducted_vnd (0217)';
COMMENT ON COLUMN acct.bank_lines.direction IS 'in = tiền vào (đối soát khoản phải thu, phân bổ, ghi sổ); out = tiền ra (chỉ đối chiếu với lệnh chi đã ghi)';
ALTER TABLE acct.bank_lines ADD CONSTRAINT bank_lines_pkey PRIMARY KEY (id);
ALTER TABLE acct.bank_lines ADD CONSTRAINT bank_lines_tenant_id_id UNIQUE (tenant_id, id);
CREATE INDEX idx_bank_lines_account ON acct.bank_lines USING btree (tenant_id, direction, bank_account_id, received_on);
CREATE INDEX idx_bank_lines_open ON acct.bank_lines USING btree (tenant_id, received_on) WHERE ((status = 'open'::text) AND (direction = 'in'::text));
CREATE INDEX idx_bank_lines_out_day ON acct.bank_lines USING btree (tenant_id, received_on) WHERE (direction = 'out'::text);
CREATE INDEX idx_bank_lines_partial ON acct.bank_lines USING btree (tenant_id) WHERE ((status = 'open'::text) AND (allocated_vnd > 0) AND (direction = 'in'::text));
CREATE UNIQUE INDEX uq_bank_lines_ref ON acct.bank_lines USING btree (tenant_id, direction, bank_ref) WHERE (bank_ref <> ''::text);
ALTER TABLE acct.bank_lines ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.bank_lines USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
CREATE TRIGGER t_bank_lines_entity BEFORE INSERT ON acct.bank_lines FOR EACH ROW EXECUTE FUNCTION core.fill_entity();
ALTER TABLE acct.bank_lines ADD CONSTRAINT bank_lines_bank_account_id_fkey FOREIGN KEY (tenant_id, bank_account_id) REFERENCES acct.bank_accounts(tenant_id, id);
ALTER TABLE acct.bank_lines ADD CONSTRAINT bank_lines_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE acct.bank_lines ADD CONSTRAINT bank_lines_decided_by_fkey FOREIGN KEY (decided_by) REFERENCES core.users(id);
ALTER TABLE acct.bank_lines ADD CONSTRAINT bank_lines_entity_id_fkey FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id);
ALTER TABLE acct.bank_lines ADD CONSTRAINT bank_lines_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE acct.bank_lines TO barista_app;

-- ── acct.bills ─────────────────────────────────────────────────────────────
CREATE TABLE acct.bills (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    entity_id uuid NOT NULL,
    supplier_id uuid,
    supplier_name text DEFAULT ''::text NOT NULL,
    supplier_key text DEFAULT ''::text NOT NULL,
    doc_no text DEFAULT ''::text NOT NULL,
    ref text DEFAULT ''::text NOT NULL,
    natural_key text,
    fingerprint text NOT NULL,
    bill_on date NOT NULL,
    mode text NOT NULL,
    pay_account text DEFAULT ''::text NOT NULL,
    bank_account_id uuid,
    bank_ref text DEFAULT ''::text NOT NULL,
    due_on date,
    memo text DEFAULT ''::text NOT NULL,
    total_vnd bigint NOT NULL,
    vat_vnd bigint DEFAULT 0 NOT NULL,
    input_vnd bigint DEFAULT 0 NOT NULL,
    vat_treatment text NOT NULL,
    vat_note text DEFAULT ''::text NOT NULL,
    rule_refs text[] DEFAULT '{}'::text[] NOT NULL,
    payable_id uuid,
    journal_id uuid NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    cancelled_on date,
    cancelled_by uuid,
    cancel_reason text DEFAULT ''::text NOT NULL,
    cancel_journal_id uuid,
    transferred_from_id uuid,
    CONSTRAINT bills_check CHECK (((mode = 'payable'::text) = (payable_id IS NOT NULL))),
    CONSTRAINT bills_check1 CHECK (((mode = 'payable'::text) OR (pay_account ~ '^cash:[a-z_]+$'::text))),
    CONSTRAINT bills_check2 CHECK (((mode = 'paid'::text) OR (supplier_id IS NOT NULL))),
    CONSTRAINT bills_check3 CHECK (((input_vnd <= vat_vnd) AND (vat_vnd < total_vnd))),
    CONSTRAINT bills_check4 CHECK (((vat_treatment = 'input'::text) = (input_vnd > 0))),
    CONSTRAINT bills_check5 CHECK (((vat_treatment <> 'none'::text) OR (vat_vnd = 0))),
    CONSTRAINT bills_check6 CHECK (((cancelled_on IS NULL) OR ((btrim(cancel_reason) <> ''::text) AND (cancelled_on >= bill_on)))),
    CONSTRAINT bills_input_vnd_check CHECK ((input_vnd >= 0)),
    CONSTRAINT bills_mode_check CHECK ((mode = ANY (ARRAY['payable'::text, 'paid'::text]))),
    CONSTRAINT bills_total_vnd_check CHECK ((total_vnd > 0)),
    CONSTRAINT bills_transferred_not_self CHECK (((transferred_from_id IS NULL) OR (transferred_from_id <> id))),
    CONSTRAINT bills_vat_treatment_check CHECK ((vat_treatment = ANY (ARRAY['none'::text, 'input'::text, 'in_cost'::text]))),
    CONSTRAINT bills_vat_vnd_check CHECK ((vat_vnd >= 0))
);

ALTER TABLE acct.bills FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.bills IS 'resource=acct';
COMMENT ON COLUMN acct.bills.transferred_from_id IS 'Phiếu cũ mà phiếu này thay thế khi chuyển pháp nhân (đảo ở pháp nhân cũ, ghi lại ở pháp nhân mới) — 0183';
ALTER TABLE acct.bills ADD CONSTRAINT bills_pkey PRIMARY KEY (id);
ALTER TABLE acct.bills ADD CONSTRAINT bills_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_bills_period ON acct.bills USING btree (tenant_id, entity_id, bill_on);
CREATE INDEX idx_bills_supplier_key ON acct.bills USING btree (tenant_id, supplier_key) WHERE (supplier_key <> ''::text);
CREATE UNIQUE INDEX uq_bills_natural_key ON acct.bills USING btree (tenant_id, natural_key) WHERE (natural_key IS NOT NULL);
CREATE UNIQUE INDEX uq_bills_transferred_from ON acct.bills USING btree (tenant_id, transferred_from_id) WHERE ((transferred_from_id IS NOT NULL) AND (cancelled_on IS NULL));
ALTER TABLE acct.bills ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.bills USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
CREATE TRIGGER t_bill_guard BEFORE DELETE OR UPDATE ON acct.bills FOR EACH ROW EXECUTE FUNCTION acct.bill_guard();
ALTER TABLE acct.bills ADD CONSTRAINT bills_bank_account_id_fkey FOREIGN KEY (tenant_id, bank_account_id) REFERENCES acct.bank_accounts(tenant_id, id);
ALTER TABLE acct.bills ADD CONSTRAINT bills_cancelled_by_fkey FOREIGN KEY (cancelled_by) REFERENCES core.users(id);
ALTER TABLE acct.bills ADD CONSTRAINT bills_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE acct.bills ADD CONSTRAINT bills_entity_id_fkey FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id);
ALTER TABLE acct.bills ADD CONSTRAINT bills_transferred_from_fk FOREIGN KEY (tenant_id, transferred_from_id) REFERENCES acct.bills(tenant_id, id);
GRANT SELECT,INSERT,UPDATE ON TABLE acct.bills TO barista_app;

-- ── acct.bill_lines ────────────────────────────────────────────────────────
CREATE TABLE acct.bill_lines (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    bill_id uuid NOT NULL,
    line_no integer NOT NULL,
    category text NOT NULL,
    account text NOT NULL,
    amount_vnd bigint NOT NULL,
    vat_rate_bps integer,
    vat_vnd bigint DEFAULT 0 NOT NULL,
    input_vnd bigint DEFAULT 0 NOT NULL,
    expense_vnd bigint NOT NULL,
    offering_code text DEFAULT ''::text NOT NULL,
    team_id uuid,
    cost_object text DEFAULT ''::text NOT NULL,
    memo text DEFAULT ''::text NOT NULL,
    CONSTRAINT bill_lines_account_check CHECK ((account ~ '^expense:[a-z_]+$'::text)),
    CONSTRAINT bill_lines_amount_vnd_check CHECK ((amount_vnd > 0)),
    CONSTRAINT bill_lines_check CHECK ((amount_vnd = (expense_vnd + input_vnd))),
    CONSTRAINT bill_lines_check1 CHECK (((input_vnd = 0) OR (input_vnd = vat_vnd))),
    CONSTRAINT bill_lines_check2 CHECK ((vat_vnd < amount_vnd)),
    CONSTRAINT bill_lines_expense_vnd_check CHECK ((expense_vnd > 0)),
    CONSTRAINT bill_lines_input_vnd_check CHECK ((input_vnd >= 0)),
    CONSTRAINT bill_lines_line_no_check CHECK ((line_no >= 1)),
    CONSTRAINT bill_lines_vat_rate_bps_check CHECK (((vat_rate_bps >= 0) AND (vat_rate_bps <= 10000))),
    CONSTRAINT bill_lines_vat_vnd_check CHECK ((vat_vnd >= 0))
);

ALTER TABLE acct.bill_lines FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.bill_lines IS 'parent=acct.bills';
ALTER TABLE acct.bill_lines ADD CONSTRAINT bill_lines_pkey PRIMARY KEY (id);
ALTER TABLE acct.bill_lines ADD CONSTRAINT bill_lines_tenant_id_bill_id_line_no_key UNIQUE (tenant_id, bill_id, line_no);
CREATE INDEX idx_bill_lines_bill ON acct.bill_lines USING btree (tenant_id, bill_id);
ALTER TABLE acct.bill_lines ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.bill_lines USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.bills p
  WHERE (p.id = bill_lines.bill_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.bills p
  WHERE (p.id = bill_lines.bill_id)))));
CREATE TRIGGER t_bill_line_guard BEFORE DELETE OR UPDATE ON acct.bill_lines FOR EACH ROW EXECUTE FUNCTION acct.bill_line_guard();
ALTER TABLE acct.bill_lines ADD CONSTRAINT bill_lines_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE acct.bill_lines ADD CONSTRAINT bill_lines_tenant_id_bill_id_fkey FOREIGN KEY (tenant_id, bill_id) REFERENCES acct.bills(tenant_id, id);
GRANT SELECT,INSERT ON TABLE acct.bill_lines TO barista_app;

-- ── acct.categories ────────────────────────────────────────────────────────
CREATE TABLE acct.categories (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    direction text NOT NULL,
    label text NOT NULL,
    account text NOT NULL,
    active boolean DEFAULT true NOT NULL,
    CONSTRAINT categories_account_check CHECK ((account ~ '^(revenue|expense):[a-z_]+$'::text)),
    CONSTRAINT categories_check CHECK (((direction = 'in'::text) = starts_with(account, 'revenue:'::text))),
    CONSTRAINT categories_code_check CHECK ((code ~ '^[a-z][a-z0-9_]{1,39}$'::text)),
    CONSTRAINT categories_direction_check CHECK ((direction = ANY (ARRAY['in'::text, 'out'::text]))),
    CONSTRAINT categories_label_check CHECK ((btrim(label) <> ''::text))
);

ALTER TABLE acct.categories FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.categories IS 'resource=acct';
ALTER TABLE acct.categories ADD CONSTRAINT categories_pkey PRIMARY KEY (tenant_id, code);
ALTER TABLE acct.categories ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.categories USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE acct.categories ADD CONSTRAINT categories_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE acct.categories TO barista_app;

-- ── acct.cost_objects ──────────────────────────────────────────────────────
CREATE TABLE acct.cost_objects (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    label text NOT NULL,
    kind text DEFAULT ''::text NOT NULL,
    active boolean DEFAULT true NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT cost_objects_code_check CHECK ((code ~ '^[A-Z0-9][A-Z0-9_.-]{0,39}$'::text)),
    CONSTRAINT cost_objects_label_check CHECK ((btrim(label) <> ''::text))
);

ALTER TABLE acct.cost_objects FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.cost_objects IS 'resource=acct';
ALTER TABLE acct.cost_objects ADD CONSTRAINT cost_objects_pkey PRIMARY KEY (tenant_id, code);
ALTER TABLE acct.cost_objects ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.cost_objects USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE acct.cost_objects ADD CONSTRAINT cost_objects_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE acct.cost_objects ADD CONSTRAINT cost_objects_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT,UPDATE ON TABLE acct.cost_objects TO barista_app;

-- ── acct.discrepancy_dossiers ──────────────────────────────────────────────
CREATE TABLE acct.discrepancy_dossiers (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    line_id uuid NOT NULL,
    entity_id uuid NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    trigger text NOT NULL,
    pattern text DEFAULT 'unknown'::text NOT NULL,
    confidence text DEFAULT 'low'::text NOT NULL,
    facts jsonb DEFAULT '{}'::jsonb NOT NULL,
    target_codes text[] DEFAULT '{}'::text[] NOT NULL,
    owner_id uuid,
    team_id uuid,
    due_on date NOT NULL,
    decision text DEFAULT ''::text NOT NULL,
    decision_note text DEFAULT ''::text NOT NULL,
    decided_by uuid,
    decided_at timestamp with time zone,
    draft text DEFAULT ''::text NOT NULL,
    draft_at timestamp with time zone,
    written_off_vnd bigint DEFAULT 0 NOT NULL,
    resolution_note text DEFAULT ''::text NOT NULL,
    closed_at timestamp with time zone,
    closed_by uuid,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    refreshed_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT discrepancy_dossiers_check CHECK (((status = 'open'::text) = (closed_at IS NULL))),
    CONSTRAINT discrepancy_dossiers_code_check CHECK ((code ~ '^KL-[0-9A-Z]{6,12}$'::text)),
    CONSTRAINT discrepancy_dossiers_confidence_check CHECK ((confidence = ANY (ARRAY['high'::text, 'medium'::text, 'low'::text]))),
    CONSTRAINT discrepancy_dossiers_decision_check CHECK ((decision = ANY (ARRAY[''::text, 'vat_follow_up'::text, 'other_entity'::text, 'asked_payer'::text]))),
    CONSTRAINT discrepancy_dossiers_decision_note_check CHECK ((length(decision_note) <= 1000)),
    CONSTRAINT discrepancy_dossiers_draft_check CHECK ((length(draft) <= 4000)),
    CONSTRAINT discrepancy_dossiers_resolution_note_check CHECK ((length(resolution_note) <= 1000)),
    CONSTRAINT discrepancy_dossiers_status_check CHECK ((status = ANY (ARRAY['open'::text, 'resolved'::text, 'written_off'::text, 'dismissed'::text]))),
    CONSTRAINT discrepancy_dossiers_trigger_check CHECK ((trigger = ANY (ARRAY['stale_line'::text, 'overdue_receivable'::text, 'manual'::text]))),
    CONSTRAINT discrepancy_dossiers_written_off_vnd_check CHECK ((written_off_vnd >= 0))
);

ALTER TABLE acct.discrepancy_dossiers FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.discrepancy_dossiers IS 'resource=acct';
ALTER TABLE acct.discrepancy_dossiers ADD CONSTRAINT discrepancy_dossiers_pkey PRIMARY KEY (id);
ALTER TABLE acct.discrepancy_dossiers ADD CONSTRAINT discrepancy_dossiers_tenant_id_id UNIQUE (tenant_id, id);
CREATE INDEX idx_discrepancy_dossiers_open ON acct.discrepancy_dossiers USING btree (tenant_id, due_on) WHERE (status = 'open'::text);
CREATE INDEX idx_discrepancy_dossiers_owner ON acct.discrepancy_dossiers USING btree (tenant_id, owner_id) WHERE (status = 'open'::text);
CREATE UNIQUE INDEX uq_discrepancy_dossiers_code ON acct.discrepancy_dossiers USING btree (tenant_id, code);
CREATE UNIQUE INDEX uq_discrepancy_dossiers_line ON acct.discrepancy_dossiers USING btree (tenant_id, line_id);
ALTER TABLE acct.discrepancy_dossiers ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.discrepancy_dossiers USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE acct.discrepancy_dossiers ADD CONSTRAINT discrepancy_dossiers_closed_by_fkey FOREIGN KEY (closed_by) REFERENCES core.users(id);
ALTER TABLE acct.discrepancy_dossiers ADD CONSTRAINT discrepancy_dossiers_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE acct.discrepancy_dossiers ADD CONSTRAINT discrepancy_dossiers_decided_by_fkey FOREIGN KEY (decided_by) REFERENCES core.users(id);
ALTER TABLE acct.discrepancy_dossiers ADD CONSTRAINT discrepancy_dossiers_entity_id_fkey FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id);
ALTER TABLE acct.discrepancy_dossiers ADD CONSTRAINT discrepancy_dossiers_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES core.users(id);
ALTER TABLE acct.discrepancy_dossiers ADD CONSTRAINT discrepancy_dossiers_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE acct.discrepancy_dossiers ADD CONSTRAINT discrepancy_dossiers_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE acct.discrepancy_dossiers ADD CONSTRAINT discrepancy_dossiers_tenant_id_line_id_fkey FOREIGN KEY (tenant_id, line_id) REFERENCES acct.bank_lines(tenant_id, id);
GRANT SELECT,INSERT,UPDATE ON TABLE acct.discrepancy_dossiers TO barista_app;

-- ── acct.discrepancy_events ────────────────────────────────────────────────
CREATE TABLE acct.discrepancy_events (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    dossier_id uuid NOT NULL,
    kind text NOT NULL,
    text text NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT discrepancy_events_kind_check CHECK ((kind = ANY (ARRAY['opened'::text, 'refreshed'::text, 'decision'::text, 'draft'::text, 'write_off'::text, 'closed'::text, 'assigned'::text]))),
    CONSTRAINT discrepancy_events_text_check CHECK ((length(text) <= 1000))
);

ALTER TABLE acct.discrepancy_events FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.discrepancy_events IS 'parent=acct.discrepancy_dossiers';
ALTER TABLE acct.discrepancy_events ADD CONSTRAINT discrepancy_events_pkey PRIMARY KEY (id);
CREATE INDEX idx_discrepancy_events_dossier ON acct.discrepancy_events USING btree (tenant_id, dossier_id, created_at);
ALTER TABLE acct.discrepancy_events ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.discrepancy_events USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.discrepancy_dossiers p
  WHERE (p.id = discrepancy_events.dossier_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.discrepancy_dossiers p
  WHERE (p.id = discrepancy_events.dossier_id)))));
ALTER TABLE acct.discrepancy_events ADD CONSTRAINT discrepancy_events_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE acct.discrepancy_events ADD CONSTRAINT discrepancy_events_tenant_id_dossier_id_fkey FOREIGN KEY (tenant_id, dossier_id) REFERENCES acct.discrepancy_dossiers(tenant_id, id);
GRANT SELECT,INSERT ON TABLE acct.discrepancy_events TO barista_app;

-- ── acct.discrepancy_rules ─────────────────────────────────────────────────
CREATE TABLE acct.discrepancy_rules (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    entity_id uuid,
    source text DEFAULT ''::text NOT NULL,
    owner_id uuid,
    stale_days integer,
    fee_tolerance_vnd bigint,
    resolve_days integer,
    active boolean DEFAULT true NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    updated_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT discrepancy_rules_fee_tolerance_vnd_check CHECK (((fee_tolerance_vnd >= 0) AND (fee_tolerance_vnd <= 10000000))),
    CONSTRAINT discrepancy_rules_note_check CHECK ((length(note) <= 500)),
    CONSTRAINT discrepancy_rules_resolve_days_check CHECK (((resolve_days >= 1) AND (resolve_days <= 90))),
    CONSTRAINT discrepancy_rules_source_check CHECK ((length(source) <= 100)),
    CONSTRAINT discrepancy_rules_stale_days_check CHECK (((stale_days >= 0) AND (stale_days <= 90)))
);

ALTER TABLE acct.discrepancy_rules FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.discrepancy_rules IS 'resource=acct';
ALTER TABLE acct.discrepancy_rules ADD CONSTRAINT discrepancy_rules_pkey PRIMARY KEY (id);
CREATE UNIQUE INDEX uq_discrepancy_rules_scope ON acct.discrepancy_rules USING btree (tenant_id, COALESCE(entity_id, '00000000-0000-0000-0000-000000000000'::uuid), source);
ALTER TABLE acct.discrepancy_rules ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.discrepancy_rules USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE acct.discrepancy_rules ADD CONSTRAINT discrepancy_rules_entity_id_fkey FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id);
ALTER TABLE acct.discrepancy_rules ADD CONSTRAINT discrepancy_rules_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES core.users(id);
ALTER TABLE acct.discrepancy_rules ADD CONSTRAINT discrepancy_rules_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE acct.discrepancy_rules ADD CONSTRAINT discrepancy_rules_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT,UPDATE ON TABLE acct.discrepancy_rules TO barista_app;

-- ── acct.line_deductions ───────────────────────────────────────────────────
CREATE TABLE acct.line_deductions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    line_id uuid NOT NULL,
    account text NOT NULL,
    amount_vnd bigint NOT NULL,
    memo text DEFAULT ''::text NOT NULL,
    source text NOT NULL,
    source_ref text NOT NULL,
    journal_id uuid NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT line_deductions_account_check CHECK ((account ~ '^[a-z_]+:[a-z0-9_]+$'::text)),
    CONSTRAINT line_deductions_amount_vnd_check CHECK ((amount_vnd > 0)),
    CONSTRAINT line_deductions_memo_check CHECK ((length(memo) <= 300)),
    CONSTRAINT line_deductions_source_check CHECK ((source ~ '^[a-z_]+\.[a-z_]+$'::text)),
    CONSTRAINT line_deductions_source_ref_check CHECK (((length(source_ref) >= 1) AND (length(source_ref) <= 200)))
);

ALTER TABLE acct.line_deductions FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.line_deductions IS 'parent=acct.statement_lines';
ALTER TABLE acct.line_deductions ADD CONSTRAINT line_deductions_pkey PRIMARY KEY (id);
CREATE INDEX idx_line_deductions_line ON acct.line_deductions USING btree (tenant_id, line_id);
ALTER TABLE acct.line_deductions ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.line_deductions USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.bank_lines p
  WHERE (p.id = line_deductions.line_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.bank_lines p
  WHERE (p.id = line_deductions.line_id)))));
CREATE TRIGGER line_deduction_immutable BEFORE DELETE OR UPDATE ON acct.line_deductions FOR EACH ROW EXECUTE FUNCTION acct.immutable_settlement_fact();
ALTER TABLE acct.line_deductions ADD CONSTRAINT line_deductions_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE acct.line_deductions ADD CONSTRAINT line_deductions_tenant_id_line_id_fkey FOREIGN KEY (tenant_id, line_id) REFERENCES acct.bank_lines(tenant_id, id);
GRANT SELECT,INSERT ON TABLE acct.line_deductions TO barista_app;

-- ── acct.opening_batches ───────────────────────────────────────────────────
CREATE TABLE acct.opening_batches (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    entity_id uuid NOT NULL,
    cut_on date NOT NULL,
    completeness text NOT NULL,
    control_debit_vnd bigint,
    control_credit_vnd bigint,
    control_equity_vnd bigint,
    debit_vnd bigint NOT NULL,
    credit_vnd bigint NOT NULL,
    difference_vnd bigint DEFAULT 0 NOT NULL,
    difference_reason text DEFAULT ''::text NOT NULL,
    more_history_later boolean NOT NULL,
    locked boolean NOT NULL,
    status text DEFAULT 'posted'::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    reversed_by uuid,
    reversed_at timestamp with time zone,
    reverse_reason text DEFAULT ''::text NOT NULL,
    CONSTRAINT opening_batches_check CHECK (((completeness = 'partial'::text) OR (difference_vnd = 0))),
    CONSTRAINT opening_batches_check1 CHECK (((difference_vnd = 0) OR (btrim(difference_reason) <> ''::text))),
    CONSTRAINT opening_batches_code_check CHECK ((code ~ '^[A-Za-z0-9_.-]{1,40}$'::text)),
    CONSTRAINT opening_batches_completeness_check CHECK ((completeness = ANY (ARRAY['full'::text, 'partial'::text]))),
    CONSTRAINT opening_batches_credit_vnd_check CHECK ((credit_vnd >= 0)),
    CONSTRAINT opening_batches_debit_vnd_check CHECK ((debit_vnd >= 0)),
    CONSTRAINT opening_batches_difference_reason_check CHECK ((length(difference_reason) <= 500)),
    CONSTRAINT opening_batches_reverse_reason_check CHECK ((length(reverse_reason) <= 500)),
    CONSTRAINT opening_batches_status_check CHECK ((status = ANY (ARRAY['posted'::text, 'reversed'::text])))
);

ALTER TABLE acct.opening_batches FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.opening_batches IS 'resource=acct';
ALTER TABLE acct.opening_batches ADD CONSTRAINT opening_batches_pkey PRIMARY KEY (id);
ALTER TABLE acct.opening_batches ADD CONSTRAINT opening_batches_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE UNIQUE INDEX uq_opening_batch_code ON acct.opening_batches USING btree (tenant_id, code) WHERE (status = 'posted'::text);
ALTER TABLE acct.opening_batches ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.opening_batches USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE acct.opening_batches ADD CONSTRAINT opening_batches_entity_id_fkey FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id);
ALTER TABLE acct.opening_batches ADD CONSTRAINT opening_batches_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE acct.opening_batches TO barista_app;
GRANT UPDATE(status) ON TABLE acct.opening_batches TO barista_app;
GRANT UPDATE(reversed_by) ON TABLE acct.opening_batches TO barista_app;
GRANT UPDATE(reversed_at) ON TABLE acct.opening_batches TO barista_app;
GRANT UPDATE(reverse_reason) ON TABLE acct.opening_batches TO barista_app;

-- ── acct.opening_lines ─────────────────────────────────────────────────────
CREATE TABLE acct.opening_lines (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    batch text NOT NULL,
    batch_id uuid,
    kind text NOT NULL,
    account text DEFAULT ''::text NOT NULL,
    domain text DEFAULT ''::text NOT NULL,
    party_id uuid,
    party text DEFAULT ''::text NOT NULL,
    label text NOT NULL,
    ref text DEFAULT ''::text NOT NULL,
    debit_vnd bigint DEFAULT 0 NOT NULL,
    credit_vnd bigint DEFAULT 0 NOT NULL,
    issued_on date,
    due_on date,
    journal_key text DEFAULT ''::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT opening_lines_batch_check CHECK ((batch ~ '^[A-Za-z0-9_.-]{1,40}$'::text)),
    CONSTRAINT opening_lines_check CHECK (((debit_vnd > 0) <> (credit_vnd > 0))),
    CONSTRAINT opening_lines_check1 CHECK (((kind = 'account'::text) = (domain = ''::text))),
    CONSTRAINT opening_lines_check2 CHECK (((kind = 'account'::text) OR (issued_on IS NOT NULL))),
    CONSTRAINT opening_lines_credit_vnd_check CHECK ((credit_vnd >= 0)),
    CONSTRAINT opening_lines_debit_vnd_check CHECK ((debit_vnd >= 0)),
    CONSTRAINT opening_lines_domain_check CHECK (((domain ~ '^[a-z_]*$'::text) AND (domain <> 'acct'::text))),
    CONSTRAINT opening_lines_kind_check CHECK ((kind = ANY (ARRAY['account'::text, 'receivable'::text, 'payable'::text, 'advance'::text]))),
    CONSTRAINT opening_lines_label_check CHECK (((btrim(label) <> ''::text) AND (length(label) <= 300))),
    CONSTRAINT opening_lines_party_check CHECK ((length(party) <= 300)),
    CONSTRAINT opening_lines_ref_check CHECK ((length(ref) <= 60))
);

ALTER TABLE acct.opening_lines FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.opening_lines IS 'resource=acct';
ALTER TABLE acct.opening_lines ADD CONSTRAINT opening_lines_pkey PRIMARY KEY (id);
CREATE INDEX idx_opening_lines_batch ON acct.opening_lines USING btree (tenant_id, batch) WHERE (batch_id IS NULL);
CREATE INDEX idx_opening_lines_posted ON acct.opening_lines USING btree (batch_id);
ALTER TABLE acct.opening_lines ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.opening_lines USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
CREATE TRIGGER opening_line_frozen BEFORE DELETE OR UPDATE ON acct.opening_lines FOR EACH ROW EXECUTE FUNCTION acct.opening_line_frozen();
ALTER TABLE acct.opening_lines ADD CONSTRAINT opening_lines_tenant_id_batch_id_fkey FOREIGN KEY (tenant_id, batch_id) REFERENCES acct.opening_batches(tenant_id, id);
ALTER TABLE acct.opening_lines ADD CONSTRAINT opening_lines_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE ON TABLE acct.opening_lines TO barista_app;
GRANT UPDATE(batch_id) ON TABLE acct.opening_lines TO barista_app;
GRANT UPDATE(journal_key) ON TABLE acct.opening_lines TO barista_app;

-- ── acct.payables ──────────────────────────────────────────────────────────
CREATE TABLE acct.payables (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    owner_id uuid,
    entity_id uuid NOT NULL,
    source text NOT NULL,
    source_ref text NOT NULL,
    kind text DEFAULT 'payable'::text NOT NULL,
    label text NOT NULL,
    amount_vnd bigint NOT NULL,
    tax_vnd bigint DEFAULT 0 NOT NULL,
    fee_vnd bigint DEFAULT 0 NOT NULL,
    expense_account text DEFAULT ''::text NOT NULL,
    journal_id uuid,
    tax_basis jsonb DEFAULT '{}'::jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    confidential text DEFAULT ''::text NOT NULL,
    due_on date,
    liability_account text DEFAULT ''::text NOT NULL,
    allow_offset boolean DEFAULT false NOT NULL,
    basis text DEFAULT ''::text NOT NULL,
    request_hash text DEFAULT ''::text NOT NULL,
    CONSTRAINT payables_amount_vnd_check CHECK ((amount_vnd > 0)),
    CONSTRAINT payables_check CHECK (((tax_vnd >= 0) AND (tax_vnd <= amount_vnd))),
    CONSTRAINT payables_confidential_check CHECK ((confidential ~ '^([a-z_]+(\.[a-z_]+)?)?$'::text)),
    CONSTRAINT payables_fee_vnd_check CHECK ((fee_vnd >= 0)),
    CONSTRAINT payables_kind_check CHECK ((kind = ANY (ARRAY['payable'::text, 'advance'::text, 'recovery'::text]))),
    CONSTRAINT payables_liability_account_check CHECK (((liability_account = ''::text) OR (liability_account ~ '^[a-z_]+:[^[:space:]]+$'::text))),
    CONSTRAINT payables_request_hash_check CHECK ((request_hash ~ '^([0-9a-f]{64})?$'::text)),
    CONSTRAINT payables_source_check CHECK ((source ~ '^[a-z_]+\.[a-z_]+$'::text)),
    CONSTRAINT payables_source_ref_check CHECK ((btrim(source_ref) <> ''::text))
);

ALTER TABLE acct.payables FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.payables IS 'resource=acct';
COMMENT ON COLUMN acct.payables.due_on IS 'Ngày đến hạn chi (nguồn nêu lúc ghi nghĩa vụ); trống = chưa hẹn — dòng tiền dự phóng xếp vào tháng hiện tại';
COMMENT ON COLUMN acct.payables.liability_account IS 'Tài khoản nợ GỘP nguồn nêu lúc ghi (vd lương); trống = payable:<bên nhận>';
COMMENT ON COLUMN acct.payables.allow_offset IS 'Nguồn cho cấn tiền ứng CÙNG nguồn vào nghĩa vụ này lúc ghi';
COMMENT ON COLUMN acct.payables.basis IS 'Căn cứ nguồn nêu lúc ghi nghĩa vụ / khoản thu hồi';
COMMENT ON COLUMN acct.payables.request_hash IS 'acct.request_hash của yêu cầu lúc lập — gọi lại cùng (nguồn, tham chiếu) khác dấu ⇒ xung đột; trống = dòng không lập qua yêu cầu';
ALTER TABLE acct.payables ADD CONSTRAINT payables_pkey PRIMARY KEY (id);
ALTER TABLE acct.payables ADD CONSTRAINT payables_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE acct.payables ADD CONSTRAINT payables_tenant_id_source_source_ref_key UNIQUE (tenant_id, source, source_ref);
CREATE INDEX payables_owner ON acct.payables USING btree (tenant_id, owner_id);
CREATE INDEX payables_party ON acct.payables USING btree (tenant_id, party_id, entity_id);
ALTER TABLE acct.payables ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_confidential ON acct.payables AS RESTRICTIVE USING (((confidential = ''::text) OR (owner_id = ( SELECT core.me() AS me)) OR (( SELECT core.scope(payables.confidential) AS scope) = 'all'::text))) WITH CHECK (((confidential = ''::text) OR (owner_id = ( SELECT core.me() AS me)) OR (( SELECT core.scope(payables.confidential) AS scope) = 'all'::text)));
CREATE POLICY p_scope ON acct.payables USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER payable_immutable BEFORE DELETE OR UPDATE ON acct.payables FOR EACH ROW EXECUTE FUNCTION acct.immutable_payable();
GRANT SELECT,INSERT ON TABLE acct.payables TO barista_app;
GRANT UPDATE(journal_id) ON TABLE acct.payables TO barista_app;

-- ── acct.advance_offsets ───────────────────────────────────────────────────
CREATE TABLE acct.advance_offsets (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    payable_id uuid NOT NULL,
    advance_id uuid NOT NULL,
    amount_vnd bigint NOT NULL,
    journal_id uuid,
    reverses uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT advance_offsets_amount_vnd_check CHECK ((amount_vnd <> 0)),
    CONSTRAINT advance_offsets_check CHECK ((payable_id <> advance_id))
);

ALTER TABLE acct.advance_offsets FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.advance_offsets IS 'parent=acct.payables';
ALTER TABLE acct.advance_offsets ADD CONSTRAINT advance_offsets_pkey PRIMARY KEY (id);
CREATE UNIQUE INDEX advance_offset_once ON acct.advance_offsets USING btree (tenant_id, payable_id, advance_id) WHERE (amount_vnd > 0);
CREATE INDEX advance_offsets_advance ON acct.advance_offsets USING btree (tenant_id, advance_id);
CREATE INDEX advance_offsets_payable ON acct.advance_offsets USING btree (tenant_id, payable_id);
ALTER TABLE acct.advance_offsets ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.advance_offsets USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.payables p
  WHERE (p.id = advance_offsets.advance_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.payables p
  WHERE (p.id = advance_offsets.advance_id)))));
CREATE TRIGGER offset_immutable BEFORE DELETE OR UPDATE ON acct.advance_offsets FOR EACH ROW EXECUTE FUNCTION acct.immutable_settlement_fact();
CREATE TRIGGER offset_party BEFORE INSERT ON acct.advance_offsets FOR EACH ROW EXECUTE FUNCTION acct.check_offset_party();
ALTER TABLE acct.advance_offsets ADD CONSTRAINT advance_offsets_tenant_id_advance_id_fkey FOREIGN KEY (tenant_id, advance_id) REFERENCES acct.payables(tenant_id, id);
ALTER TABLE acct.advance_offsets ADD CONSTRAINT advance_offsets_tenant_id_payable_id_fkey FOREIGN KEY (tenant_id, payable_id) REFERENCES acct.payables(tenant_id, id);
GRANT SELECT,INSERT ON TABLE acct.advance_offsets TO barista_app;

-- ── acct.payable_adjustments ───────────────────────────────────────────────
CREATE TABLE acct.payable_adjustments (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    payable_id uuid NOT NULL,
    amount_vnd bigint NOT NULL,
    action_key text NOT NULL,
    reason text NOT NULL,
    journal_id uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT payable_adjustments_amount_vnd_check CHECK ((amount_vnd > 0)),
    CONSTRAINT payable_adjustments_reason_check CHECK ((btrim(reason) <> ''::text))
);

ALTER TABLE acct.payable_adjustments FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.payable_adjustments IS 'parent=acct.payables';
ALTER TABLE acct.payable_adjustments ADD CONSTRAINT payable_adjustments_pkey PRIMARY KEY (id);
ALTER TABLE acct.payable_adjustments ADD CONSTRAINT payable_adjustments_tenant_id_payable_id_action_key_key UNIQUE (tenant_id, payable_id, action_key);
ALTER TABLE acct.payable_adjustments ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.payable_adjustments USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.payables p
  WHERE (p.id = payable_adjustments.payable_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.payables p
  WHERE (p.id = payable_adjustments.payable_id)))));
CREATE TRIGGER adjustment_immutable BEFORE DELETE OR UPDATE ON acct.payable_adjustments FOR EACH ROW EXECUTE FUNCTION acct.immutable_settlement_fact();
ALTER TABLE acct.payable_adjustments ADD CONSTRAINT payable_adjustments_tenant_id_payable_id_fkey FOREIGN KEY (tenant_id, payable_id) REFERENCES acct.payables(tenant_id, id);
GRANT SELECT,INSERT ON TABLE acct.payable_adjustments TO barista_app;

-- ── acct.payable_lines ─────────────────────────────────────────────────────
CREATE TABLE acct.payable_lines (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    payable_id uuid NOT NULL,
    seq smallint NOT NULL,
    account text NOT NULL,
    amount_vnd bigint NOT NULL,
    CONSTRAINT payable_lines_account_check CHECK ((account ~ '^[a-z_]+:[^[:space:]]+$'::text)),
    CONSTRAINT payable_lines_amount_vnd_check CHECK ((amount_vnd <> 0)),
    CONSTRAINT payable_lines_seq_check CHECK ((seq >= 1))
);

ALTER TABLE acct.payable_lines FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.payable_lines IS 'parent=acct.payables';
COMMENT ON COLUMN acct.payable_lines.seq IS 'Thứ tự dòng chi phí nguồn nêu; dòng 1 mang tài khoản chi phí chính của nghĩa vụ (acct.payables.expense_account)';
ALTER TABLE acct.payable_lines ADD CONSTRAINT payable_lines_pkey PRIMARY KEY (id);
ALTER TABLE acct.payable_lines ADD CONSTRAINT payable_lines_tenant_id_payable_id_seq_key UNIQUE (tenant_id, payable_id, seq);
ALTER TABLE acct.payable_lines ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.payable_lines USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.payables p
  WHERE (p.id = payable_lines.payable_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.payables p
  WHERE (p.id = payable_lines.payable_id)))));
CREATE TRIGGER payable_line_immutable BEFORE DELETE OR UPDATE ON acct.payable_lines FOR EACH ROW EXECUTE FUNCTION acct.immutable_settlement_fact();
ALTER TABLE acct.payable_lines ADD CONSTRAINT payable_lines_tenant_id_payable_id_fkey FOREIGN KEY (tenant_id, payable_id) REFERENCES acct.payables(tenant_id, id);
GRANT SELECT,INSERT ON TABLE acct.payable_lines TO barista_app;

-- ── acct.payment_requests ──────────────────────────────────────────────────
CREATE TABLE acct.payment_requests (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    requested_by uuid NOT NULL,
    payload jsonb NOT NULL,
    approval_id uuid,
    status text DEFAULT 'requested'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    confidential text DEFAULT ''::text NOT NULL,
    CONSTRAINT payment_requests_confidential_check CHECK ((confidential ~ '^([a-z_]+(\.[a-z_]+)?)?$'::text)),
    CONSTRAINT payment_requests_status_check CHECK ((status = ANY (ARRAY['requested'::text, 'executed'::text, 'rejected'::text])))
);

ALTER TABLE acct.payment_requests FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.payment_requests IS 'resource=acct';
ALTER TABLE acct.payment_requests ADD CONSTRAINT payment_requests_pkey PRIMARY KEY (id);
ALTER TABLE acct.payment_requests ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_confidential ON acct.payment_requests AS RESTRICTIVE USING (((confidential = ''::text) OR (( SELECT core.scope(payment_requests.confidential) AS scope) = 'all'::text))) WITH CHECK (((confidential = ''::text) OR (( SELECT core.scope(payment_requests.confidential) AS scope) = 'all'::text)));
CREATE POLICY p_scope ON acct.payment_requests USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((requested_by IS NOT NULL) AND (requested_by = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((requested_by IS NOT NULL) AND (requested_by = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((requested_by IS NOT NULL) AND (requested_by = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((requested_by IS NOT NULL) AND (requested_by = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((requested_by IS NOT NULL) AND (requested_by = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((requested_by IS NOT NULL) AND (requested_by = ( SELECT core.me() AS me)))
    ELSE false
END));
GRANT SELECT,INSERT,UPDATE ON TABLE acct.payment_requests TO barista_app;

-- ── acct.payouts ───────────────────────────────────────────────────────────
CREATE TABLE acct.payouts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid,
    amount_vnd bigint NOT NULL,
    status text DEFAULT 'pending_transfer'::text NOT NULL,
    bank_ref text DEFAULT ''::text NOT NULL,
    transferred_on date,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    source text DEFAULT ''::text NOT NULL,
    source_ref text DEFAULT ''::text NOT NULL,
    label text DEFAULT ''::text NOT NULL,
    entity_id uuid NOT NULL,
    party_id uuid,
    recipient_name text DEFAULT ''::text NOT NULL,
    recipient_instruction text DEFAULT ''::text NOT NULL,
    status_note text DEFAULT ''::text NOT NULL,
    confidential text DEFAULT ''::text NOT NULL,
    liability_account text DEFAULT ''::text NOT NULL,
    request_hash text DEFAULT ''::text NOT NULL,
    kind text DEFAULT 'payout'::text NOT NULL,
    account text,
    approval_id uuid,
    requested_by uuid,
    decided_at timestamp with time zone,
    CONSTRAINT payouts_amount_vnd_check CHECK ((amount_vnd > 0)),
    CONSTRAINT payouts_confidential_check CHECK ((confidential ~ '^([a-z_]+(\.[a-z_]+)?)?$'::text)),
    CONSTRAINT payouts_kind_check CHECK ((kind = ANY (ARRAY['payout'::text, 'remittance'::text]))),
    CONSTRAINT payouts_liability_account_check CHECK (((liability_account = ''::text) OR (liability_account ~ '^[a-z_]+:[^[:space:]]+$'::text))),
    CONSTRAINT payouts_payout_check CHECK (((kind <> 'payout'::text) OR ((party_id IS NOT NULL) AND (source ~ '^[a-z_]+\.[a-z_]+$'::text) AND (btrim(source_ref) <> ''::text) AND (btrim(label) <> ''::text) AND (account IS NULL) AND (approval_id IS NULL) AND (requested_by IS NULL) AND (decided_at IS NULL)))),
    CONSTRAINT payouts_remittance_check CHECK (((kind <> 'remittance'::text) OR ((account ~ '^(held|deposit):[a-z0-9_-]+$'::text) AND (btrim(recipient_name) <> ''::text) AND (party_id IS NULL) AND (user_id IS NULL) AND (confidential = ''::text) AND (liability_account = ''::text) AND (status_note = ''::text)))),
    CONSTRAINT payouts_request_hash_check CHECK ((request_hash ~ '^([0-9a-f]{64})?$'::text)),
    CONSTRAINT payouts_status_check CHECK (
CASE kind
    WHEN 'payout'::text THEN (status = ANY (ARRAY['pending_transfer'::text, 'transferred'::text, 'cancelled'::text, 'unknown'::text]))
    ELSE (status = ANY (ARRAY['requested'::text, 'pending_transfer'::text, 'transferred'::text, 'rejected'::text]))
END)
);

ALTER TABLE acct.payouts FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.payouts IS 'resource=acct';
COMMENT ON COLUMN acct.payouts.label IS 'payout: chi cho việc gì (bắt buộc); remittance: lý do người xin nêu (trống được)';
COMMENT ON COLUMN acct.payouts.recipient_instruction IS 'Tài khoản nhận chụp lại lúc lập (remittance: tài khoản người nhận do người xin nêu)';
COMMENT ON COLUMN acct.payouts.liability_account IS 'Tài khoản nợ gộp của các nghĩa vụ lệnh này chi (huỷ lệnh trả về đúng tài khoản đó); trống = payable:<bên nhận>';
COMMENT ON COLUMN acct.payouts.request_hash IS 'acct.request_hash của yêu cầu lập chi — gọi lại cùng (nguồn, tham chiếu) khác dấu ⇒ xung đột';
COMMENT ON COLUMN acct.payouts.kind IS 'payout = chi nghĩa vụ / ứng cho một bên; remittance = chi trả tiền thu hộ / hoàn cọc từ tài khoản giữ hộ (có chuỗi duyệt riêng)';
COMMENT ON COLUMN acct.payouts.account IS 'Chỉ remittance: tài khoản giữ hộ / cọc bị rút (held:<khoá> / deposit:<khoá>)';
COMMENT ON COLUMN acct.payouts.approval_id IS 'Chỉ remittance: phiếu duyệt của lệnh chi trả';
ALTER TABLE acct.payouts ADD CONSTRAINT payouts_pkey PRIMARY KEY (id);
ALTER TABLE acct.payouts ADD CONSTRAINT payouts_tenant_id_id UNIQUE (tenant_id, id);
CREATE INDEX idx_payouts_remit_account ON acct.payouts USING btree (tenant_id, account, status) WHERE (kind = 'remittance'::text);
CREATE UNIQUE INDEX uq_payouts_source ON acct.payouts USING btree (tenant_id, source, source_ref) WHERE ((source <> ''::text) AND (kind = 'payout'::text));
ALTER TABLE acct.payouts ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_confidential ON acct.payouts AS RESTRICTIVE USING (((confidential = ''::text) OR (user_id = ( SELECT core.me() AS me)) OR (( SELECT core.scope(payouts.confidential) AS scope) = 'all'::text))) WITH CHECK (((confidential = ''::text) OR (user_id = ( SELECT core.me() AS me)) OR (( SELECT core.scope(payouts.confidential) AS scope) = 'all'::text)));
CREATE POLICY p_scope ON acct.payouts USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER payout_protected BEFORE UPDATE ON acct.payouts FOR EACH ROW EXECUTE FUNCTION acct.protect_payout();
CREATE TRIGGER t_payouts_entity BEFORE INSERT ON acct.payouts FOR EACH ROW EXECUTE FUNCTION core.fill_entity();
ALTER TABLE acct.payouts ADD CONSTRAINT payouts_entity_id_fkey FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id);
ALTER TABLE acct.payouts ADD CONSTRAINT payouts_requested_by_fkey FOREIGN KEY (requested_by) REFERENCES core.users(id);
ALTER TABLE acct.payouts ADD CONSTRAINT payouts_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE acct.payouts ADD CONSTRAINT payouts_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT,UPDATE ON TABLE acct.payouts TO barista_app;

-- ── acct.payout_allocations ────────────────────────────────────────────────
CREATE TABLE acct.payout_allocations (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    payout_id uuid NOT NULL,
    payable_id uuid NOT NULL,
    amount_vnd bigint NOT NULL,
    CONSTRAINT payout_allocations_amount_vnd_check CHECK ((amount_vnd > 0))
);

ALTER TABLE acct.payout_allocations FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.payout_allocations IS 'parent=acct.payouts';
ALTER TABLE acct.payout_allocations ADD CONSTRAINT payout_allocations_pkey PRIMARY KEY (id);
ALTER TABLE acct.payout_allocations ADD CONSTRAINT payout_allocations_tenant_id_payout_id_payable_id_key UNIQUE (tenant_id, payout_id, payable_id);
CREATE INDEX payout_allocations_payable ON acct.payout_allocations USING btree (tenant_id, payable_id);
ALTER TABLE acct.payout_allocations ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.payout_allocations USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.payouts p
  WHERE (p.id = payout_allocations.payout_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.payouts p
  WHERE (p.id = payout_allocations.payout_id)))));
CREATE TRIGGER allocation_immutable BEFORE DELETE OR UPDATE ON acct.payout_allocations FOR EACH ROW EXECUTE FUNCTION acct.immutable_settlement_fact();
CREATE TRIGGER allocation_party BEFORE INSERT ON acct.payout_allocations FOR EACH ROW EXECUTE FUNCTION acct.check_allocation_party();
ALTER TABLE acct.payout_allocations ADD CONSTRAINT payout_allocations_tenant_id_payable_id_fkey FOREIGN KEY (tenant_id, payable_id) REFERENCES acct.payables(tenant_id, id);
ALTER TABLE acct.payout_allocations ADD CONSTRAINT payout_allocations_tenant_id_payout_id_fkey FOREIGN KEY (tenant_id, payout_id) REFERENCES acct.payouts(tenant_id, id);
GRANT SELECT,INSERT ON TABLE acct.payout_allocations TO barista_app;

-- ── acct.placement_receipts ────────────────────────────────────────────────
CREATE TABLE acct.placement_receipts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    line_id uuid NOT NULL,
    amount_vnd bigint NOT NULL,
    journal_id uuid NOT NULL,
    source text NOT NULL,
    source_ref text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT placement_receipts_amount_vnd_check CHECK ((amount_vnd <> 0)),
    CONSTRAINT placement_receipts_source_check CHECK ((source ~ '^[a-z_]+\.[a-z_]+$'::text)),
    CONSTRAINT placement_receipts_source_ref_check CHECK (((length(source_ref) >= 1) AND (length(source_ref) <= 200)))
);

ALTER TABLE acct.placement_receipts FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.placement_receipts IS 'parent=acct.statement_lines';
ALTER TABLE acct.placement_receipts ADD CONSTRAINT placement_receipts_pkey PRIMARY KEY (id);
ALTER TABLE acct.placement_receipts ADD CONSTRAINT placement_receipts_tenant_id_journal_id_key UNIQUE (tenant_id, journal_id);
CREATE INDEX idx_placement_receipts_line ON acct.placement_receipts USING btree (tenant_id, line_id);
ALTER TABLE acct.placement_receipts ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.placement_receipts USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.bank_lines p
  WHERE (p.id = placement_receipts.line_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.bank_lines p
  WHERE (p.id = placement_receipts.line_id)))));
CREATE TRIGGER placement_receipt_immutable BEFORE DELETE OR UPDATE ON acct.placement_receipts FOR EACH ROW EXECUTE FUNCTION acct.immutable_settlement_fact();
ALTER TABLE acct.placement_receipts ADD CONSTRAINT placement_receipts_tenant_id_line_id_fkey FOREIGN KEY (tenant_id, line_id) REFERENCES acct.bank_lines(tenant_id, id);
GRANT SELECT,INSERT ON TABLE acct.placement_receipts TO barista_app;

-- ── acct.receivables ───────────────────────────────────────────────────────
CREATE TABLE acct.receivables (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    source text NOT NULL,
    source_ref text NOT NULL,
    label text NOT NULL,
    party text DEFAULT ''::text NOT NULL,
    nature text NOT NULL,
    amount_vnd bigint NOT NULL,
    fee_vnd bigint DEFAULT 0 NOT NULL,
    revenue_account text DEFAULT ''::text NOT NULL,
    payee_key text DEFAULT ''::text NOT NULL,
    payee_name text DEFAULT ''::text NOT NULL,
    match_hints text[] DEFAULT '{}'::text[] NOT NULL,
    paid_vnd bigint DEFAULT 0 NOT NULL,
    issued_on date DEFAULT core.today() NOT NULL,
    due_on date NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    owner_id uuid,
    team_id uuid,
    followed_at timestamp with time zone,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    receivable_account text DEFAULT 'receivable:customers'::text NOT NULL,
    match_keys text[] DEFAULT '{}'::text[] NOT NULL,
    recognized_key text DEFAULT ''::text NOT NULL,
    entity_id uuid NOT NULL,
    invoice_no text DEFAULT ''::text NOT NULL,
    invoice_on date,
    invoiced_by uuid,
    credited_vnd bigint DEFAULT 0 NOT NULL,
    category text DEFAULT ''::text NOT NULL,
    party_id uuid,
    issued_amount_vnd bigint NOT NULL,
    issued_fee_vnd bigint NOT NULL,
    CONSTRAINT receivables_amount_vnd_check CHECK ((amount_vnd > 0)),
    CONSTRAINT receivables_category_check CHECK ((category ~ '^[a-z0-9_]{0,40}$'::text)),
    CONSTRAINT receivables_check CHECK (((fee_vnd >= 0) AND (fee_vnd <= amount_vnd))),
    CONSTRAINT receivables_check1 CHECK (((paid_vnd >= 0) AND (paid_vnd <= amount_vnd))),
    CONSTRAINT receivables_check2 CHECK (((nature <> 'revenue'::text) OR ((revenue_account <> ''::text) AND (fee_vnd = amount_vnd) AND (payee_key = ''::text)))),
    CONSTRAINT receivables_check3 CHECK (((nature <> 'pass_through'::text) OR ((payee_key <> ''::text) AND ((fee_vnd = 0) OR (revenue_account <> ''::text))))),
    CONSTRAINT receivables_check4 CHECK (((nature <> 'deposit'::text) OR ((payee_key <> ''::text) AND (fee_vnd = 0)))),
    CONSTRAINT receivables_code_check CHECK ((code ~ '^[0-9A-Z][0-9A-Z-]{3,40}$'::text)),
    CONSTRAINT receivables_credited_vnd_check CHECK ((credited_vnd >= 0)),
    CONSTRAINT receivables_deferred_shape CHECK (((nature <> 'deferred'::text) OR ((fee_vnd = 0) AND (revenue_account = ''::text) AND (payee_key = ''::text) AND (category = ''::text)))),
    CONSTRAINT receivables_invoice_no_check CHECK ((invoice_no ~ '^[0-9A-Za-z/._-]{0,40}$'::text)),
    CONSTRAINT receivables_issued_check CHECK (((issued_amount_vnd > 0) AND ((issued_fee_vnd >= 0) AND (issued_fee_vnd <= issued_amount_vnd)))),
    CONSTRAINT receivables_label_check CHECK ((btrim(label) <> ''::text)),
    CONSTRAINT receivables_nature_check CHECK ((nature = ANY (ARRAY['revenue'::text, 'pass_through'::text, 'deposit'::text, 'deferred'::text]))),
    CONSTRAINT receivables_payee_key_check CHECK ((payee_key ~ '^[a-z0-9_-]*$'::text)),
    CONSTRAINT receivables_receivable_account_check CHECK ((receivable_account ~ '^receivable:[a-z_]+$'::text)),
    CONSTRAINT receivables_revenue_account_check CHECK (((revenue_account = ''::text) OR (revenue_account ~ '^revenue:[a-z_]+$'::text))),
    CONSTRAINT receivables_source_check CHECK ((source ~ '^[a-z_]+\.[a-z_]+$'::text)),
    CONSTRAINT receivables_source_ref_check CHECK ((btrim(source_ref) <> ''::text)),
    CONSTRAINT receivables_status_check CHECK ((status = ANY (ARRAY['open'::text, 'partial'::text, 'paid'::text, 'void'::text])))
);

ALTER TABLE acct.receivables FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.receivables IS 'resource=acct';
COMMENT ON COLUMN acct.receivables.party IS 'Tên hiện của bên nợ — bản chụp parties.display_name lúc ghi, MỘT nơi ghi (acct.issue_receivable); nguồn sự thật là party_id (0177)';
COMMENT ON COLUMN acct.receivables.party_id IS 'Bên nợ = định danh trong parties (không khoá ngoại chéo module, 0177); trống = khoản chưa chạy bù / không có tên bên trả';
ALTER TABLE acct.receivables ADD CONSTRAINT receivables_pkey PRIMARY KEY (id);
ALTER TABLE acct.receivables ADD CONSTRAINT receivables_tenant_id_code_key UNIQUE (tenant_id, code);
ALTER TABLE acct.receivables ADD CONSTRAINT receivables_tenant_id_id UNIQUE (tenant_id, id);
ALTER TABLE acct.receivables ADD CONSTRAINT receivables_tenant_id_source_source_ref_key UNIQUE (tenant_id, source, source_ref);
CREATE INDEX idx_receivables_open ON acct.receivables USING btree (tenant_id, due_on) WHERE (status = ANY (ARRAY['open'::text, 'partial'::text]));
CREATE INDEX idx_receivables_party ON acct.receivables USING btree (tenant_id, party_id) WHERE (party_id IS NOT NULL);
CREATE INDEX idx_receivables_party_todo ON acct.receivables USING btree (tenant_id) WHERE ((party_id IS NULL) AND (party <> ''::text));
ALTER TABLE acct.receivables ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.receivables USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER t_receivable_issued_facts BEFORE INSERT OR UPDATE ON acct.receivables FOR EACH ROW EXECUTE FUNCTION acct.receivable_issued_facts();
CREATE TRIGGER t_receivables_entity BEFORE INSERT ON acct.receivables FOR EACH ROW EXECUTE FUNCTION core.fill_entity();
ALTER TABLE acct.receivables ADD CONSTRAINT receivables_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE acct.receivables ADD CONSTRAINT receivables_entity_id_fkey FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id);
ALTER TABLE acct.receivables ADD CONSTRAINT receivables_invoiced_by_fkey FOREIGN KEY (invoiced_by) REFERENCES core.users(id);
ALTER TABLE acct.receivables ADD CONSTRAINT receivables_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES core.users(id);
ALTER TABLE acct.receivables ADD CONSTRAINT receivables_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE acct.receivables ADD CONSTRAINT receivables_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE acct.receivables TO barista_app;

-- ── acct.payments ──────────────────────────────────────────────────────────
CREATE TABLE acct.payments (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    receivable_id uuid NOT NULL,
    line_id uuid NOT NULL,
    amount_vnd bigint NOT NULL,
    fee_vnd bigint DEFAULT 0 NOT NULL,
    received_on date NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    entity_id uuid NOT NULL,
    CONSTRAINT payments_amount_vnd_check CHECK ((amount_vnd > 0)),
    CONSTRAINT payments_check CHECK (((fee_vnd >= 0) AND (fee_vnd <= amount_vnd)))
);

ALTER TABLE acct.payments FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.payments IS 'parent=acct.receivables';
ALTER TABLE acct.payments ADD CONSTRAINT payments_pkey PRIMARY KEY (id);
ALTER TABLE acct.payments ADD CONSTRAINT payments_tenant_id_id UNIQUE (tenant_id, id);
ALTER TABLE acct.payments ADD CONSTRAINT payments_tenant_id_id_receivable_id_key UNIQUE (tenant_id, id, receivable_id);
CREATE INDEX idx_payments_line ON acct.payments USING btree (line_id);
CREATE INDEX idx_payments_receivable ON acct.payments USING btree (receivable_id);
ALTER TABLE acct.payments ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.payments USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.receivables p
  WHERE (p.id = payments.receivable_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.receivables p
  WHERE (p.id = payments.receivable_id)))));
CREATE TRIGGER t_payments_entity BEFORE INSERT ON acct.payments FOR EACH ROW EXECUTE FUNCTION core.fill_entity();
ALTER TABLE acct.payments ADD CONSTRAINT payments_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE acct.payments ADD CONSTRAINT payments_entity_id_fkey FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id);
ALTER TABLE acct.payments ADD CONSTRAINT payments_line_id_fkey FOREIGN KEY (tenant_id, line_id) REFERENCES acct.bank_lines(tenant_id, id);
ALTER TABLE acct.payments ADD CONSTRAINT payments_receivable_id_fkey FOREIGN KEY (tenant_id, receivable_id) REFERENCES acct.receivables(tenant_id, id);
ALTER TABLE acct.payments ADD CONSTRAINT payments_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE acct.payments TO barista_app;

-- ── acct.corrections ───────────────────────────────────────────────────────
CREATE TABLE acct.corrections (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    kind text NOT NULL,
    receivable_id uuid NOT NULL,
    payment_id uuid,
    amount_vnd bigint NOT NULL,
    reason text NOT NULL,
    corrects text DEFAULT ''::text NOT NULL,
    corrected_on date NOT NULL,
    journal_id uuid NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT corrections_amount_vnd_check CHECK ((amount_vnd > 0)),
    CONSTRAINT corrections_kind_check CHECK ((kind = ANY (ARRAY['payment_reversal'::text, 'receivable_credit'::text]))),
    CONSTRAINT corrections_parent_check CHECK (((kind = 'payment_reversal'::text) = (payment_id IS NOT NULL))),
    CONSTRAINT corrections_reason_check CHECK ((btrim(reason) <> ''::text))
);

ALTER TABLE acct.corrections FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.corrections IS 'parent=acct.receivables';
COMMENT ON COLUMN acct.corrections.kind IS 'payment_reversal = đảo (một phần) một phiếu thu: tiền về lại chưa phân bổ; receivable_credit = giấy báo có: giảm số phải thu';
COMMENT ON COLUMN acct.corrections.corrects IS 'Chứng từ / lần sửa mà dòng này thuộc về — chống lặp khi gọi lại (trống = không chống lặp)';
COMMENT ON COLUMN acct.corrections.corrected_on IS 'Ngày hạch toán của lần sửa (ngày đảo / ngày giấy báo có)';
ALTER TABLE acct.corrections ADD CONSTRAINT corrections_pkey PRIMARY KEY (id);
CREATE INDEX idx_corrections_payment ON acct.corrections USING btree (tenant_id, payment_id) WHERE (payment_id IS NOT NULL);
CREATE INDEX idx_corrections_receivable ON acct.corrections USING btree (tenant_id, receivable_id, kind);
CREATE UNIQUE INDEX uq_corrections_credit_corrects ON acct.corrections USING btree (tenant_id, receivable_id, corrects) WHERE ((kind = 'receivable_credit'::text) AND (corrects <> ''::text));
CREATE UNIQUE INDEX uq_corrections_reversal_corrects ON acct.corrections USING btree (tenant_id, payment_id, corrects) WHERE ((kind = 'payment_reversal'::text) AND (corrects <> ''::text));
ALTER TABLE acct.corrections ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.corrections USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.receivables p
  WHERE (p.id = corrections.receivable_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.receivables p
  WHERE (p.id = corrections.receivable_id)))));
CREATE TRIGGER correction_immutable BEFORE DELETE OR UPDATE ON acct.corrections FOR EACH ROW EXECUTE FUNCTION acct.immutable_settlement_fact();
CREATE TRIGGER payment_reversal_cap BEFORE INSERT ON acct.corrections FOR EACH ROW WHEN ((new.payment_id IS NOT NULL)) EXECUTE FUNCTION acct.payment_reversal_cap();
ALTER TABLE acct.corrections ADD CONSTRAINT corrections_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE acct.corrections ADD CONSTRAINT corrections_tenant_id_payment_id_receivable_id_fkey FOREIGN KEY (tenant_id, payment_id, receivable_id) REFERENCES acct.payments(tenant_id, id, receivable_id);
ALTER TABLE acct.corrections ADD CONSTRAINT corrections_tenant_id_receivable_id_fkey FOREIGN KEY (tenant_id, receivable_id) REFERENCES acct.receivables(tenant_id, id);
GRANT SELECT,INSERT ON TABLE acct.corrections TO barista_app;

-- ── acct.recovery_receipts ─────────────────────────────────────────────────
CREATE TABLE acct.recovery_receipts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    payable_id uuid NOT NULL,
    line_id uuid NOT NULL,
    amount_vnd bigint NOT NULL,
    journal_id uuid NOT NULL,
    CONSTRAINT recovery_receipts_amount_vnd_check CHECK ((amount_vnd > 0))
);

ALTER TABLE acct.recovery_receipts FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.recovery_receipts IS 'parent=acct.payables';
ALTER TABLE acct.recovery_receipts ADD CONSTRAINT recovery_receipts_pkey PRIMARY KEY (id);
ALTER TABLE acct.recovery_receipts ADD CONSTRAINT recovery_receipts_tenant_id_payable_id_line_id_key UNIQUE (tenant_id, payable_id, line_id);
CREATE INDEX idx_recovery_receipts_line ON acct.recovery_receipts USING btree (line_id);
CREATE INDEX recovery_receipts_payable ON acct.recovery_receipts USING btree (tenant_id, payable_id);
ALTER TABLE acct.recovery_receipts ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.recovery_receipts USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.payables p
  WHERE (p.id = recovery_receipts.payable_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.payables p
  WHERE (p.id = recovery_receipts.payable_id)))));
CREATE TRIGGER recovery_immutable BEFORE DELETE OR UPDATE ON acct.recovery_receipts FOR EACH ROW EXECUTE FUNCTION acct.immutable_settlement_fact();
ALTER TABLE acct.recovery_receipts ADD CONSTRAINT recovery_receipts_tenant_id_line_id_fkey FOREIGN KEY (tenant_id, line_id) REFERENCES acct.bank_lines(tenant_id, id);
ALTER TABLE acct.recovery_receipts ADD CONSTRAINT recovery_receipts_tenant_id_payable_id_fkey FOREIGN KEY (tenant_id, payable_id) REFERENCES acct.payables(tenant_id, id);
GRANT SELECT,INSERT ON TABLE acct.recovery_receipts TO barista_app;

-- ── acct.tax_categories ────────────────────────────────────────────────────
CREATE TABLE acct.tax_categories (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    label text NOT NULL,
    treatment text NOT NULL,
    reducible boolean DEFAULT false NOT NULL,
    price_mode text DEFAULT 'exclusive'::text NOT NULL,
    applies_to text[] DEFAULT '{}'::text[] NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    active boolean DEFAULT true NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT tax_categories_check CHECK (((treatment = 'standard'::text) OR (NOT reducible))),
    CONSTRAINT tax_categories_code_check CHECK ((code ~ '^[a-z][a-z0-9_]{1,39}$'::text)),
    CONSTRAINT tax_categories_label_check CHECK ((btrim(label) <> ''::text)),
    CONSTRAINT tax_categories_price_mode_check CHECK ((price_mode = ANY (ARRAY['exclusive'::text, 'inclusive'::text]))),
    CONSTRAINT tax_categories_treatment_check CHECK ((treatment = ANY (ARRAY['standard'::text, 'five'::text, 'zero'::text, 'exempt'::text, 'not_declared'::text])))
);

ALTER TABLE acct.tax_categories FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.tax_categories IS 'resource=acct';
ALTER TABLE acct.tax_categories ADD CONSTRAINT tax_categories_pkey PRIMARY KEY (tenant_id, code);
ALTER TABLE acct.tax_categories ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.tax_categories USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('acct'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE acct.tax_categories ADD CONSTRAINT tax_categories_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE acct.tax_categories ADD CONSTRAINT tax_categories_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT,UPDATE ON TABLE acct.tax_categories TO barista_app;

-- ── acct.vat_invoices ──────────────────────────────────────────────────────
CREATE TABLE acct.vat_invoices (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    receivable_id uuid NOT NULL,
    entity_id uuid NOT NULL,
    kind text NOT NULL,
    adjusts uuid,
    symbol text NOT NULL,
    number text NOT NULL,
    issued_on date NOT NULL,
    category text NOT NULL,
    treatment text NOT NULL,
    rate_bps integer,
    price_mode text NOT NULL,
    base_vnd bigint NOT NULL,
    tax_vnd bigint NOT NULL,
    gross_vnd bigint NOT NULL,
    rule_refs text[] NOT NULL,
    journal_id uuid,
    reason text DEFAULT ''::text NOT NULL,
    issued_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    cancelled_on date,
    cancelled_by uuid,
    cancel_reason text DEFAULT ''::text NOT NULL,
    cancel_journal_id uuid,
    provider text DEFAULT ''::text NOT NULL,
    provider_ref text DEFAULT ''::text NOT NULL,
    CONSTRAINT vat_invoices_base_vnd_check CHECK ((base_vnd >= 0)),
    CONSTRAINT vat_invoices_check CHECK ((gross_vnd = (base_vnd + tax_vnd))),
    CONSTRAINT vat_invoices_check1 CHECK (((rate_bps IS NULL) = (treatment = ANY (ARRAY['exempt'::text, 'not_declared'::text])))),
    CONSTRAINT vat_invoices_check2 CHECK (((rate_bps IS NOT NULL) OR (tax_vnd = 0))),
    CONSTRAINT vat_invoices_check3 CHECK (((kind = 'adjustment'::text) = (adjusts IS NOT NULL))),
    CONSTRAINT vat_invoices_check4 CHECK (((kind = 'invoice'::text) OR ((cancelled_on IS NULL) AND (btrim(reason) <> ''::text)))),
    CONSTRAINT vat_invoices_check5 CHECK (((cancelled_on IS NULL) OR ((btrim(cancel_reason) <> ''::text) AND (cancelled_on >= issued_on)))),
    CONSTRAINT vat_invoices_gross_vnd_check CHECK ((gross_vnd > 0)),
    CONSTRAINT vat_invoices_kind_check CHECK ((kind = ANY (ARRAY['invoice'::text, 'adjustment'::text]))),
    CONSTRAINT vat_invoices_number_check CHECK ((number ~ '^[0-9]{1,12}$'::text)),
    CONSTRAINT vat_invoices_price_mode_check CHECK ((price_mode = ANY (ARRAY['exclusive'::text, 'inclusive'::text]))),
    CONSTRAINT vat_invoices_rate_bps_check CHECK (((rate_bps >= 0) AND (rate_bps <= 10000))),
    CONSTRAINT vat_invoices_rule_refs_check CHECK ((cardinality(rule_refs) > 0)),
    CONSTRAINT vat_invoices_symbol_check CHECK ((symbol ~ '^[0-9A-Z]{1,12}$'::text)),
    CONSTRAINT vat_invoices_tax_vnd_check CHECK ((tax_vnd >= 0)),
    CONSTRAINT vat_invoices_treatment_check CHECK ((treatment = ANY (ARRAY['standard'::text, 'five'::text, 'zero'::text, 'exempt'::text, 'not_declared'::text])))
);

ALTER TABLE acct.vat_invoices FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE acct.vat_invoices IS 'parent=acct.receivables';
ALTER TABLE acct.vat_invoices ADD CONSTRAINT vat_invoices_pkey PRIMARY KEY (id);
ALTER TABLE acct.vat_invoices ADD CONSTRAINT vat_invoices_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_vat_invoices_period ON acct.vat_invoices USING btree (tenant_id, entity_id, issued_on);
CREATE UNIQUE INDEX uq_vat_invoices_active ON acct.vat_invoices USING btree (tenant_id, receivable_id) WHERE ((kind = 'invoice'::text) AND (cancelled_on IS NULL));
CREATE UNIQUE INDEX uq_vat_invoices_number ON acct.vat_invoices USING btree (tenant_id, entity_id, symbol, number);
ALTER TABLE acct.vat_invoices ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON acct.vat_invoices USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.receivables p
  WHERE (p.id = vat_invoices.receivable_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM acct.receivables p
  WHERE (p.id = vat_invoices.receivable_id)))));
CREATE TRIGGER t_vat_invoice_guard BEFORE DELETE OR UPDATE ON acct.vat_invoices FOR EACH ROW EXECUTE FUNCTION acct.vat_invoice_guard();
ALTER TABLE acct.vat_invoices ADD CONSTRAINT vat_invoices_adjusts_fkey FOREIGN KEY (tenant_id, adjusts) REFERENCES acct.vat_invoices(tenant_id, id);
ALTER TABLE acct.vat_invoices ADD CONSTRAINT vat_invoices_cancelled_by_fkey FOREIGN KEY (cancelled_by) REFERENCES core.users(id);
ALTER TABLE acct.vat_invoices ADD CONSTRAINT vat_invoices_entity_id_fkey FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id);
ALTER TABLE acct.vat_invoices ADD CONSTRAINT vat_invoices_issued_by_fkey FOREIGN KEY (issued_by) REFERENCES core.users(id);
ALTER TABLE acct.vat_invoices ADD CONSTRAINT vat_invoices_tenant_id_receivable_id_fkey FOREIGN KEY (tenant_id, receivable_id) REFERENCES acct.receivables(tenant_id, id);
GRANT SELECT,INSERT,UPDATE ON TABLE acct.vat_invoices TO barista_app;
