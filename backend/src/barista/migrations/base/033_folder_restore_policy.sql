-- module: core
-- Chuyển công ty sang bản cài khác (ADR 0272) với cây thư mục (ADR 0303): khai cách nạp của trigger cấp quyền quản lý đầu tiên, và phép kiểm đi kèm.
COMMENT ON TRIGGER first_manager ON core.folders IS 'restore: skip copied check=core.root_folders_have_manager fp=266a5a0ea164 — cấp quyền quản lý cho người tạo thư mục gốc ở core.folder_grants (được chép nguyên văn); chạy lại sẽ trùng dòng hoặc trả lại quyền đã gỡ';

CREATE OR REPLACE FUNCTION core.restore_check(p_tenant uuid)
 RETURNS TABLE(name text, violations bigint, sample text[])
 LANGUAGE sql
 STABLE
 SET search_path TO 'pg_catalog'
AS $$
    SELECT 'core.team_terms_match_members'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT tm.user_id::text || ':' || tm.team_id::text AS ref FROM core.team_members tm
        WHERE tm.tenant_id = p_tenant AND (SELECT count(*) FROM core.team_terms x WHERE x.tenant_id = tm.tenant_id AND x.user_id = tm.user_id AND x.team_id = tm.team_id AND x.valid_to IS NULL) <> 1
        UNION ALL
        SELECT x.id::text FROM core.team_terms x WHERE x.tenant_id = p_tenant AND x.valid_to IS NULL
          AND NOT EXISTS (SELECT 1 FROM core.team_members tm WHERE tm.tenant_id = x.tenant_id AND tm.user_id = x.user_id AND tm.team_id = x.team_id)
    ) v
    UNION ALL
    SELECT 'core.teams_have_open_parent_log'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT t.id::text AS ref FROM core.teams t WHERE t.tenant_id = p_tenant
          AND (SELECT count(*) FROM core.team_parent_log l WHERE l.tenant_id = t.tenant_id AND l.team_id = t.id AND l.valid_to IS NULL) <> 1
    ) v
    UNION ALL
    SELECT 'core.root_folders_have_manager'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT f.id::text AS ref FROM core.folders f WHERE f.tenant_id = p_tenant AND f.parent_id IS NULL
          AND NOT EXISTS (SELECT 1 FROM core.folder_grants g WHERE g.tenant_id = f.tenant_id AND g.folder_id = f.id AND g.user_id IS NOT NULL AND g.access_level = 3)
    ) v
$$;
