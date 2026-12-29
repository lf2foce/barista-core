-- module: word
-- Bản cất cũ được hưởng trọn 30 ngày để lấy lại kể từ lần nâng cấp.
-- Giữ dấu Cất đến lúc khôi phục để máy còn chạy bản cũ không hiện lại tài liệu / link.
UPDATE word.documents SET trashed_at=now() WHERE archived_at IS NOT NULL AND trashed_at IS NULL;

-- Lúc cập nhật cuốn chiếu, cả hai phiên bản máy chủ có thể ghi.
CREATE FUNCTION word.sync_archive_bin() RETURNS trigger
    LANGUAGE plpgsql SET search_path TO 'pg_catalog' AS $$
BEGIN
    IF NEW.trashed_at IS NULL AND OLD.trashed_at IS NOT NULL THEN
        NEW.archived_at := NULL;
    ELSIF NEW.archived_at IS NOT NULL AND NEW.trashed_at IS NULL THEN
        NEW.trashed_at := now();
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER sync_archive_bin BEFORE UPDATE OF archived_at, trashed_at ON word.documents
    FOR EACH ROW EXECUTE FUNCTION word.sync_archive_bin();

GRANT DELETE ON word.documents TO barista_app;
CREATE POLICY p_only_bin ON word.documents AS RESTRICTIVE FOR DELETE USING (trashed_at IS NOT NULL);
