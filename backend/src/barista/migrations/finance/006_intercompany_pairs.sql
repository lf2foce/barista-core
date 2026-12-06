-- module: acct
-- ADR 0192 — CÔNG NỢ GIỮA CÁC PHÁP NHÂN CÙNG CÔNG TY: mỗi khoản nội bộ là một CẶP — hai chân, mỗi chân một bút toán ở sổ pháp nhân của nó, cùng MỘT mã cặp
-- (``pair_key`` = tham chiếu ``source_ref`` của cả hai bút toán). Bảng này là SỔ SỰ KIỆN của cặp (ai lập, loại, hai pháp nhân, chứng từ, dòng sao kê / phiếu
-- thu sinh ra cặp) — KHÔNG phải số dư: số dư nội bộ và phép đối chiếu hai sổ tính từ dòng bút toán (``ledger.ref_totals``), không cột cộng sẵn.
-- * ``creditor_entity_id`` = bên CHO NỢ (sổ bên này ghi phải thu nội bộ ``ic_due:<mã bên kia>``), ``debtor_entity_id`` = bên NỢ (``ic_owed:<mã bên kia>``).
-- * ``kind``: collection = tiền về tài khoản pháp nhân này cho khoản phải thu của pháp nhân kia (một phiếu thu — ``payment_id``); service_invoice / paid_on_behalf /
--   netting = lệnh ghi cặp có duyệt; settlement = thanh toán nội bộ bằng HAI dòng sao kê (vào ở bên nhận ``in_line_id``, ra ở bên trả ``out_line_id``).
-- * Dòng có ``reverses_id`` = lần ĐẢO CẢ HAI CHÂN của cặp đó (mỗi cặp đảo một lần, cùng mã cặp). Đảo một phần phiếu thu của cặp thu hộ đi qua
--   ``acct.corrections`` (như phiếu thu thường), bút toán đảo mang đúng mã cặp — không thêm dòng ở đây.
-- * Chỉ thêm: vai ứng dụng chỉ SELECT / INSERT. Dòng sao kê chiều ``in`` của cặp thanh toán là một loại phần phân bổ của dòng ⇒ hàm "lệch" của dòng sao kê
--   cộng thêm phần này (định nghĩa duy nhất — 003_restore_policy).
-- Chỉ thêm — bản cũ không đọc / ghi bảng mới, hàm lệch mới cộng thêm 0 khi chưa có cặp nào ⇒ chạy cùng lúc được (rolling).

CREATE TABLE acct.intercompany_pairs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    pair_key text NOT NULL,
    kind text NOT NULL,
    creditor_entity_id uuid NOT NULL,
    debtor_entity_id uuid NOT NULL,
    amount_vnd bigint NOT NULL,
    posted_on date NOT NULL,
    line_key text NOT NULL,
    doc text DEFAULT ''::text NOT NULL,
    reason text DEFAULT ''::text NOT NULL,
    payment_id uuid,
    in_line_id uuid,
    out_line_id uuid,
    reverses_id uuid,
    created_by uuid DEFAULT core.me(),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, line_key),
    CONSTRAINT intercompany_pairs_kind_check CHECK (kind IN ('collection', 'service_invoice', 'paid_on_behalf', 'netting', 'settlement')),
    CONSTRAINT intercompany_pairs_two_entities_check CHECK (creditor_entity_id <> debtor_entity_id),
    CONSTRAINT intercompany_pairs_amount_check CHECK (amount_vnd > 0),
    CONSTRAINT intercompany_pairs_key_check CHECK (btrim(pair_key) <> '' AND btrim(line_key) <> ''),
    CONSTRAINT intercompany_pairs_payment_check CHECK ((kind = 'collection') = (payment_id IS NOT NULL)),
    CONSTRAINT intercompany_pairs_lines_check CHECK ((kind = 'settlement') = (in_line_id IS NOT NULL)
                                                     AND (out_line_id IS NULL OR (kind = 'settlement' AND reverses_id IS NULL))),
    FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, creditor_entity_id) REFERENCES core.legal_entities(tenant_id, id),
    FOREIGN KEY (tenant_id, debtor_entity_id) REFERENCES core.legal_entities(tenant_id, id),
    FOREIGN KEY (tenant_id, payment_id) REFERENCES acct.payments(tenant_id, id),
    FOREIGN KEY (tenant_id, in_line_id) REFERENCES acct.bank_lines(tenant_id, id),
    FOREIGN KEY (tenant_id, out_line_id) REFERENCES acct.bank_lines(tenant_id, id),
    FOREIGN KEY (tenant_id, reverses_id) REFERENCES acct.intercompany_pairs(tenant_id, id),
    FOREIGN KEY (created_by) REFERENCES core.users(id)
);
COMMENT ON TABLE acct.intercompany_pairs IS 'resource=acct';
COMMENT ON COLUMN acct.intercompany_pairs.pair_key IS 'Mã cặp — tham chiếu (source_ref) của CẢ HAI bút toán; lần đảo cả cặp dùng lại đúng mã này';
COMMENT ON COLUMN acct.intercompany_pairs.line_key IS 'Mã dòng chống lặp: gửi lại cùng mã ⇒ không ghi lần hai; khác dữ kiện ⇒ xung đột';
CREATE UNIQUE INDEX ux_intercompany_pairs_key ON acct.intercompany_pairs (tenant_id, pair_key) WHERE reverses_id IS NULL;
CREATE UNIQUE INDEX ux_intercompany_pairs_reverse_once ON acct.intercompany_pairs (tenant_id, reverses_id) WHERE reverses_id IS NOT NULL;
CREATE UNIQUE INDEX ux_intercompany_pairs_payment ON acct.intercompany_pairs (tenant_id, payment_id) WHERE payment_id IS NOT NULL;
CREATE INDEX ix_intercompany_pairs_entities ON acct.intercompany_pairs (tenant_id, creditor_entity_id, debtor_entity_id, posted_on);
CREATE INDEX ix_intercompany_pairs_in_line ON acct.intercompany_pairs (tenant_id, in_line_id) WHERE in_line_id IS NOT NULL;
CREATE INDEX ix_intercompany_pairs_out_line ON acct.intercompany_pairs (tenant_id, out_line_id) WHERE out_line_id IS NOT NULL;
CALL core.secure_table('acct.intercompany_pairs', 'acct');
GRANT SELECT, INSERT ON TABLE acct.intercompany_pairs TO barista_app;

-- Định nghĩa "lệch" phía sao kê (003_restore_policy) + phần phân bổ của dòng chiều ``in`` vào cặp thanh toán nội bộ (gốc − lần đảo cả cặp).
CREATE OR REPLACE FUNCTION acct.bank_lines_off_receipts() RETURNS SETOF acct.bank_lines
    LANGUAGE sql STABLE
    AS $$
    SELECT l.* FROM acct.bank_lines l
    LEFT JOIN (SELECT p.line_id AS id, sum(p.amount_vnd) - coalesce(sum(x.reversed_vnd), 0) AS net_vnd
               FROM acct.payments p LEFT JOIN (SELECT payment_id, sum(amount_vnd) AS reversed_vnd FROM acct.corrections WHERE payment_id IS NOT NULL GROUP BY payment_id) x
                 ON x.payment_id = p.id
               WHERE p.line_id IS NOT NULL GROUP BY p.line_id) pay ON pay.id = l.id
    LEFT JOIN (SELECT line_id AS id, sum(amount_vnd) AS v FROM acct.recovery_receipts GROUP BY line_id) rec ON rec.id = l.id
    LEFT JOIN (SELECT line_id AS id, sum(amount_vnd) AS v FROM acct.placement_receipts GROUP BY line_id) plc ON plc.id = l.id
    LEFT JOIN (SELECT line_id AS id, sum(amount_vnd) AS v FROM acct.line_deductions GROUP BY line_id) ded ON ded.id = l.id
    LEFT JOIN (SELECT in_line_id AS id, sum(CASE WHEN reverses_id IS NULL THEN amount_vnd ELSE -amount_vnd END) AS v FROM acct.intercompany_pairs
               WHERE kind = 'settlement' GROUP BY in_line_id) icp ON icp.id = l.id
    WHERE l.direction = 'in' AND (l.allocated_vnd > l.amount_vnd + l.deducted_vnd OR l.deducted_vnd <> coalesce(ded.v, 0)
       OR l.allocated_vnd <> coalesce(pay.net_vnd, 0) + coalesce(rec.v, 0) + coalesce(plc.v, 0) + coalesce(icp.v, 0))
$$;
COMMENT ON FUNCTION acct.bank_lines_off_receipts() IS 'Dòng tiền về lệch với phiếu thu / thu hồi / tiền đặt / khấu trừ / thanh toán nội bộ (lỗi phần mềm) — định nghĩa duy nhất của "lệch tiền" phía sao kê';

-- Cặp là loại HỒ SƠ của lõi (ADR 0270): lệnh trên cặp mang khoá dòng gốc của cặp; ai thấy dòng ``acct.intercompany_pairs`` (RLS) thấy hồ sơ.
CREATE FUNCTION acct.subject_visible_intercompany_pair(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM acct.intercompany_pairs p WHERE p.id = $1) $_$;
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('acct.intercompany_pair', 'acct.subject_visible_intercompany_pair', 'finance');
