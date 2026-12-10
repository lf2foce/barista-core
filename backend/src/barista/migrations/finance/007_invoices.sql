-- module: acct, core — lý do: hai lệnh huỷ / điều chỉnh hoá đơn đổi tên ⇒ luật duyệt của mọi công ty (core.approval_rules) đổi theo, cùng chuỗi duyệt
-- ADR 0286 — HOÁ ĐƠN – PHÂN BỔ – CÔNG NỢ: một nguồn hoá đơn ở Kế toán.
-- * ``acct.invoices`` = ĐẦU hoá đơn (pháp nhân, loại, ký hiệu / số, ngày lập, MỘT bên mua, đã ghi thuế hay chỉ có số, huỷ).
-- * ``acct.invoice_lines`` = DÒNG hoá đơn, mỗi dòng gắn đúng MỘT khoản phải thu (phân bổ): giá tính thuế / thuế / tổng, mức đã chụp, phần thuế đã cộng vào khoản,
--   bút toán thuế của dòng (mang mã khoản ở tham chiếu — sổ chi tiết công nợ theo khoản như mọi bút toán khác của khoản).
--   Nhiều–nhiều: một hoá đơn nhiều khoản, một khoản nhiều hoá đơn.
-- * Thay hai nguồn cũ: cột ``receivables.invoice_no / invoice_on / invoiced_by`` (số ghi ngoài) và bảng ``acct.vat_invoices`` (một hoá đơn một khoản).
--   Số ghi ngoài đang có chuyển sang thành hoá đơn "chỉ có số"; ``vat_invoices`` không có dòng nào ở bản cài nào (bộ quy định vn-vat phát hành ở trạng thái
--   giả định ⇒ lệnh ghi cũ chưa từng chạy được) — còn dòng thì DỪNG, không đoán cách chuyển. Luật duyệt của hai lệnh đổi tên (``cancel_vat_invoice`` ⇒ ``cancel_invoice``, ``adjust_vat_invoice`` ⇒
--   ``adjust_invoice``) đổi theo ở mọi công ty — cùng chuỗi duyệt.
-- * Hàm ``acct.receivable_vat(id, original)``: phần thuế GTGT nằm trong số phải thu của MỘT khoản — định nghĩa duy nhất (gói đọc qua ``receivables_for`` /
--   ``receipt_facts`` để tính phần đã thu trước thuế).
-- Bỏ cột mà bản cũ còn đọc ⇒ CẦN DỪNG DỊCH VỤ (``deployment.json``).

CREATE TABLE acct.invoices (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    entity_id uuid NOT NULL,
    kind text NOT NULL,
    adjusts uuid,
    symbol text DEFAULT ''::text NOT NULL,
    number text DEFAULT ''::text NOT NULL,
    issued_on date NOT NULL,
    party_id uuid,
    party text DEFAULT ''::text NOT NULL,
    taxed boolean NOT NULL,
    basis text NOT NULL,
    reason text DEFAULT ''::text NOT NULL,
    issued_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    cancelled_on date,
    cancelled_by uuid,
    cancel_reason text DEFAULT ''::text NOT NULL,
    provider text DEFAULT ''::text NOT NULL,
    provider_ref text DEFAULT ''::text NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (tenant_id, id),
    CONSTRAINT invoices_kind_check CHECK (kind IN ('invoice', 'adjustment')),
    CONSTRAINT invoices_adjusts_check CHECK ((kind = 'adjustment') = (adjusts IS NOT NULL)),
    CONSTRAINT invoices_adjustment_check CHECK (kind = 'invoice' OR (taxed AND cancelled_on IS NULL AND btrim(reason) <> '' AND number <> '')),
    CONSTRAINT invoices_basis_check CHECK (basis IN ('number', 'document', 'rules') AND (basis = 'number') = (NOT taxed)),
    CONSTRAINT invoices_symbol_check CHECK (symbol ~ '^[0-9A-Z]{0,12}$'),
    CONSTRAINT invoices_number_check CHECK (number ~ '^[0-9]{0,12}$'),
    CONSTRAINT invoices_number_or_history_check CHECK (number <> '' OR basis = 'document'),
    CONSTRAINT invoices_cancel_check CHECK (cancelled_on IS NULL OR (btrim(cancel_reason) <> '' AND cancelled_on >= issued_on)),
    FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id),
    FOREIGN KEY (tenant_id, adjusts) REFERENCES acct.invoices(tenant_id, id),
    FOREIGN KEY (issued_by) REFERENCES core.users(id),
    FOREIGN KEY (cancelled_by) REFERENCES core.users(id)
);
COMMENT ON TABLE acct.invoices IS 'resource=acct';
COMMENT ON COLUMN acct.invoices.taxed IS 'true = thuế GTGT đã ghi sổ (công ty bật thuế đầu ra); false = chỉ có số (đối soát, mốc xuất hoá đơn)';
COMMENT ON COLUMN acct.invoices.basis IS 'Nguồn số thuế: number = chỉ có số; document = số trên chứng từ (người ghi điền / nạp lịch sử); rules = tính theo loại thuế × bộ quy định';
COMMENT ON COLUMN acct.invoices.number IS 'Trống chỉ khi hoá đơn lịch sử thiếu số ở hệ cũ — kế toán điền một lần (acct.set_invoice_number)';
CREATE UNIQUE INDEX ux_invoices_number ON acct.invoices (tenant_id, entity_id, symbol, number) WHERE symbol <> '' AND number <> '';
CREATE INDEX ix_invoices_number ON acct.invoices (tenant_id, number) WHERE number <> '';
CREATE INDEX ix_invoices_period ON acct.invoices (tenant_id, entity_id, issued_on);
CALL core.secure_table('acct.invoices', 'acct');
GRANT SELECT, INSERT, UPDATE ON TABLE acct.invoices TO barista_app;

CREATE TABLE acct.invoice_lines (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    invoice_id uuid NOT NULL,
    seq integer NOT NULL,
    receivable_id uuid NOT NULL,
    category text DEFAULT ''::text NOT NULL,
    treatment text,
    rate_bps integer,
    price_mode text DEFAULT 'exclusive'::text NOT NULL,
    base_vnd bigint,
    tax_vnd bigint DEFAULT 0 NOT NULL,
    gross_vnd bigint NOT NULL,
    added_vnd bigint DEFAULT 0 NOT NULL,
    rule_refs text[] DEFAULT '{}'::text[] NOT NULL,
    journal_id uuid,
    PRIMARY KEY (id),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, invoice_id, seq),
    CONSTRAINT invoice_lines_amounts_check CHECK (gross_vnd > 0 AND tax_vnd >= 0 AND added_vnd >= 0 AND added_vnd <= tax_vnd
                                                  AND (base_vnd IS NULL OR (base_vnd >= 0 AND gross_vnd = base_vnd + tax_vnd))),
    CONSTRAINT invoice_lines_treatment_check CHECK (treatment IS NULL OR treatment IN ('standard', 'five', 'zero', 'exempt', 'not_declared')),
    CONSTRAINT invoice_lines_rate_check CHECK ((rate_bps IS NULL OR rate_bps BETWEEN 0 AND 10000)
                                               AND (treatment IS NULL OR (rate_bps IS NULL) = (treatment IN ('exempt', 'not_declared')))
                                               AND (rate_bps IS NOT NULL OR tax_vnd = 0)),
    CONSTRAINT invoice_lines_untaxed_check CHECK (treatment IS NOT NULL OR (base_vnd IS NULL AND tax_vnd = 0 AND rate_bps IS NULL)),
    CONSTRAINT invoice_lines_price_mode_check CHECK (price_mode IN ('exclusive', 'inclusive') AND (price_mode = 'exclusive' OR added_vnd = 0)),
    FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, invoice_id) REFERENCES acct.invoices(tenant_id, id),
    FOREIGN KEY (tenant_id, receivable_id) REFERENCES acct.receivables(tenant_id, id)
);
COMMENT ON COLUMN acct.invoice_lines.journal_id IS 'Bút toán thuế (hoặc điều chỉnh giảm) của dòng — tham chiếu = mã khoản phải thu';
COMMENT ON COLUMN acct.invoice_lines.added_vnd IS 'Phần thuế đã CỘNG vào số phải thu (giá chưa gồm thuế) — huỷ hoá đơn trả lại đúng số này';
CREATE INDEX ix_invoice_lines_receivable ON acct.invoice_lines (tenant_id, receivable_id);
CALL core.secure_child('acct.invoice_lines', 'acct.receivables', 'receivable_id');
GRANT SELECT, INSERT ON TABLE acct.invoice_lines TO barista_app;

-- chỉ thêm: dòng không sửa / xoá; đầu hoá đơn chỉ ghi huỷ một lần, hoặc điền số MỘT lần cho hoá đơn lịch sử thiếu số
CREATE FUNCTION acct.invoice_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Hoá đơn chỉ thêm — không xoá (huỷ bằng bút toán đảo)';
    END IF;
    IF OLD.number = '' AND NEW.number <> '' AND OLD.cancelled_on IS NULL AND NEW.cancelled_on IS NULL
       AND (to_jsonb(NEW) - ARRAY['symbol', 'number']) IS NOT DISTINCT FROM (to_jsonb(OLD) - ARRAY['symbol', 'number']) THEN
        RETURN NEW;
    END IF;
    IF OLD.cancelled_on IS NOT NULL
       OR NEW.cancelled_on IS NULL
       OR (to_jsonb(NEW) - ARRAY['cancelled_on', 'cancelled_by', 'cancel_reason'])
          IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['cancelled_on', 'cancelled_by', 'cancel_reason']) THEN
        RAISE EXCEPTION 'Hoá đơn chỉ thêm — chỉ được ghi huỷ một lần (hoặc điền số một lần cho hoá đơn thiếu số)';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER t_invoice_guard BEFORE DELETE OR UPDATE ON acct.invoices FOR EACH ROW EXECUTE FUNCTION acct.invoice_guard();

CREATE FUNCTION acct.invoice_line_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    RAISE EXCEPTION 'Dòng hoá đơn chỉ thêm — sửa bằng huỷ / điều chỉnh hoá đơn';
END $$;
CREATE TRIGGER t_invoice_line_guard BEFORE DELETE OR UPDATE ON acct.invoice_lines FOR EACH ROW EXECUTE FUNCTION acct.invoice_line_guard();

-- Phần thuế GTGT trong số phải thu của MỘT khoản: thuế của các dòng thuộc hoá đơn đã ghi thuế còn hiệu lực, trừ thuế của hoá đơn điều chỉnh giảm.
-- ``original`` = số GỐC trước giấy báo có (``receipt_facts`` cộng lại giấy báo có vào số phải thu) ⇒ không trừ điều chỉnh giảm.
CREATE FUNCTION acct.receivable_vat(p_receivable uuid, p_original boolean DEFAULT false) RETURNS bigint
    LANGUAGE sql STABLE
    AS $$
    SELECT coalesce(sum(CASE WHEN i.kind = 'invoice' THEN l.tax_vnd ELSE -l.tax_vnd END)
                    FILTER (WHERE i.kind = 'invoice' OR NOT p_original), 0)::bigint
    FROM acct.invoice_lines l JOIN acct.invoices i ON i.tenant_id = l.tenant_id AND i.id = l.invoice_id
    WHERE l.receivable_id = p_receivable AND i.taxed AND i.cancelled_on IS NULL
$$;
COMMENT ON FUNCTION acct.receivable_vat(uuid, boolean) IS 'Phần thuế GTGT nằm trong số phải thu của một khoản (ADR 0286) — định nghĩa duy nhất';

-- ── chuyển dữ liệu đang có ──
-- (1) hoá đơn GTGT kiểu cũ: không bản cài nào có (xem đầu file) — có thì dừng để người quyết, không chuyển mò
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM acct.vat_invoices) THEN
        RAISE EXCEPTION 'acct.vat_invoices còn dòng — ADR 0286 chưa có đường chuyển tự động (bút toán thuế mang khoá cũ); chuyển tay trước khi chạy migration này';
    END IF;
END $$;

-- (2) số hoá đơn ghi ngoài trên khoản (không kèm hoá đơn GTGT còn hiệu lực) ⇒ hoá đơn "chỉ có số"; cùng pháp nhân + số + bên mua = MỘT hoá đơn nhiều khoản.
-- Ký hiệu = phần trước số (chỉ giữ chữ in hoa / số, tối đa 12), số = các chữ số cuối (tối đa 12).
CREATE TEMP TABLE _old_numbers ON COMMIT DROP AS
SELECT r.tenant_id, r.entity_id, r.id AS receivable_id, r.amount_vnd, r.party_id, r.party, r.invoiced_by, r.created_at,
       coalesce(r.invoice_on, r.issued_on, r.created_at::date) AS issued_on,
       left(regexp_replace(upper(coalesce(substring(r.invoice_no FROM '^(.*?)[^0-9]*[0-9]+$'), '')), '[^0-9A-Z]', '', 'g'), 12) AS symbol,
       right(substring(r.invoice_no FROM '([0-9]+)$'), 12) AS number
FROM acct.receivables r
WHERE r.invoice_no <> '' AND r.status <> 'void' AND r.invoice_no ~ '[0-9]$'
  AND NOT EXISTS (SELECT 1 FROM acct.vat_invoices v WHERE v.receivable_id = r.id AND v.kind = 'invoice' AND v.cancelled_on IS NULL);
CREATE TEMP TABLE _old_heads ON COMMIT DROP AS
SELECT gen_random_uuid() AS id, tenant_id, entity_id, symbol, number, party_id, min(party) AS party, min(issued_on) AS issued_on,
       (array_agg(invoiced_by ORDER BY created_at))[1] AS issued_by
FROM _old_numbers GROUP BY tenant_id, entity_id, symbol, number, party_id, CASE WHEN party_id IS NULL THEN lower(party) END;
INSERT INTO acct.invoices (id, tenant_id, entity_id, kind, symbol, number, issued_on, party_id, party, taxed, basis, issued_by)
SELECT h.id, h.tenant_id, h.entity_id, 'invoice', h.symbol, h.number, h.issued_on, h.party_id, h.party, false, 'number', h.issued_by FROM _old_heads h
ON CONFLICT DO NOTHING;
INSERT INTO acct.invoice_lines (tenant_id, invoice_id, seq, receivable_id, gross_vnd)
SELECT o.tenant_id, h.id, row_number() OVER (PARTITION BY h.id ORDER BY o.created_at, o.receivable_id), o.receivable_id, o.amount_vnd
FROM _old_numbers o JOIN _old_heads h ON h.tenant_id = o.tenant_id AND h.entity_id = o.entity_id AND h.symbol = o.symbol AND h.number = o.number
  AND h.party_id IS NOT DISTINCT FROM o.party_id AND (o.party_id IS NOT NULL OR lower(h.party) = lower(o.party))
WHERE EXISTS (SELECT 1 FROM acct.invoices i WHERE i.id = h.id);

-- (3) luật duyệt theo tên lệnh mới (cùng chuỗi)
UPDATE core.approval_rules SET command = 'acct.cancel_invoice' WHERE command = 'acct.cancel_vat_invoice';
UPDATE core.approval_rules SET command = 'acct.adjust_invoice' WHERE command = 'acct.adjust_vat_invoice';

-- ── bỏ nguồn cũ ──
DROP TABLE acct.vat_invoices;
DROP FUNCTION acct.vat_invoice_guard();
ALTER TABLE acct.receivables DROP COLUMN invoice_no, DROP COLUMN invoice_on, DROP COLUMN invoiced_by;
