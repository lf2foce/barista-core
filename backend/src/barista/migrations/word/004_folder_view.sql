-- module: word
-- Chỉ bật trong bản xem nội bộ do lõi dựng cho đúng tài liệu. Không mở trình soạn.
CREATE POLICY p_folder_preview ON word.documents FOR SELECT USING
    (tenant_id=(SELECT core.tenant()) AND (id,owner_id) IN (SELECT * FROM core.folder_preview('word.document')) AND trashed_at IS NULL);
CREATE TRIGGER sync_folder_item AFTER UPDATE OR DELETE ON word.documents
    FOR EACH ROW EXECUTE FUNCTION core.sync_folder_item('word.document','title');
