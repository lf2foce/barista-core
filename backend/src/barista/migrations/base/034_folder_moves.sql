-- module: core
-- ADR 0303. Đổi tên, xoá và chuyển thư mục. Chỉ thêm quyền và hàm, không đổi dữ liệu đang có.
CREATE POLICY p_rename ON core.folders FOR UPDATE USING
    (tenant_id=(SELECT core.tenant()) AND id IN (SELECT folder_id FROM core.my_folder_roles() WHERE access_level>=2));
GRANT UPDATE (name) ON core.folders TO barista_app;

-- Nhánh được chia riêng: người quản lý nhánh chưa vào được thư mục mẹ thì không lấy nhánh ra khỏi chỗ của người khác.
CREATE POLICY p_drop ON core.folders FOR DELETE USING
    (tenant_id=(SELECT core.tenant()) AND id IN (SELECT folder_id FROM core.my_folder_roles() WHERE access_level=3)
     AND (parent_id IS NULL OR parent_id IN (SELECT folder_id FROM core.my_folder_roles() WHERE access_level>=2)));
GRANT DELETE ON core.folders TO barista_app;

-- Trả về lý do không chuyển được, NULL là đã chuyển. Quyền thừa hưởng đổi theo thư mục mẹ mới, quyền cấp thẳng tại nhánh giữ nguyên.
CREATE FUNCTION core.move_folder(folder uuid, parent uuid) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog' AS $$
DECLARE old_parent uuid;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('folders:' || core.tenant()::text, 0));
    SELECT f.parent_id INTO old_parent FROM core.folders f JOIN core.my_folder_roles() r ON r.folder_id=f.id
        WHERE f.id=folder AND f.tenant_id=core.tenant() AND r.access_level=3;
    IF NOT FOUND THEN RETURN 'folder'; END IF;
    IF old_parent IS NOT NULL AND NOT EXISTS (SELECT 1 FROM core.my_folder_roles() r WHERE r.folder_id=old_parent AND r.access_level>=2) THEN
        RETURN 'source';
    END IF;
    IF parent IS NOT NULL THEN
        IF NOT EXISTS (SELECT 1 FROM core.my_folder_roles() r WHERE r.folder_id=parent AND r.access_level>=2) THEN RETURN 'target'; END IF;
        IF EXISTS (WITH RECURSIVE above AS (
                SELECT f.id, f.parent_id FROM core.folders f WHERE f.id=parent AND f.tenant_id=core.tenant()
                UNION SELECT f.id, f.parent_id FROM core.folders f JOIN above a ON a.parent_id=f.id WHERE f.tenant_id=core.tenant())
            SELECT 1 FROM above a WHERE a.id=folder) THEN RETURN 'cycle'; END IF;
    END IF;
    UPDATE core.folders f SET parent_id=parent WHERE f.id=folder AND f.tenant_id=core.tenant();
    -- Người chuyển vẫn quản lý nhánh của mình: không nhánh nào thành vô chủ, và lấy lại được nếu chuyển nhầm.
    IF NOT EXISTS (SELECT 1 FROM core.my_folder_roles() r WHERE r.folder_id=folder AND r.access_level=3) THEN
        INSERT INTO core.folder_grants(tenant_id,folder_id,user_id,access_level) VALUES (core.tenant(),folder,core.me(),3)
        ON CONFLICT (tenant_id,folder_id,user_id,team_id) DO UPDATE SET access_level=3;
    END IF;
    RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION core.move_folder(uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core.move_folder(uuid,uuid) TO barista_app;
