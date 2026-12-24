-- module: acct
-- ADR 0295 — CHI TIẾT THEO TÀI KHOẢN NGÂN HÀNG của tài khoản sổ cái dùng chung ``cash:bank``. Tổng số dư không đổi; bảng này chỉ nói mỗi bút toán tiền gửi
-- thuộc tài khoản ngân hàng nào của công ty, để sổ khớp được với sao kê từng ngân hàng.
-- * ``side``: ``in`` = dòng Nợ (tiền vào), ``out`` = dòng Có (tiền ra). Chuyển giữa hai tài khoản của cùng pháp nhân là MỘT bút toán có cả hai phía.
-- * Chỉ ghi cho bút toán GỐC: bút toán đảo đọc theo bút toán gốc nó đảo, đổi phía.
-- * Không có dòng = chưa rõ tài khoản nào: báo cáo nêu riêng, không đoán; kế toán bổ sung ở trang bút toán (``acct.set_entry_bank_account``).
-- Chỉ thêm (rolling): bản cũ không ghi bảng này ⇒ bút toán ghi trong lúc phát hành hiện "chưa rõ tài khoản" và bổ sung được.
CREATE TABLE acct.bank_entries (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    journal_id uuid NOT NULL,
    side text NOT NULL,
    bank_account_id uuid NOT NULL,
    created_by uuid DEFAULT core.me(),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    PRIMARY KEY (journal_id, side),
    CONSTRAINT bank_entries_side_check CHECK (side IN ('in', 'out')),
    FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, journal_id) REFERENCES ledger.journals(tenant_id, id),
    FOREIGN KEY (tenant_id, bank_account_id) REFERENCES acct.bank_accounts(tenant_id, id),
    FOREIGN KEY (created_by) REFERENCES core.users(id)
);
COMMENT ON COLUMN acct.bank_entries.side IS 'in = dòng Nợ cash:bank (tiền vào), out = dòng Có (tiền ra)';
CREATE INDEX ix_bank_entries_account ON acct.bank_entries (tenant_id, bank_account_id);
CALL core.secure_table('acct.bank_entries', 'acct');
GRANT SELECT, INSERT, UPDATE ON TABLE acct.bank_entries TO barista_app;

ALTER TABLE acct.opening_lines ADD COLUMN bank_account_id uuid;
ALTER TABLE acct.opening_lines ADD CONSTRAINT opening_lines_bank_account_id_fkey FOREIGN KEY (tenant_id, bank_account_id)
    REFERENCES acct.bank_accounts(tenant_id, id);
COMMENT ON COLUMN acct.opening_lines.bank_account_id IS 'Chỉ dòng số dư cash:bank: số dư của tài khoản ngân hàng nào';

-- ── Bút toán đã có: lấy tài khoản từ chính hồ sơ gốc, chắc trước, suy sau ──
-- (1) dòng tiền về, phiếu chi phí, thanh toán nội bộ ghép dòng tiền ra: hồ sơ ghi rõ tài khoản
INSERT INTO acct.bank_entries (tenant_id, journal_id, side, bank_account_id, created_by)
SELECT l.tenant_id, j.id, 'in', l.bank_account_id, NULL FROM acct.bank_lines l
JOIN ledger.journals j ON j.tenant_id = l.tenant_id AND j.idempotency_key = 'acct.cashin:' || l.id
WHERE l.direction = 'in' AND l.bank_account_id IS NOT NULL;
INSERT INTO acct.bank_entries (tenant_id, journal_id, side, bank_account_id, created_by)
SELECT b.tenant_id, b.journal_id, 'out', b.bank_account_id, NULL FROM acct.bills b WHERE b.bank_account_id IS NOT NULL AND b.pay_account = 'cash:bank'
ON CONFLICT DO NOTHING;
INSERT INTO acct.bank_entries (tenant_id, journal_id, side, bank_account_id, created_by)
SELECT p.tenant_id, j.id, 'out', o.bank_account_id, NULL FROM acct.intercompany_pairs p
JOIN acct.bank_lines o ON o.id = p.out_line_id AND o.direction = 'out'
JOIN ledger.journals j ON j.tenant_id = p.tenant_id AND j.idempotency_key = 'acct.ic:' || p.pair_key || ':dr'
WHERE p.kind = 'settlement' AND p.reverses_id IS NULL AND o.bank_account_id IS NOT NULL
ON CONFLICT DO NOTHING;
-- (2) lệnh chi: dòng tiền ra trên sao kê mang đúng mã giao dịch của lệnh
INSERT INTO acct.bank_entries (tenant_id, journal_id, side, bank_account_id, created_by)
SELECT p.tenant_id, j.id, 'out', o.bank_account_id, NULL FROM acct.payouts p
JOIN acct.bank_lines o ON o.tenant_id = p.tenant_id AND o.direction = 'out' AND o.bank_ref = p.bank_ref AND o.entity_id = p.entity_id
JOIN ledger.journals j ON j.tenant_id = p.tenant_id
    AND j.idempotency_key = CASE p.kind WHEN 'payout' THEN 'acct.payout:' ELSE 'acct.remit_paid:' END || p.id
WHERE p.kind IN ('payout', 'remittance') AND p.status = 'transferred' AND p.bank_ref <> '' AND o.bank_account_id IS NOT NULL
ON CONFLICT DO NOTHING;
-- (3) pháp nhân chỉ khai đúng một tài khoản: mọi bút toán tiền gửi còn lại là của tài khoản đó
INSERT INTO acct.bank_entries (tenant_id, journal_id, side, bank_account_id, created_by)
SELECT DISTINCT j.tenant_id, j.id, CASE WHEN p.amount_vnd > 0 THEN 'in' ELSE 'out' END, one.id, NULL::uuid
FROM (SELECT tenant_id, entity_id, (array_agg(id))[1] AS id FROM acct.bank_accounts GROUP BY tenant_id, entity_id HAVING count(*) = 1) one
JOIN ledger.journals j ON j.tenant_id = one.tenant_id AND j.entity_id = one.entity_id AND j.reverses IS NULL
JOIN ledger.postings p ON p.journal_id = j.id
JOIN ledger.accounts a ON a.id = p.account_id AND a.code = 'cash:bank'
ON CONFLICT DO NOTHING;

-- ── Bút toán là một HỒ SƠ (ADR 0270): lệnh ghi tài khoản ngân hàng mang khoá của bút toán. Ai thấy bút toán (RLS của sổ cái) thì thấy hồ sơ ──
CREATE FUNCTION acct.subject_visible_journal(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM ledger.journals j WHERE j.id = $1) $_$;
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('acct.journal', 'acct.subject_visible_journal', 'finance');
