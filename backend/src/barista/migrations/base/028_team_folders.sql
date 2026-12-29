-- module: core
-- Thư mục làm việc: mỗi mục là một quyền xem bản đang làm, không phải bản công bố của Kho.
CREATE TABLE core.team_folders (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL DEFAULT core.tenant() REFERENCES core.tenants(id) ON DELETE CASCADE,
    team_id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT core.me() REFERENCES core.users(id),
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 100),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX team_folder_name ON core.team_folders (tenant_id, team_id, lower(name));
ALTER TABLE core.team_folders ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.team_folders FORCE ROW LEVEL SECURITY;
CREATE POLICY p_member ON core.team_folders FOR SELECT USING (tenant_id = (SELECT core.tenant()) AND (SELECT core.link_ref()) IS NULL AND
    team_id IN (SELECT tm.team_id FROM core.team_members tm WHERE tm.user_id = (SELECT core.me())));
CREATE POLICY p_create ON core.team_folders FOR INSERT WITH CHECK (tenant_id = (SELECT core.tenant()) AND created_by = (SELECT core.me()) AND
    team_id IN (SELECT tm.team_id FROM core.team_members tm WHERE tm.user_id = (SELECT core.me())));
CREATE POLICY p_drop ON core.team_folders FOR DELETE USING (tenant_id = (SELECT core.tenant()) AND (created_by = (SELECT core.me()) OR
    team_id IN (SELECT tm.team_id FROM core.team_members tm WHERE tm.user_id = (SELECT core.me()) AND tm.is_lead)));
GRANT SELECT, INSERT, DELETE ON core.team_folders TO barista_app;

CREATE TABLE core.team_documents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL DEFAULT core.tenant() REFERENCES core.tenants(id) ON DELETE CASCADE,
    folder_id uuid NOT NULL,
    shared_by uuid NOT NULL DEFAULT core.me() REFERENCES core.users(id) ON DELETE CASCADE,
    doc_kind text NOT NULL,
    doc_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, folder_id, doc_kind, doc_id),
    FOREIGN KEY (tenant_id, folder_id) REFERENCES core.team_folders(tenant_id, id) ON DELETE CASCADE
);
CREATE INDEX team_documents_doc ON core.team_documents(tenant_id, doc_kind, doc_id);
ALTER TABLE core.team_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.team_documents FORCE ROW LEVEL SECURITY;
CREATE POLICY p_read ON core.team_documents FOR SELECT USING (tenant_id = (SELECT core.tenant()) AND (SELECT core.link_ref()) IS NULL
    AND (shared_by = (SELECT core.me()) OR folder_id IN (SELECT id FROM core.team_folders)));
CREATE POLICY p_add ON core.team_documents FOR INSERT WITH CHECK (tenant_id = (SELECT core.tenant()) AND shared_by = (SELECT core.me())
    AND folder_id IN (SELECT id FROM core.team_folders));
CREATE POLICY p_remove ON core.team_documents FOR DELETE USING (tenant_id = (SELECT core.tenant()) AND (shared_by = (SELECT core.me()) OR
    folder_id IN (SELECT f.id FROM core.team_folders f JOIN core.team_members tm ON tm.team_id=f.team_id WHERE tm.user_id=(SELECT core.me()) AND tm.is_lead)));
GRANT SELECT, INSERT, DELETE ON core.team_documents TO barista_app;

-- Phần tải dở chưa phải tài liệu. Hết hạn riêng, tách khỏi thời hạn giữ tài liệu.
ALTER TABLE core.files ADD COLUMN staged_until timestamptz;
CREATE INDEX idx_files_staged ON core.files(staged_until) WHERE staged_until IS NOT NULL;
