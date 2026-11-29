-- module: core — ADR 0270 (mục A): KHOÁ HỒ SƠ trên mọi dấu vết. Nhật ký lệnh, phiếu duyệt, thẻ đề xuất và sự kiện outbox mang (subject_kind, subject_id) =
-- hồ sơ mà lệnh tác động, do EXECUTOR điền từ khai ``subject=`` / ``shows=`` của lệnh (module không tự ghi). Trước: muốn biết lệnh / phiếu nào đụng một hồ sơ
-- phải đào jsonb ``input`` theo tên ô riêng từng lệnh. Lệnh chưa khai ⇒ hai cột trống (không đoán). Không khoá ngoại: hồ sơ thuộc module khác (bất biến 3);
-- loại là khoá ``core.subject_kinds`` nhưng không ràng buộc ở đây để gói tắt / gỡ không chặn dấu vết cũ. Quyền đọc từng bảng GIỮ NGUYÊN (chính sách RLS sẵn có
-- không đổi) — cột mới chỉ để lọc. Chỉ THÊM cột trống được + chỉ mục riêng phần ⇒ bản cũ chạy song song không đọc / ghi ⇒ không bảo trì.
SET LOCAL lock_timeout = '10s';

ALTER TABLE core.audit_log ADD COLUMN subject_kind text, ADD COLUMN subject_id uuid,
    ADD CONSTRAINT audit_log_subject_pair CHECK ((subject_kind IS NULL) = (subject_id IS NULL));
ALTER TABLE core.approvals ADD COLUMN subject_kind text, ADD COLUMN subject_id uuid,
    ADD CONSTRAINT approvals_subject_pair CHECK ((subject_kind IS NULL) = (subject_id IS NULL));
ALTER TABLE core.proposals ADD COLUMN subject_kind text, ADD COLUMN subject_id uuid,
    ADD CONSTRAINT proposals_subject_pair CHECK ((subject_kind IS NULL) = (subject_id IS NULL));
ALTER TABLE core.events ADD COLUMN subject_kind text, ADD COLUMN subject_id uuid,
    ADD CONSTRAINT events_subject_pair CHECK ((subject_kind IS NULL) = (subject_id IS NULL));

CREATE INDEX idx_audit_subject ON core.audit_log (tenant_id, subject_kind, subject_id, at DESC) WHERE subject_id IS NOT NULL;
CREATE INDEX idx_approvals_subject ON core.approvals (tenant_id, subject_kind, subject_id, created_at DESC) WHERE subject_id IS NOT NULL;
CREATE INDEX idx_proposals_subject ON core.proposals (tenant_id, subject_kind, subject_id, created_at DESC) WHERE subject_id IS NOT NULL;
CREATE INDEX idx_events_subject ON core.events (tenant_id, subject_kind, subject_id, created_at DESC) WHERE subject_id IS NOT NULL;
