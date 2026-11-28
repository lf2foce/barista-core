-- module: kb, core — lý do: ADR 0269 (P2), chỉ mục dấu tệp chuyển từ bảng của kb sang sổ tệp của lõi — file gốc của tài liệu là MỘT cột kb.documents.file_id trỏ sổ tệp (core.files — ADR 0122). Bảng kb.files (1–1 với
-- tài liệu) chỉ chép lại tên / loại / cỡ / dấu SHA-256 đã có ở sổ tệp ⇒ bỏ. Quyền đọc file gốc vẫn theo kệ: chính sách của kb.documents (trước là
-- chính sách bảng con kb.files soi lại kb.documents). Kiểm "file này đã có trong kho chưa" (0225) tra dấu ở sổ tệp ⇒ thêm chỉ mục (công ty, dấu) ở
-- core.files thay cho chỉ mục của bảng bị bỏ. Bản cũ chạy song song đọc / ghi kb.files ⇒ DỪNG dịch vụ (deployment.json).
SET LOCAL lock_timeout = '10s';

ALTER TABLE kb.documents ADD COLUMN file_id uuid REFERENCES core.files(id);
UPDATE kb.documents d SET file_id = f.file_id FROM kb.files f WHERE f.document_id = d.id;
CREATE UNIQUE INDEX uq_kb_documents_file ON kb.documents (file_id) WHERE file_id IS NOT NULL;
DROP TABLE kb.files;
CALL core.tenant_fks(ARRAY['kb']);   -- khoá ngoại mới mang cả tenant_id (0258)

CREATE INDEX idx_files_sha256 ON core.files (tenant_id, sha256);
