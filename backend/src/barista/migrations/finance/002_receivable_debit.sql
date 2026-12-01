-- module: acct
-- Tăng phải thu CÙNG khoản (điều chỉnh tăng — đối xứng giấy báo có, ADR 0263 bổ sung 01/12/2026): số phải thu thực tế cao hơn số đã lập (phụ lục tăng
-- phí, lập thiếu, hệ cũ sửa tăng đợt sau khi nạp). Một khoản giữ một mã ⇒ tiền về, đối soát, hoa hồng mở theo phí đã thu vẫn trên một khoản. Bất biến:
-- amount_vnd = issued_amount_vnd + debited_vnd − credited_vnd (khoản chưa huỷ); debited_vnd = tổng dòng ``receivable_debit``. Chỉ thêm, không bảo trì.
ALTER TABLE acct.receivables ADD COLUMN debited_vnd bigint DEFAULT 0 NOT NULL;
ALTER TABLE acct.receivables ADD CONSTRAINT receivables_debited_vnd_check CHECK (debited_vnd >= 0);
COMMENT ON COLUMN acct.receivables.debited_vnd IS 'Tổng điều chỉnh tăng (acct.corrections loại receivable_debit) — số phải thu = số lúc lập + tăng − giảm';
ALTER TABLE acct.corrections DROP CONSTRAINT corrections_kind_check;
ALTER TABLE acct.corrections ADD CONSTRAINT corrections_kind_check CHECK (kind = ANY (ARRAY['payment_reversal'::text, 'receivable_credit'::text, 'receivable_debit'::text]));
COMMENT ON COLUMN acct.corrections.kind IS 'payment_reversal = đảo (một phần) một phiếu thu: tiền về lại chưa phân bổ; receivable_credit = giấy báo có: giảm số phải thu; receivable_debit = điều chỉnh tăng số phải thu cùng khoản';
CREATE UNIQUE INDEX uq_corrections_debit_corrects ON acct.corrections USING btree (tenant_id, receivable_id, corrects) WHERE ((kind = 'receivable_debit'::text) AND (corrects <> ''::text));
