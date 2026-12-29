-- module: core
-- ADR 0303. Cây thư mục nội bộ. Chưa chuyển dữ liệu hoặc mở quyền đọc tài liệu của các gói.
CREATE TABLE core.folders (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL DEFAULT core.tenant() REFERENCES core.tenants(id) ON DELETE CASCADE,
    parent_id uuid,
    created_by uuid NOT NULL DEFAULT core.me() REFERENCES core.users(id),
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 100),
    UNIQUE (tenant_id, id),
    CHECK (parent_id IS DISTINCT FROM id),
    FOREIGN KEY (tenant_id, parent_id) REFERENCES core.folders(tenant_id, id)
);
CREATE INDEX folders_parent ON core.folders(tenant_id, parent_id);

CREATE TABLE core.folder_grants (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL DEFAULT core.tenant() REFERENCES core.tenants(id) ON DELETE CASCADE,
    folder_id uuid NOT NULL,
    user_id uuid,
    team_id uuid,
    access_level smallint NOT NULL CHECK (access_level BETWEEN 1 AND 3),
    CHECK (num_nonnulls(user_id, team_id) = 1 AND (team_id IS NULL OR access_level < 3)),
    UNIQUE NULLS NOT DISTINCT (tenant_id, folder_id, user_id, team_id),
    FOREIGN KEY (tenant_id, folder_id) REFERENCES core.folders(tenant_id, id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, user_id) REFERENCES core.memberships(tenant_id, user_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id) ON DELETE CASCADE
);
CREATE INDEX folder_grants_person ON core.folder_grants(tenant_id, user_id) WHERE user_id IS NOT NULL;
CREATE INDEX folder_grants_team ON core.folder_grants(tenant_id, team_id) WHERE team_id IS NOT NULL;

-- Không nhận user/tenant từ bên gọi. UNION giới hạn mỗi nút tối đa ba mức, không nhân bản theo số đường cấp.
CREATE FUNCTION core.my_folder_roles() RETURNS TABLE(folder_id uuid, access_level smallint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path TO 'pg_catalog' AS $$
    WITH RECURSIVE visible AS (
        SELECT g.folder_id, g.access_level FROM core.folder_grants g
        WHERE g.tenant_id=core.tenant() AND core.link_ref() IS NULL
          AND EXISTS (SELECT 1 FROM core.memberships m WHERE m.tenant_id=core.tenant() AND m.user_id=core.me() AND m.active)
          AND (g.user_id=core.me() OR g.team_id IN
              (SELECT t.team_id FROM core.team_members t WHERE t.tenant_id=core.tenant() AND t.user_id=core.me()))
        UNION
        SELECT f.id, v.access_level FROM visible v JOIN core.folders f ON f.parent_id=v.folder_id AND f.tenant_id=core.tenant()
    )
    SELECT v.folder_id, max(v.access_level) FROM visible v GROUP BY v.folder_id
$$;
REVOKE ALL ON FUNCTION core.my_folder_roles() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core.my_folder_roles() TO barista_app;

ALTER TABLE core.folders ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.folders FORCE ROW LEVEL SECURITY;
CREATE POLICY p_read ON core.folders FOR SELECT USING
    (tenant_id=(SELECT core.tenant()) AND id IN (SELECT folder_id FROM core.my_folder_roles()));
CREATE POLICY p_create ON core.folders FOR INSERT WITH CHECK
    (tenant_id=(SELECT core.tenant()) AND (SELECT core.link_ref()) IS NULL AND created_by=(SELECT core.me())
     AND EXISTS (SELECT 1 FROM core.memberships WHERE user_id=(SELECT core.me()) AND tenant_id=(SELECT core.tenant()) AND active)
     AND (parent_id IS NULL OR parent_id IN (SELECT folder_id FROM core.my_folder_roles() WHERE access_level>=2)));
GRANT SELECT, INSERT ON core.folders TO barista_app;

-- Chủ thư mục gốc nhận quyền qua cùng một cơ chế với đồng quản lý.
-- Tạo thư mục con chỉ thừa hưởng quyền, người chỉnh sửa không tự nâng thành quản lý.
CREATE FUNCTION core.folder_first_manager() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog' AS $$
BEGIN
    INSERT INTO core.folder_grants(tenant_id, folder_id, user_id, access_level)
    VALUES (NEW.tenant_id, NEW.id, NEW.created_by, 3);
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION core.folder_first_manager() FROM PUBLIC;
CREATE TRIGGER first_manager AFTER INSERT ON core.folders
FOR EACH ROW WHEN (NEW.parent_id IS NULL) EXECUTE FUNCTION core.folder_first_manager();

ALTER TABLE core.folder_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.folder_grants FORCE ROW LEVEL SECURITY;
CREATE POLICY p_manage ON core.folder_grants FOR ALL USING
    (tenant_id=(SELECT core.tenant()) AND folder_id IN (SELECT folder_id FROM core.my_folder_roles() WHERE access_level=3));
CREATE POLICY p_other ON core.folder_grants AS RESTRICTIVE FOR DELETE USING (user_id IS DISTINCT FROM (SELECT core.me()));
CREATE POLICY p_other_edit ON core.folder_grants AS RESTRICTIVE FOR UPDATE USING (user_id IS DISTINCT FROM (SELECT core.me()));
GRANT SELECT, INSERT, DELETE ON core.folder_grants TO barista_app;
GRANT UPDATE (access_level) ON core.folder_grants TO barista_app;

-- Chỉ người quản lý thấy nhật ký thay đổi quyền. Xem nội dung không cho xem danh sách người nhận.
CREATE FUNCTION core.subject_visible_folder(id uuid) RETURNS boolean
    LANGUAGE sql STABLE AS $$
    SELECT EXISTS (SELECT 1 FROM core.my_folder_roles() r WHERE r.folder_id=$1 AND r.access_level=3)
$$;
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('core.folder', 'core.subject_visible_folder', 'base');
