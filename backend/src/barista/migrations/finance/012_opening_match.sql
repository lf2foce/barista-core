-- module: acct
-- ADR 0119 bổ sung 29/12/2026 — CHỐT SỐ DƯ tài khoản đã có số trên sổ (vd lịch sử nạp chỉ có tiền vào): dòng đầu kỳ vẫn là số dư ĐÚNG tại ngày cắt, sổ cái chỉ
-- ghi phần chênh so với ``before_vnd``. Số dư đúng có thể bằng 0 (tài khoản cơ chế phải tất toán) ⇒ dòng số dư tài khoản nhận số 0.
-- Chỉ thêm / nới (rolling): bản cũ ghi dòng như trước.
ALTER TABLE acct.opening_lines ADD COLUMN before_vnd bigint DEFAULT 0 NOT NULL;
COMMENT ON COLUMN acct.opening_lines.before_vnd IS 'Số dư đã có trên sổ tại ngày cắt lúc ghi lô (dương = dư Nợ); bút toán của dòng = số dư nhập − số này. 0 = tài khoản chưa có số';
ALTER TABLE acct.opening_lines DROP CONSTRAINT opening_lines_check;
ALTER TABLE acct.opening_lines ADD CONSTRAINT opening_lines_one_side CHECK (NOT (debit_vnd > 0 AND credit_vnd > 0) AND (debit_vnd > 0 OR credit_vnd > 0 OR kind = 'account'));
ALTER TABLE acct.opening_lines ADD CONSTRAINT opening_lines_before_check CHECK (before_vnd = 0 OR kind = 'account');
GRANT UPDATE (before_vnd) ON TABLE acct.opening_lines TO barista_app;
