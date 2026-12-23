-- module: connectors
-- KẾT NỐI CÁ NHÂN (ADR 0293): kết nối của CHÍNH MỘT NGƯỜI (lịch riêng, về sau hộp thư, ổ tệp riêng), khác kết nối của công ty.
-- * ``person_id`` NULL = của công ty, như trước. Có người ⇒ chỉ người đó và quyền hệ thống thấy: quản trị KHÔNG thấy, kể cả có quyền ``connectors`` cả công ty.
-- * Bảng con (khoá, lượt chạy, hàng chờ) theo kết nối cha nên theo luôn luật này.
-- Chỉ thêm cột cho phép NULL + viết lại chính sách (kết nối công ty giữ đúng luật cũ) ⇒ rolling.
ALTER TABLE connectors.connections ADD COLUMN person_id uuid REFERENCES core.users(id);
CREATE INDEX idx_connections_person ON connectors.connections (tenant_id, person_id) WHERE person_id IS NOT NULL;
COMMENT ON COLUMN connectors.connections.person_id IS 'Chủ của kết nối cá nhân; NULL = kết nối của công ty';

DROP POLICY p_scope ON connectors.connections;
CREATE POLICY p_scope ON connectors.connections
    USING (tenant_id = (SELECT core.tenant()) AND CASE WHEN person_id IS NULL THEN (SELECT core.scope('connectors')) = 'all'
                                                       ELSE (SELECT core.is_system()) OR person_id = (SELECT core.me()) END)
    WITH CHECK (tenant_id = (SELECT core.tenant()) AND CASE WHEN person_id IS NULL THEN (SELECT core.scope('connectors')) = 'all'
                                                            ELSE (SELECT core.is_system()) OR person_id = (SELECT core.me()) END);
