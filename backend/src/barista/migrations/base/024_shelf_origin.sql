-- module: kb
-- ĐƯA VÀO KHO CÔNG TY (ADR 0299): tài liệu trong Kho làm ra từ tài liệu nào (loại + mã, như core.document_sends) và từ đúng bản nào của nó (dấu lúc chụp).
-- Bản nháp sửa tiếp thì Kho giữ nguyên; người giữ bản nháp bấm cập nhật mới có bản thay (kb.documents.supersedes_id).
-- Chỉ thêm cột ⇒ rolling.
ALTER TABLE kb.documents
    ADD COLUMN origin_kind  text NOT NULL DEFAULT '',
    ADD COLUMN origin_id    uuid,
    ADD COLUMN origin_stamp text NOT NULL DEFAULT '',
    ADD CONSTRAINT kb_documents_origin CHECK ((origin_kind = '') = (origin_id IS NULL) AND (origin_kind = '') = (origin_stamp = ''));
CREATE INDEX idx_kb_documents_origin ON kb.documents (tenant_id, origin_kind, origin_id) WHERE origin_id IS NOT NULL;
