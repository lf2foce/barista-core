-- module: acct
-- ADR 0269 (đợt 2, P9) — MỘT bảng lệnh tiền ra chờ chuyển khoản: ``acct.payouts(kind)`` nhận ``acct.remittances`` (chi trả tiền thu hộ / hoàn cọc).
-- Hai bảng cùng là "số tiền đã ghi vào chờ chuyển khoản, kế toán chuyển rồi xác nhận mã giao dịch + ngày" — màn đối chiếu tiền ra đã phải nối hai bảng.
-- Khác nhau thật được giữ bằng CỘT + CHECK theo ``kind``:
--   * ``payout``     — chi nghĩa vụ / ứng cho một bên (party_id), lập SAU duyệt, có phân bổ nghĩa vụ; trạng thái chờ chuyển → đã chuyển / tra soát / huỷ;
--   * ``remittance`` — chi từ tài khoản giữ hộ / cọc (account), lập LÚC XIN (requested) → duyệt (pending_transfer) → đã chuyển, hoặc từ chối.
-- Quyền xem không đổi: lệnh chi thấy theo người nhận có đăng nhập (user_id) + dấu mật; chi trả thu hộ không có user_id ⇒ chỉ phạm vi cả công ty (như bảng cũ).
-- CHẶT HƠN bảng cũ: dữ kiện của lệnh chi trả (số tiền, người nhận, tài khoản giữ hộ, nguồn) nay cũng không sửa được sau khi lập (trigger protect_payout —
-- bảng cũ không có trigger), và phân bổ nghĩa vụ chỉ trỏ vào lệnh ``payout``.
-- Bỏ bảng bản cũ còn đọc / ghi ⇒ BẢO TRÌ.
SET LOCAL lock_timeout = '10s';

ALTER TABLE acct.payouts
 ADD COLUMN kind TEXT NOT NULL DEFAULT 'payout' CHECK (kind IN ('payout', 'remittance')),
 ADD COLUMN account TEXT,
 ADD COLUMN approval_id UUID,
 ADD COLUMN requested_by UUID REFERENCES core.users (id),
 ADD COLUMN decided_at TIMESTAMPTZ,
 ALTER COLUMN party_id DROP NOT NULL,
 DROP CONSTRAINT payouts_source_check,
 DROP CONSTRAINT payouts_status_check;
COMMENT ON COLUMN acct.payouts.kind IS 'payout = chi nghĩa vụ / ứng cho một bên; remittance = chi trả tiền thu hộ / hoàn cọc từ tài khoản giữ hộ (có chuỗi duyệt riêng)';
COMMENT ON COLUMN acct.payouts.account IS 'Chỉ remittance: tài khoản giữ hộ / cọc bị rút (held:<khoá> / deposit:<khoá>)';
COMMENT ON COLUMN acct.payouts.approval_id IS 'Chỉ remittance: phiếu duyệt của lệnh chi trả';
COMMENT ON COLUMN acct.payouts.label IS 'payout: chi cho việc gì (bắt buộc); remittance: lý do người xin nêu (trống được)';
COMMENT ON COLUMN acct.payouts.recipient_instruction IS 'Tài khoản nhận chụp lại lúc lập (remittance: tài khoản người nhận do người xin nêu)';

-- chống lặp theo (nguồn, tham chiếu) là của lệnh chi nghĩa vụ; một nguồn xin chi trả nhiều lần cho cùng tham chiếu là bình thường (như bảng cũ)
DROP INDEX acct.uq_payouts_source;
CREATE UNIQUE INDEX uq_payouts_source ON acct.payouts (tenant_id, source, source_ref) WHERE source <> '' AND kind = 'payout';

INSERT INTO acct.payouts (id, tenant_id, kind, account, recipient_name, recipient_instruction, amount_vnd, label, source, source_ref, status, approval_id,
                          bank_ref, transferred_on, requested_by, created_at, decided_at, entity_id)
SELECT id, tenant_id, 'remittance', account, payee_name, payee_bank, amount_vnd, reason, source, source_ref, status, approval_id,
       bank_ref, transferred_on, requested_by, created_at, decided_at, entity_id
FROM acct.remittances;
DROP TABLE acct.remittances;

ALTER TABLE acct.payouts
 ADD CONSTRAINT payouts_status_check CHECK (CASE kind WHEN 'payout' THEN status IN ('pending_transfer', 'transferred', 'cancelled', 'unknown')
                                                      ELSE status IN ('requested', 'pending_transfer', 'transferred', 'rejected') END),
 ADD CONSTRAINT payouts_payout_check CHECK (kind <> 'payout' OR (
     party_id IS NOT NULL AND source ~ '^[a-z_]+\.[a-z_]+$' AND btrim(source_ref) <> '' AND btrim(label) <> ''
     AND account IS NULL AND approval_id IS NULL AND requested_by IS NULL AND decided_at IS NULL)),
 ADD CONSTRAINT payouts_remittance_check CHECK (kind <> 'remittance' OR (
     account ~ '^(held|deposit):[a-z0-9_-]+$' AND btrim(recipient_name) <> '' AND party_id IS NULL AND user_id IS NULL
     AND confidential = '' AND liability_account = '' AND legacy_kind = '' AND status_note = ''));
CREATE INDEX idx_payouts_remit_account ON acct.payouts (tenant_id, account, status) WHERE kind = 'remittance';

-- Dữ kiện của lệnh không sửa; chỉ trạng thái + bằng chứng chuyển khoản (+ phiếu duyệt / lúc quyết của lệnh chi trả) đổi theo đúng vòng đời của loại
CREATE OR REPLACE FUNCTION acct.protect_payout() RETURNS trigger LANGUAGE plpgsql AS $$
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

-- Phân bổ nghĩa vụ chỉ trỏ vào lệnh chi nghĩa vụ, cùng bên nhận + pháp nhân (lệnh chi trả không có bên nhận ⇒ phép so cũ bằng <> sẽ ra NULL và lọt)
CREATE OR REPLACE FUNCTION acct.check_allocation_party() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE p acct.payables; x acct.payouts; BEGIN
 SELECT * INTO p FROM acct.payables WHERE tenant_id=NEW.tenant_id AND id=NEW.payable_id;
 SELECT * INTO x FROM acct.payouts WHERE tenant_id=NEW.tenant_id AND id=NEW.payout_id;
 IF p.id IS NULL OR x.id IS NULL OR x.kind <> 'payout' OR p.party_id IS DISTINCT FROM x.party_id OR p.entity_id IS DISTINCT FROM x.entity_id THEN
   RAISE EXCEPTION 'Phân bổ khác người nhận hoặc pháp nhân'; END IF;
 RETURN NEW;
END $$;
