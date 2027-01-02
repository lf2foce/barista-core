-- module: core
-- Màn hình chính trên iPhone: mỗi người tự xếp ứng dụng, cỡ ô và số muốn xem. Một dòng mỗi người mỗi công ty; chưa có dòng là theo mặc định của vai.
CREATE TABLE core.user_home (
    tenant_id uuid DEFAULT core.tenant() NOT NULL REFERENCES core.tenants(id) ON DELETE CASCADE,
    user_id uuid DEFAULT core.me() NOT NULL REFERENCES core.users(id) ON DELETE CASCADE,
    tiles jsonb NOT NULL,
    dock text[] NOT NULL,
    PRIMARY KEY (tenant_id, user_id)
);
ALTER TABLE core.user_home ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.user_home FORCE ROW LEVEL SECURITY;
CREATE POLICY p_own ON core.user_home USING (tenant_id = (SELECT core.tenant()) AND user_id = (SELECT core.me()))
    WITH CHECK (tenant_id = (SELECT core.tenant()) AND user_id = (SELECT core.me()));
GRANT SELECT, INSERT, UPDATE, DELETE ON core.user_home TO barista_app;
