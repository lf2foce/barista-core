-- module: word, core — lý do: ADR 0270 mục E — văn bản Word gắn được vào một HỒ SƠ bằng cùng cặp khoá (subject_kind, subject_id) với giấy tờ và ấn phẩm, và chính văn bản là một loại hồ sơ (word.document) để lệnh trên văn bản mang khoá trên nhật ký.
-- Chỉ THÊM cột trống được + chỉ mục + hàm + loại hồ sơ ⇒ không bảo trì. Quyền đọc KHÔNG đổi: văn bản vẫn của riêng người tạo (RLS theo chủ) — "văn bản của
-- hồ sơ" là các văn bản CỦA NGƯỜI XEM đã gắn vào hồ sơ đó.
SET LOCAL lock_timeout = '10s';
ALTER TABLE word.documents ADD COLUMN subject_kind text NOT NULL DEFAULT '', ADD COLUMN subject_id uuid;
ALTER TABLE word.documents ADD CONSTRAINT documents_subject_check CHECK ((subject_id IS NULL) = (subject_kind = ''));
CREATE INDEX idx_word_documents_subject ON word.documents (tenant_id, subject_kind, subject_id) WHERE subject_id IS NOT NULL;

CREATE FUNCTION word.subject_visible_document(id uuid) RETURNS boolean LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM word.documents d WHERE d.id = $1) $_$;
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('word.document', 'word.subject_visible_document', 'word');
