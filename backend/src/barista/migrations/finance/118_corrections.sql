-- module: acct
-- ADR 0269 (đợt 2, P11) — MỘT sổ sửa tiền của khoản phải thu: ``acct.corrections(kind)`` = ``acct.payment_reversals`` (đảo phiếu thu) +
-- ``acct.receivable_credits`` (giấy báo có). Hai bảng cùng dạng (số dương + lý do + chứng từ được sửa + ngày + bút toán + người ghi), cùng chỉ-thêm, cùng
-- thấy theo khoản phải thu, cùng một nơi ghi (acct.corrections). Mỗi dòng trỏ khoản phải thu nó sửa; dòng đảo phiếu trỏ THÊM phiếu thu bị đảo — khoá
-- ngoại (công ty, phiếu thu, khoản phải thu) buộc phiếu đó đúng là của khoản đó; CHECK: có phiếu thu ⇔ là dòng đảo phiếu.
-- Giữ nguyên: trần "đảo không vượt số của phiếu thu" (trigger dưới khoá theo phiếu), chống lặp theo chứng từ, GRANT SELECT + INSERT, trigger chặn sửa / xoá.
-- ``acct.payable_adjustments`` KHÔNG gộp vào đây: thấy theo NGHĨA VỤ (người nhận + dấu mật của lương), khoá chống lặp bắt buộc theo hành động của nguồn —
-- quyền xem khác thật (luật A của ADR 0269).
-- Bỏ bảng bản cũ còn đọc / ghi ⇒ BẢO TRÌ.
SET LOCAL lock_timeout = '10s';

ALTER TABLE acct.payments ADD CONSTRAINT payments_tenant_id_id_receivable_id_key UNIQUE (tenant_id, id, receivable_id);

CREATE TABLE acct.corrections (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL DEFAULT core.tenant(),
 kind TEXT NOT NULL CHECK (kind IN ('payment_reversal', 'receivable_credit')),
 receivable_id UUID NOT NULL,
 payment_id UUID,
 amount_vnd BIGINT NOT NULL CHECK (amount_vnd > 0),
 reason TEXT NOT NULL CHECK (btrim(reason) <> ''),
 corrects TEXT NOT NULL DEFAULT '',
 corrected_on DATE NOT NULL,
 journal_id UUID NOT NULL,
 created_by UUID REFERENCES core.users (id),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CONSTRAINT corrections_parent_check CHECK ((kind = 'payment_reversal') = (payment_id IS NOT NULL)),
 FOREIGN KEY (tenant_id, receivable_id) REFERENCES acct.receivables (tenant_id, id),
 FOREIGN KEY (tenant_id, payment_id, receivable_id) REFERENCES acct.payments (tenant_id, id, receivable_id)
);
COMMENT ON COLUMN acct.corrections.kind IS 'payment_reversal = đảo (một phần) một phiếu thu: tiền về lại chưa phân bổ; receivable_credit = giấy báo có: giảm số phải thu';
COMMENT ON COLUMN acct.corrections.corrects IS 'Chứng từ / lần sửa mà dòng này thuộc về — chống lặp khi gọi lại (trống = không chống lặp)';
COMMENT ON COLUMN acct.corrections.corrected_on IS 'Ngày hạch toán của lần sửa (ngày đảo / ngày giấy báo có)';
CREATE INDEX idx_corrections_receivable ON acct.corrections (tenant_id, receivable_id, kind);
CREATE INDEX idx_corrections_payment ON acct.corrections (tenant_id, payment_id) WHERE payment_id IS NOT NULL;
CREATE UNIQUE INDEX uq_corrections_reversal_corrects ON acct.corrections (tenant_id, payment_id, corrects) WHERE kind = 'payment_reversal' AND corrects <> '';
CREATE UNIQUE INDEX uq_corrections_credit_corrects ON acct.corrections (tenant_id, receivable_id, corrects) WHERE kind = 'receivable_credit' AND corrects <> '';
CALL core.secure_child('acct.corrections', 'acct.receivables', 'receivable_id');
GRANT SELECT, INSERT ON acct.corrections TO barista_app;
CREATE TRIGGER correction_immutable BEFORE UPDATE OR DELETE ON acct.corrections FOR EACH ROW EXECUTE FUNCTION acct.immutable_settlement_fact();

INSERT INTO acct.corrections (id, tenant_id, kind, receivable_id, payment_id, amount_vnd, reason, corrects, corrected_on, journal_id, created_by, created_at)
SELECT x.id, x.tenant_id, 'payment_reversal', p.receivable_id, x.payment_id, x.amount_vnd, x.reason, x.corrects, x.reversed_on, x.journal_id, x.created_by, x.created_at
FROM acct.payment_reversals x JOIN acct.payments p ON p.tenant_id = x.tenant_id AND p.id = x.payment_id;
INSERT INTO acct.corrections (id, tenant_id, kind, receivable_id, amount_vnd, reason, corrects, corrected_on, journal_id, created_by, created_at)
SELECT id, tenant_id, 'receivable_credit', receivable_id, amount_vnd, reason, corrects, credited_on, journal_id, created_by, created_at
FROM acct.receivable_credits;
DROP TABLE acct.payment_reversals, acct.receivable_credits;

-- Trần đảo: tổng các lần đảo của MỘT phiếu thu không vượt số của phiếu — kiểm dưới khoá theo phiếu (hai lần đảo cùng lúc không cùng lọt)
CREATE OR REPLACE FUNCTION acct.payment_reversal_cap() RETURNS trigger LANGUAGE plpgsql AS $$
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
CREATE TRIGGER payment_reversal_cap BEFORE INSERT ON acct.corrections FOR EACH ROW WHEN (NEW.payment_id IS NOT NULL)
 EXECUTE FUNCTION acct.payment_reversal_cap();
