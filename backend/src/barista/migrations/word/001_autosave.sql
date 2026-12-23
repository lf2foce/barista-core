-- module: word
-- TỰ LƯU khi đang sửa văn bản Word (23/12/2026). ``draft`` = bản sửa dở của MỘT phiên sửa: {"id": mã phiên, "base": phiên bản gốc,
-- "ops": [thay đổi so với gốc], "track": sửa có theo dõi}; NULL = không có gì dở. Cất thay đổi chứ không cất file ⇒ gõ một giờ
-- không sinh hàng trăm tệp trong kho, và ``word.versions`` vẫn chỉ thêm (mỗi phiên sửa thành một phiên bản khi rời văn bản / gửi /
-- sau khi trợ lý viết). Quyền đọc theo dòng văn bản: chỉ chủ văn bản (``p_own``).
-- Chỉ thêm cột trống ⇒ bản cũ và bản mới chạy cùng lúc được.

ALTER TABLE word.documents ADD COLUMN draft jsonb;
ALTER TABLE word.documents ADD CONSTRAINT documents_draft_check CHECK (
    draft IS NULL OR (jsonb_typeof(draft) = 'object' AND draft ? 'id' AND draft ? 'base' AND draft ? 'ops'));
