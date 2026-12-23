-- module: kb
-- TÀI LIỆU TỪ NGUỒN NGOÀI (ADR 0291): nhớ link mở tệp gốc ở nguồn (Google Drive…). Kho chỉ giữ chữ để tìm và trích; bản đúng là tệp ở nguồn.
-- Chỉ thêm cột có mặc định ⇒ rolling.
ALTER TABLE kb.documents ADD COLUMN external_url text NOT NULL DEFAULT '';
ALTER TABLE kb.documents ADD CONSTRAINT documents_external_url_check CHECK (external_url = '' OR external_url LIKE 'https://%');
COMMENT ON COLUMN kb.documents.external_url IS 'Link mở tệp gốc ở nguồn ngoài; trống = tài liệu của kho';
