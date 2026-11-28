-- module: acct
-- ADR 0269 (đợt 2, P10) — MỘT bảng dòng sao kê ngân hàng hai chiều: ``acct.bank_lines(direction)`` = ``acct.statement_lines`` (tiền vào) đổi tên + nhận
-- ``acct.bank_out_lines`` (tiền ra). Bất biến ADR 0057 giữ nguyên và nay nói đủ hai chiều: một giao dịch ngân hàng = MỘT dòng; phiếu thu là phần phân bổ của
-- dòng chiều ``in``. Dòng chiều ``out`` chỉ để đối chiếu với lệnh chi đã ghi — KHÔNG phân bổ, không khấu trừ, không ghi sổ từ dòng: giữ bằng CHECK
-- ``bank_lines_out_check`` (mọi đường ghi phần phân bổ đều cập nhật tổng trên dòng trong cùng giao dịch ⇒ phân bổ vào dòng tiền ra bị DB từ chối).
-- Mã giao dịch ngân hàng duy nhất theo (công ty, CHIỀU, mã) như hai bảng cũ: chuyển khoản giữa hai tài khoản của chính công ty hiện ở sao kê bên ra lẫn
-- bên vào với cùng một mã — cả hai dòng đều phải nạp được.
-- Cột dùng chung giữ tên của bảng tiền vào: ``received_on`` = ngày giao dịch trên sao kê, ``payer`` = bên đối ứng (bên chuyển / bên nhận).
-- Quyền xem / ghi không đổi (cùng tài nguyên acct, chỉ phạm vi cả công ty; hai bảng cũ cùng SELECT, INSERT, UPDATE). Bỏ bảng bản cũ còn đọc / ghi ⇒ BẢO TRÌ.
SET LOCAL lock_timeout = '10s';

ALTER TABLE acct.statement_lines RENAME TO bank_lines;
DO $$ DECLARE r RECORD; BEGIN   -- tên ràng buộc / chỉ mục / trigger theo tên bảng mới
 FOR r IN SELECT conname FROM pg_constraint WHERE conrelid = 'acct.bank_lines'::regclass AND conname LIKE 'statement\_lines\_%'
          AND contype <> 'p' AND contype <> 'u' LOOP
  EXECUTE format('ALTER TABLE acct.bank_lines RENAME CONSTRAINT %I TO %I', r.conname, replace(r.conname, 'statement_lines_', 'bank_lines_'));
 END LOOP;
 FOR r IN SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid WHERE i.indrelid = 'acct.bank_lines'::regclass
          AND c.relname LIKE '%statement\_lines%' LOOP
  EXECUTE format('ALTER INDEX acct.%I RENAME TO %I', r.relname, replace(r.relname, 'statement_lines', 'bank_lines'));
 END LOOP;
END $$;
ALTER TRIGGER t_statement_lines_entity ON acct.bank_lines RENAME TO t_bank_lines_entity;

ALTER TABLE acct.bank_lines ADD COLUMN direction TEXT NOT NULL DEFAULT 'in' CHECK (direction IN ('in', 'out'));
COMMENT ON TABLE acct.bank_lines IS 'resource=acct';
COMMENT ON COLUMN acct.bank_lines.direction IS 'in = tiền vào (đối soát khoản phải thu, phân bổ, ghi sổ); out = tiền ra (chỉ đối chiếu với lệnh chi đã ghi)';
COMMENT ON COLUMN acct.bank_lines.received_on IS 'Ngày giao dịch trên sao kê (tiền về / tiền ra)';
COMMENT ON COLUMN acct.bank_lines.payer IS 'Bên đối ứng ghi trên sao kê: bên chuyển (in) / bên nhận (out)';

DROP INDEX acct.uq_bank_lines_bank_ref;
CREATE UNIQUE INDEX uq_bank_lines_ref ON acct.bank_lines (tenant_id, direction, bank_ref) WHERE bank_ref <> '';
DROP INDEX acct.idx_bank_lines_account, acct.idx_bank_lines_open, acct.idx_bank_lines_partial;
CREATE INDEX idx_bank_lines_account ON acct.bank_lines (tenant_id, direction, bank_account_id, received_on);
CREATE INDEX idx_bank_lines_open ON acct.bank_lines (tenant_id, received_on) WHERE status = 'open' AND direction = 'in';
CREATE INDEX idx_bank_lines_partial ON acct.bank_lines (tenant_id) WHERE status = 'open' AND allocated_vnd > 0 AND direction = 'in';
CREATE INDEX idx_bank_lines_out_day ON acct.bank_lines (tenant_id, received_on) WHERE direction = 'out';

INSERT INTO acct.bank_lines (id, tenant_id, direction, bank_account_id, entity_id, received_on, amount_vnd, memo, payer, bank_ref, status, note,
                             created_by, created_at, decided_by, decided_at, source)
SELECT id, tenant_id, 'out', bank_account_id, entity_id, paid_on, amount_vnd, memo, payee, bank_ref, status, note,
       created_by, created_at, decided_by, decided_at, source
FROM acct.bank_out_lines;
DROP TABLE acct.bank_out_lines;

-- cột chỉ có nghĩa với chiều vào: dòng tiền ra không mang phần phân bổ / khấu trừ / dấu đã vào sổ, chỉ "chờ" hoặc "bỏ qua có lý do"
ALTER TABLE acct.bank_lines ADD CONSTRAINT bank_lines_out_check CHECK (direction = 'in' OR (
    allocated_vnd = 0 AND deducted_vnd = 0 AND accepted_at IS NULL AND status IN ('open', 'ignored') AND (status <> 'ignored' OR btrim(note) <> '')));
