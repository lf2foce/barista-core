-- module: core
-- ADR 0303. Chủ giữ quyền rút tài liệu. Không mở rộng p_read (còn dùng để kiểm quyền đọc nhận xét).
CREATE FUNCTION core.my_placements(docs uuid[])
RETURNS TABLE(doc_kind text, doc_id uuid, folder_id uuid, item_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path TO 'pg_catalog' AS $$
    SELECT i.doc_kind, i.doc_id, i.folder_id, i.id
    FROM core.folder_items i JOIN core.memberships m ON m.tenant_id=i.tenant_id AND m.user_id=i.added_by
    WHERE i.tenant_id=core.tenant() AND i.added_by=core.me() AND m.active AND core.link_ref() IS NULL
      AND i.doc_id=ANY(docs)
$$;

CREATE FUNCTION core.withdraw_own_item(folder uuid, kind text, doc uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog' AS $$
BEGIN
    DELETE FROM core.folder_items i WHERE i.tenant_id=core.tenant() AND i.folder_id=folder
        AND i.doc_kind=kind AND i.doc_id=doc AND i.added_by=core.me() AND core.link_ref() IS NULL
        AND EXISTS (SELECT 1 FROM core.memberships m WHERE m.tenant_id=i.tenant_id AND m.user_id=i.added_by AND m.active);
    RETURN FOUND;
END;
$$;

-- Chỉ nhánh đã cấp thêm cho người khác / đội và không có quản lý đang hoạt động, kể cả kế thừa.
-- Không cho xem tên cha, quyền hoặc nội dung. Nhánh con chia riêng của gốc riêng tư vẫn khôi phục được.
CREATE FUNCTION core.unmanaged_folders() RETURNS TABLE(id uuid, name text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path TO 'pg_catalog' AS $$
    WITH RECURSIVE managed AS (
        SELECT g.folder_id FROM core.folder_grants g JOIN core.memberships m
          ON m.tenant_id=g.tenant_id AND m.user_id=g.user_id
        WHERE g.tenant_id=core.tenant() AND g.access_level=3 AND m.active
        UNION
        SELECT c.id FROM core.folders c JOIN managed a ON c.parent_id=a.folder_id WHERE c.tenant_id=core.tenant()
    )
    SELECT f.id,f.name FROM core.folders f
    WHERE core.scope('core.admin')='all' AND core.link_ref() IS NULL AND core.claims()->>'system'='off'
      AND EXISTS (SELECT 1 FROM core.memberships m JOIN core.grants g ON g.tenant_id=m.tenant_id AND g.role=m.role
                  WHERE m.tenant_id=core.tenant() AND m.user_id=core.me() AND m.active
                    AND g.resource='core.admin' AND g.scope='all' AND 'manage'=ANY(g.actions))
      AND f.tenant_id=core.tenant() AND NOT EXISTS (SELECT 1 FROM managed a WHERE a.folder_id=f.id)
      AND EXISTS (SELECT 1 FROM core.folder_grants g WHERE g.tenant_id=f.tenant_id AND g.folder_id=f.id
                  AND (g.team_id IS NOT NULL OR g.user_id<>f.created_by))
$$;

CREATE FUNCTION core.assign_folder_manager(folder uuid, recipient uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog' AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('folders:' || core.tenant()::text, 0));
    IF NOT EXISTS (SELECT 1 FROM core.unmanaged_folders() f WHERE f.id=folder) THEN RETURN false; END IF;
    PERFORM 1 FROM core.memberships m WHERE m.tenant_id=core.tenant() AND m.user_id=recipient AND m.active FOR SHARE;
    IF NOT FOUND THEN RETURN false; END IF;
    INSERT INTO core.folder_grants(tenant_id,folder_id,user_id,access_level) VALUES(core.tenant(),folder,recipient,3)
    ON CONFLICT (tenant_id,folder_id,user_id,team_id) DO UPDATE SET access_level=3;
    RETURN true;
END;
$$;

REVOKE ALL ON FUNCTION core.my_placements(uuid[]), core.withdraw_own_item(uuid,text,uuid),
    core.unmanaged_folders(), core.assign_folder_manager(uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core.my_placements(uuid[]), core.withdraw_own_item(uuid,text,uuid),
    core.unmanaged_folders(), core.assign_folder_manager(uuid,uuid) TO barista_app;

-- Bàn giao đổi người giữ vị trí chung, không đổi id luồng trao đổi hoặc quyền của thư mục.
CREATE OR REPLACE FUNCTION core.sync_folder_item() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog' AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM core.folder_items WHERE tenant_id=OLD.tenant_id AND doc_kind=TG_ARGV[0] AND doc_id=OLD.id) THEN
        RETURN NULL;
    END IF;
    IF TG_OP='DELETE' OR NEW.trashed_at IS NOT NULL
       OR to_jsonb(NEW)->>'subject_id' IS NOT NULL OR to_jsonb(NEW)->>'customer_id' IS NOT NULL THEN
        DELETE FROM core.folder_items WHERE tenant_id=OLD.tenant_id AND doc_kind=TG_ARGV[0] AND doc_id=OLD.id;
    ELSE
        UPDATE core.folder_items SET added_by=NEW.owner_id, title=to_jsonb(NEW)->>TG_ARGV[1], updated_at=NEW.updated_at, revision=(to_jsonb(NEW)->>'version')::integer
        WHERE tenant_id=OLD.tenant_id AND doc_kind=TG_ARGV[0] AND doc_id=OLD.id;
    END IF;
    RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION core.sync_folder_item() FROM PUBLIC;
