-- module: word
-- Tệp, ADR 0299. Quyền đọc giữ nguyên, chỉ chủ sở hữu chuyển được cho người còn làm cùng công ty.
ALTER TABLE word.documents ADD COLUMN trashed_at timestamptz;
CREATE INDEX idx_word_trash ON word.documents(tenant_id,owner_id,trashed_at) WHERE trashed_at IS NOT NULL;
-- Chủ cũ mất quyền SELECT ngay khi đổi chủ. Chỉ cho đổi đúng một dòng, không nới quyền đọc.
CREATE FUNCTION word.handover_document(doc uuid, recipient uuid) RETURNS boolean
    LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog' AS $$
BEGIN
    UPDATE word.documents SET owner_id=recipient, updated_at=now()
      WHERE tenant_id=core.tenant() AND id=doc AND owner_id=core.me() AND core.link_ref() IS NULL
        AND trashed_at IS NULL AND recipient<>core.me() AND subject_id IS NULL AND draft IS NULL AND chat='[]'::jsonb AND archived_at IS NULL
        AND EXISTS (SELECT 1 FROM core.memberships WHERE tenant_id=core.tenant() AND user_id=recipient AND active)
        AND EXISTS (SELECT 1 FROM core.memberships WHERE tenant_id=core.tenant() AND user_id=core.me() AND active);
    RETURN FOUND;
END;
$$;
REVOKE ALL ON FUNCTION word.handover_document(uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION word.handover_document(uuid,uuid) TO barista_app;
