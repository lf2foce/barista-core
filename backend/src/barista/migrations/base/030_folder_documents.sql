-- module: core
-- 0303. Mỗi tài liệu có một vị trí chung, độc lập với lối tắt riêng.
CREATE TABLE core.folder_items (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL DEFAULT core.tenant() REFERENCES core.tenants(id) ON DELETE CASCADE,
    folder_id uuid NOT NULL,
    doc_kind text NOT NULL,
    doc_id uuid NOT NULL,
    added_by uuid NOT NULL DEFAULT core.me() REFERENCES core.users(id),
    title text NOT NULL,
    revision integer,
    updated_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id,doc_kind,doc_id),
    FOREIGN KEY (tenant_id,folder_id) REFERENCES core.folders(tenant_id,id) ON DELETE CASCADE
);
CREATE INDEX folder_items_list ON core.folder_items(tenant_id,folder_id,created_at DESC,id DESC);
ALTER TABLE core.folder_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.folder_items FORCE ROW LEVEL SECURITY;
CREATE POLICY p_read ON core.folder_items FOR SELECT USING (
    tenant_id=(SELECT core.tenant()) AND folder_id IN (SELECT folder_id FROM core.my_folder_roles()));
CREATE POLICY p_add ON core.folder_items FOR INSERT WITH CHECK (
    tenant_id=(SELECT core.tenant()) AND added_by=(SELECT core.me())
    AND folder_id IN (SELECT folder_id FROM core.my_folder_roles() WHERE access_level>=2));
CREATE POLICY p_remove ON core.folder_items FOR DELETE USING (
    tenant_id=(SELECT core.tenant()) AND folder_id IN (SELECT folder_id FROM core.my_folder_roles() WHERE access_level=3));
GRANT SELECT,INSERT,DELETE ON core.folder_items TO barista_app;

-- Chỉ lệnh dựng bản xem do lõi mở có dấu này. Mỗi truy vấn vẫn kiểm lại thành viên và đường cấp còn hiệu lực.
CREATE FUNCTION core.folder_preview(kind text) RETURNS TABLE (doc_id uuid, added_by uuid) LANGUAGE sql STABLE AS $$
    SELECT i.doc_id, i.added_by FROM core.folder_items i
    WHERE i.tenant_id=core.tenant() AND i.doc_kind=kind AND core.claims()->>'folder_kind'=kind
      AND i.doc_id=(core.claims()->>'folder_doc')::uuid
$$;

CREATE FUNCTION core.subject_visible_folder_item(item uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT EXISTS (SELECT 1 FROM core.folder_items WHERE id=item)
$$;
INSERT INTO core.subject_kinds(kind,visible_fn,pack) VALUES ('core.folder_item','core.subject_visible_folder_item','base');

-- Đồng bộ duy nhất tiêu đề và mốc thay đổi. Khi đưa vào thùng rác, bàn giao hoặc gắn hồ sơ thì ngắt luôn đường cấp qua thư mục.
CREATE FUNCTION core.sync_folder_item() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog' AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM core.folder_items WHERE tenant_id=OLD.tenant_id AND doc_kind=TG_ARGV[0] AND doc_id=OLD.id) THEN
        RETURN NULL;
    END IF;
    IF TG_OP='DELETE' OR NEW.trashed_at IS NOT NULL OR OLD.owner_id<>NEW.owner_id
       OR to_jsonb(NEW)->>'subject_id' IS NOT NULL OR to_jsonb(NEW)->>'customer_id' IS NOT NULL THEN
        DELETE FROM core.folder_items WHERE tenant_id=OLD.tenant_id AND doc_kind=TG_ARGV[0] AND doc_id=OLD.id;
    ELSE
        UPDATE core.folder_items SET title=to_jsonb(NEW)->>TG_ARGV[1], updated_at=NEW.updated_at, revision=(to_jsonb(NEW)->>'version')::integer
        WHERE tenant_id=OLD.tenant_id AND doc_kind=TG_ARGV[0] AND doc_id=OLD.id;
    END IF;
    RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION core.sync_folder_item() FROM PUBLIC;
