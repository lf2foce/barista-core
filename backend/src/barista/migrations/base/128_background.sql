-- module: core — ADR 0270 (mục F): KHÔNG GÌ TỰ CHẠY KHI CHƯA BẬT. Sổ "việc tự chạy" của từng công ty: công ty × việc nền (khoá ``<module>.<tên>`` do module
-- khai — Module.background / vòng quét) ⇒ đang bật không, ai bật, lúc nào, lần chạy gần nhất. KHÔNG có dòng = TẮT: công ty mới, create-company và mọi hồ sơ
-- nạp mẫu không tự chạy vòng nền nào cho tới khi quản trị bật từng việc (lệnh admin.set_background, trợ lý cấm, qua chuỗi duyệt đổi quyền). Không dùng
-- core.settings: công tắc cài đặt đi kèm mặc định gói, nằm trong gói cấu hình chép giữa công ty và trợ lý được đề xuất đổi — xem kernel/background.py.
-- Khung chạy nền (vòng quét, bên nghe của luật tự động, đề xuất buổi sáng, bộ máy việc nhiều ngày, webhook) đọc sổ này ở MỘT chỗ mỗi khung.
-- Bảng mới + thêm dòng luật duyệt ⇒ bản cũ chạy song song không đọc / ghi ⇒ không bảo trì (bản cũ vẫn tự chạy như trước tới khi chuyển xong).
SET LOCAL lock_timeout = '10s';

CREATE TABLE core.background (
    tenant_id   uuid NOT NULL DEFAULT core.tenant() REFERENCES core.tenants(id) ON DELETE CASCADE,
    job         text NOT NULL CHECK (job ~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$'),
    enabled     boolean NOT NULL,
    enabled_by  uuid REFERENCES core.users(id),          -- người đổi trạng thái lần gần nhất (bật hoặc tắt)
    enabled_at  timestamptz NOT NULL DEFAULT now(),      -- lúc đổi trạng thái lần gần nhất
    last_run_at timestamptz,                             -- lần gần nhất khung chạy nền chạy việc này cho công ty (lõi ghi bằng kết nối chủ)
    PRIMARY KEY (tenant_id, job)
);
CREATE INDEX idx_background_on ON core.background (job, tenant_id) WHERE enabled;
CALL core.secure_tenant('core.background');
GRANT SELECT, INSERT ON core.background TO barista_app;
GRANT UPDATE (enabled, enabled_by, enabled_at) ON core.background TO barista_app;
COMMENT ON TABLE core.background IS 'Việc tự chạy của công ty (ADR 0270 F): không có dòng = tắt; khoá khai trong code, bật / tắt là dữ liệu';

-- Luật duyệt cho lệnh mới ``admin.set_background`` ở MỌI công ty đang có chuỗi "access_change" (deploy chỉ chạy migration; công ty mới nhận luật qua
-- admin.install_defaults — core_ops): bật một việc tự chạy = cho hệ thống tự làm thay người ⇒ chủ tài khoản duyệt như đổi quyền. Chỉ thêm dòng.
INSERT INTO core.approval_rules (tenant_id, command, chain)
SELECT c.tenant_id, 'admin.set_background', 'access_change' FROM core.approval_chains c
WHERE c.key = 'access_change'
  AND NOT EXISTS (SELECT 1 FROM core.pack_installs i WHERE i.tenant_id = c.tenant_id AND i.kind = 'rule' AND i.key = 'admin.set_background')
ON CONFLICT DO NOTHING;
INSERT INTO core.pack_installs (tenant_id, kind, key, pack, version)
SELECT c.tenant_id, 'rule', 'admin.set_background', 'base', NULL FROM core.approval_chains c
WHERE c.key = 'access_change' ON CONFLICT DO NOTHING;
