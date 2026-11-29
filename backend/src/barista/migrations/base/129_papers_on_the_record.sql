-- module: papers, core — lý do: ADR 0270 mục E — giấy tờ đi hai chiều với hồ sơ, dữ kiện người nhập thuộc HỒ SƠ chứ không thuộc tờ giấy; loại hồ sơ của giấy tờ là loại hồ sơ của lõi (core.subject_kinds) nên quyền xem dùng core.subject_visible, và chính tờ giấy cũng là một loại hồ sơ (papers.document) để lệnh / phiếu duyệt / tệp bám vào.
-- Chỉ THÊM cột / chỉ mục / hàm / loại hồ sơ; dòng cũ giữ nguyên document_id (bản cũ chạy song song vẫn đọc được dữ kiện theo tờ) ⇒ không bảo trì.
--  * papers.entries: dữ kiện NGƯỜI NHẬP khoá theo (subject_kind, subject_id, key) — tờ sau của cùng hồ sơ hiện sẵn giá trị đã nhập (ADR 0225), không gõ lại.
--    ``document_id`` ở dòng dữ kiện chỉ còn là "nhập trên tờ nào"; ĐOẠN TỰ DO (value = {text, by}) vẫn thuộc tờ giấy (subject trống).
--  * Ai đọc dòng: đoạn tự do ⇒ ai đọc được tờ giấy (như trước); dữ kiện của hồ sơ ⇒ ai THẤY HỒ SƠ (core.subject_visible — hàm của module sở hữu hồ sơ).
SET LOCAL lock_timeout = '10s';

ALTER TABLE papers.entries ADD COLUMN subject_kind text NOT NULL DEFAULT '', ADD COLUMN subject_id uuid;
UPDATE papers.entries e SET subject_kind = d.subject_kind, subject_id = d.subject_id
FROM papers.documents d
WHERE d.id = e.document_id AND d.tenant_id = e.tenant_id AND d.subject_id IS NOT NULL AND coalesce(d.subject_kind, '') <> ''
  AND NOT (jsonb_typeof(e.value) = 'object' AND e.value ? 'text');
ALTER TABLE papers.entries ALTER COLUMN document_id DROP NOT NULL;
ALTER TABLE papers.entries ADD CONSTRAINT entries_home_check
    CHECK ((subject_id IS NULL) = (subject_kind = '') AND (subject_id IS NOT NULL OR document_id IS NOT NULL));
CREATE INDEX idx_entries_subject ON papers.entries (tenant_id, subject_kind, subject_id, key, entered_at DESC) WHERE subject_id IS NOT NULL;

DROP POLICY p_scope ON papers.entries;
CREATE POLICY p_scope ON papers.entries
    USING (tenant_id = core.tenant() AND ((subject_id IS NULL AND EXISTS (SELECT 1 FROM papers.documents p WHERE p.id = document_id))
                                         OR (subject_id IS NOT NULL AND core.subject_visible(subject_kind, subject_id))))
    WITH CHECK (tenant_id = core.tenant() AND ((subject_id IS NULL AND EXISTS (SELECT 1 FROM papers.documents p WHERE p.id = document_id))
                                              OR (subject_id IS NOT NULL AND core.subject_visible(subject_kind, subject_id))));
CALL core.initplan_policies(ARRAY['papers']);

-- "Giấy tờ của hồ sơ" đọc theo cặp khoá hồ sơ
CREATE INDEX idx_documents_subject ON papers.documents (tenant_id, subject_kind, subject_id, created_at DESC) WHERE subject_id IS NOT NULL;

-- Tờ giấy là một LOẠI HỒ SƠ: thấy tờ giấy = đọc được dòng giấy (RLS của papers.documents) VÀ, nếu giấy lập cho một hồ sơ, thấy hồ sơ đó.
CREATE FUNCTION papers.subject_visible_document(id uuid) RETURNS boolean LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM papers.documents d WHERE d.id = $1 AND (d.subject_id IS NULL OR core.subject_visible(d.subject_kind, d.subject_id))) $_$;
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('papers.document', 'papers.subject_visible_document', 'base');
