-- module: core, flow — lý do: tách màn Dự án của module flow thành gói riêng: bật gói (core.tenant_packs) theo dữ liệu có sẵn (flow.plans) và chuyển màn đã ghim
-- DỰ ÁN thành gói riêng (ADR 0297). Bảng không đổi: chỉ bật gói cho công ty đã có dự án, để không ai mất màn đang dùng. Công ty chưa có dự án thì không tự bật.
-- Chỉ thêm dòng ⇒ rolling.
INSERT INTO core.tenant_packs (tenant_id, pack) SELECT DISTINCT tenant_id, 'project' FROM flow.plans ON CONFLICT DO NOTHING;
INSERT INTO core.tenant_entitlements (tenant_id, pack, granted_by, note)
    SELECT DISTINCT tenant_id, 'project', 'migration', 'đã có dự án trước khi tách gói' FROM flow.plans ON CONFLICT DO NOTHING;
-- màn "Dự án" người dùng đã ghim ở phân hệ Việc đi theo sang phân hệ Dự án
INSERT INTO core.user_pins (tenant_id, user_id, workspace, key, position, created_at)
    SELECT tenant_id, user_id, 'project', key, position, created_at FROM core.user_pins WHERE workspace = 'work' AND key = 'plans' ON CONFLICT DO NOTHING;
DELETE FROM core.user_pins WHERE workspace = 'work' AND key = 'plans';
