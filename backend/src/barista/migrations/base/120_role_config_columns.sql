-- module: core — ADR 0269 (P1): cấu hình THEO VAI là cột của core.roles. Ba bảng một-dòng-mỗi-vai (bộ công cụ trợ lý — 088, thanh bên — 111, hạng trợ
-- lý AI — 081) cùng khoá (công ty, vai), cùng người ghi, không chỉ mục / RLS riêng ⇒ thành ba cột; NULL = "không có dòng" như trước (trợ lý tự tuyển /
-- thanh bên theo mặc định của gói / hạng mặc định của công ty). Xoá vai ⇒ cấu hình của vai mất theo dòng; xoá hạng ⇒ vai về hạng mặc định
-- (ON DELETE SET NULL riêng cột ai_tier). "Ai sửa, lúc nào" của hai bảng cũ đọc ở nhật ký thao tác (core.audit_log — lệnh đặt / bỏ đã vào sổ).
-- Bản cũ chạy song song đọc ba bảng bị bỏ ⇒ DỪNG dịch vụ (deployment.json).
SET LOCAL lock_timeout = '10s';

ALTER TABLE core.roles
    ADD COLUMN tools   TEXT[] CHECK (cardinality(tools) <= 200),          -- khoá module (cả nhóm) / tên thao tác; NULL = trợ lý tự tuyển (0218)
    ADD COLUMN rail    TEXT[] CHECK (cardinality(rail) BETWEEN 1 AND 6),  -- khoá phân hệ hiện sẵn, theo thứ tự; NULL = mặc định của gói (0255)
    ADD COLUMN ai_tier TEXT,                                              -- khoá core.ai_tiers; NULL = hạng mặc định của công ty (0193)
    ADD CONSTRAINT roles_ai_tier_fkey FOREIGN KEY (tenant_id, ai_tier) REFERENCES core.ai_tiers(tenant_id, key) ON DELETE SET NULL (ai_tier);

UPDATE core.roles r SET tools = t.tools FROM core.role_tools t WHERE t.tenant_id = r.tenant_id AND t.role = r.key;
UPDATE core.roles r SET rail = t.workspaces FROM core.role_rail t WHERE t.tenant_id = r.tenant_id AND t.role = r.key;
UPDATE core.roles r SET ai_tier = t.tier FROM core.ai_role_tiers t WHERE t.tenant_id = r.tenant_id AND t.role = r.key;

DROP TABLE core.role_tools;
DROP TABLE core.role_rail;
DROP TABLE core.ai_role_tiers;
