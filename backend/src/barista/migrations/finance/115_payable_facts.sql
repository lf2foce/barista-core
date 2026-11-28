-- module: acct
-- ADR 0269 (đợt 2, J1) — nghĩa vụ và lệnh chi: một sự thật một chỗ. Cột ``payload`` (jsonb) của ``acct.payables`` / ``acct.payouts`` chép lại các cột
-- của chính dòng (nguồn, tham chiếu, nhãn, số tiền, tài khoản chi phí, pháp nhân, bên nhận) để so chống lặp, đồng thời GIẤU dữ kiện mã đọc: tài khoản nợ
-- gộp, cờ cho cấn ứng, các dòng chi phí. Sau migration này:
--   * dữ kiện là CỘT thật: ``liability_account`` ('' = payable:<bên nhận>), ``allow_offset``, ``basis`` (căn cứ nguồn nêu), ``legacy_kind`` (lệnh chi cũ
--     chưa có phân bổ);
--   * chống lặp so bằng ``request_hash`` — dấu vân tay của yêu cầu lúc lập (``acct.request_hash``: cùng một hàm cho dòng cũ lẫn lời gọi mới, nên gọi lại
--     một nghĩa vụ ghi trước migration vẫn khớp);
--   * nghĩa vụ chia NHIỀU dòng chi phí có dòng riêng ``acct.payable_lines`` (tiền + tài khoản, khoá ngoại cùng công ty, chỉ thêm, thấy theo nghĩa vụ cha —
--     nghĩa vụ mật thì dòng chi phí cũng mật). Một dòng chi phí ⇒ chính là (expense_account, amount_vnd) của nghĩa vụ, không chép thêm.
-- Bỏ cột mà bản cũ còn ghi ⇒ BẢO TRÌ (deployment.json).
SET LOCAL lock_timeout = '10s';

CREATE FUNCTION acct.request_hash(request JSONB) RETURNS TEXT LANGUAGE sql IMMUTABLE PARALLEL SAFE
 AS $$ SELECT encode(sha256(convert_to(request::text, 'UTF8')), 'hex') $$;
COMMENT ON FUNCTION acct.request_hash(JSONB) IS 'Dấu vân tay của một yêu cầu ghi tiền (dạng chuẩn của jsonb) — so chống lặp mà không lưu lại yêu cầu (ADR 0269)';
GRANT EXECUTE ON FUNCTION acct.request_hash(JSONB) TO barista_app;

-- ── Nghĩa vụ ──
ALTER TABLE acct.payables
 ADD COLUMN liability_account TEXT NOT NULL DEFAULT '' CHECK (liability_account = '' OR liability_account ~ '^[a-z_]+:[^[:space:]]+$'),
 ADD COLUMN allow_offset BOOLEAN NOT NULL DEFAULT false,
 ADD COLUMN basis TEXT NOT NULL DEFAULT '',
 ADD COLUMN request_hash TEXT NOT NULL DEFAULT '' CHECK (request_hash ~ '^([0-9a-f]{64})?$');
COMMENT ON COLUMN acct.payables.liability_account IS 'Tài khoản nợ GỘP nguồn nêu lúc ghi (vd lương); trống = payable:<bên nhận>';
COMMENT ON COLUMN acct.payables.allow_offset IS 'Nguồn cho cấn tiền ứng CÙNG nguồn vào nghĩa vụ này lúc ghi';
COMMENT ON COLUMN acct.payables.basis IS 'Căn cứ nguồn nêu lúc ghi nghĩa vụ / khoản thu hồi';
COMMENT ON COLUMN acct.payables.request_hash IS 'acct.request_hash của yêu cầu lúc lập — gọi lại cùng (nguồn, tham chiếu) khác dấu ⇒ xung đột; trống = dòng không lập qua yêu cầu';

CREATE TABLE acct.payable_lines (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL DEFAULT core.tenant(),
 payable_id UUID NOT NULL,
 seq SMALLINT NOT NULL CHECK (seq >= 1),
 account TEXT NOT NULL CHECK (account ~ '^[a-z_]+:[^[:space:]]+$'),
 amount_vnd BIGINT NOT NULL CHECK (amount_vnd <> 0),
 UNIQUE (tenant_id, payable_id, seq),
 FOREIGN KEY (tenant_id, payable_id) REFERENCES acct.payables (tenant_id, id)
);
COMMENT ON COLUMN acct.payable_lines.seq IS 'Thứ tự dòng chi phí nguồn nêu; dòng 1 mang tài khoản chi phí chính của nghĩa vụ (acct.payables.expense_account)';
CALL core.secure_child('acct.payable_lines', 'acct.payables', 'payable_id');
GRANT SELECT, INSERT ON acct.payable_lines TO barista_app;
CREATE TRIGGER payable_line_immutable BEFORE UPDATE OR DELETE ON acct.payable_lines FOR EACH ROW EXECUTE FUNCTION acct.immutable_settlement_fact();

-- nghĩa vụ chỉ thêm (trigger): chép dữ kiện sang cột là việc của migration, không phải sửa nghĩa vụ
ALTER TABLE acct.payables DISABLE TRIGGER payable_immutable;
UPDATE acct.payables SET
 liability_account = coalesce(payload ->> 'liability_account', ''),
 allow_offset = coalesce(payload -> 'allow_offset' = 'true'::jsonb, false),
 basis = coalesce(payload ->> 'basis', ''),
 request_hash = acct.request_hash(payload),
 -- số dư đầu kỳ: hạn chi của dòng nhập nằm trong payload, cột due_on (0211) bỏ trống ⇒ nay ở đúng cột
 due_on = coalesce(due_on, CASE WHEN payload ? 'opening_batch' AND payload ->> 'due_on' ~ '^\d{4}-\d{2}-\d{2}$' THEN (payload ->> 'due_on')::date END);
ALTER TABLE acct.payables ENABLE TRIGGER payable_immutable;
INSERT INTO acct.payable_lines (tenant_id, payable_id, seq, account, amount_vnd)
SELECT p.tenant_id, p.id, e.n, e.line ->> 'account', (e.line ->> 'amount_vnd')::bigint
FROM acct.payables p, jsonb_array_elements(p.payload -> 'expenses') WITH ORDINALITY AS e(line, n)
WHERE jsonb_typeof(p.payload -> 'expenses') = 'array' AND jsonb_array_length(p.payload -> 'expenses') > 1;
ALTER TABLE acct.payables DROP COLUMN payload;

-- ── Lệnh chi ──
ALTER TABLE acct.payouts
 ADD COLUMN liability_account TEXT NOT NULL DEFAULT '' CHECK (liability_account = '' OR liability_account ~ '^[a-z_]+:[^[:space:]]+$'),
 ADD COLUMN request_hash TEXT NOT NULL DEFAULT '' CHECK (request_hash ~ '^([0-9a-f]{64})?$'),
 ADD COLUMN legacy_kind TEXT NOT NULL DEFAULT '' CHECK (legacy_kind IN ('', 'payout', 'advance'));
COMMENT ON COLUMN acct.payouts.liability_account IS 'Tài khoản nợ gộp của các nghĩa vụ lệnh này chi (huỷ lệnh trả về đúng tài khoản đó); trống = payable:<bên nhận>';
COMMENT ON COLUMN acct.payouts.request_hash IS 'acct.request_hash của yêu cầu lập chi — gọi lại cùng (nguồn, tham chiếu) khác dấu ⇒ xung đột';
COMMENT ON COLUMN acct.payouts.legacy_kind IS 'Lệnh chi lập trước khi có phân bổ nghĩa vụ (không có dòng acct.payout_allocations): loại phiếu gốc; lệnh thường để trống';
ALTER TABLE acct.payouts DISABLE TRIGGER payout_protected;
UPDATE acct.payouts SET
 liability_account = coalesce(payload ->> 'liability_account', ''),
 legacy_kind = CASE WHEN payload ->> 'legacy_request_kind' IN ('payout', 'advance') THEN payload ->> 'legacy_request_kind' ELSE '' END,
 request_hash = CASE WHEN payload IS NULL THEN '' ELSE acct.request_hash(payload - 'liability_account') END;
ALTER TABLE acct.payouts ENABLE TRIGGER payout_protected;
ALTER TABLE acct.payouts DROP COLUMN payload;
