-- module: acct, papers — lý do: ADR 0269 (P14), chép số tài khoản in giấy từ bảng của papers sang acct rồi bỏ bảng đó — tài khoản nhận tiền in trên giấy tờ là MỘT tài khoản ngân hàng của pháp nhân (acct.bank_accounts), không còn là hai
-- ô chữ riêng ở papers.settings. Cột on_papers: tài khoản in giấy của pháp nhân (mỗi pháp nhân nhiều nhất một — chỉ mục duy nhất). Chép số tài khoản
-- đang in trên giấy: đã có tài khoản cùng số ⇒ đánh dấu; chưa có ⇒ thêm tài khoản (mã GIAY-TO) của pháp nhân mặc định. Sau đó BỎ papers.settings —
-- bỏ ở đây (không ở gói nền) vì gói nền chạy trước: phần pháp nhân đã chép ở base/121, phần tài khoản phải đọc trước khi bỏ. Bản cũ chạy song song còn
-- đọc papers.settings ⇒ DỪNG dịch vụ (deployment.json).
SET LOCAL lock_timeout = '10s';

ALTER TABLE acct.bank_accounts ADD COLUMN on_papers BOOLEAN NOT NULL DEFAULT false;
CREATE UNIQUE INDEX uq_bank_accounts_on_papers ON acct.bank_accounts (tenant_id, entity_id) WHERE on_papers;

INSERT INTO acct.bank_accounts (tenant_id, code, label, bank, account_no, entity_id)
SELECT s.tenant_id, 'GIAY-TO', 'Tài khoản in trên giấy tờ', btrim(s.bank_name), regexp_replace(s.bank_account, '[^0-9]', '', 'g'), e.id
  FROM papers.settings s JOIN core.legal_entities e ON e.tenant_id = s.tenant_id AND e.is_default
 WHERE regexp_replace(s.bank_account, '[^0-9]', '', 'g') ~ '^[0-9]{1,30}$'
   AND NOT EXISTS (SELECT 1 FROM acct.bank_accounts b WHERE b.tenant_id = s.tenant_id
                      AND (b.account_no = regexp_replace(s.bank_account, '[^0-9]', '', 'g') OR b.code = 'GIAY-TO'));

UPDATE acct.bank_accounts b SET on_papers = true
  FROM papers.settings s JOIN core.legal_entities e ON e.tenant_id = s.tenant_id AND e.is_default
 WHERE b.tenant_id = s.tenant_id AND b.active AND b.entity_id = e.id AND b.account_no <> ''
   AND b.account_no = regexp_replace(s.bank_account, '[^0-9]', '', 'g');

DROP TABLE papers.settings;
