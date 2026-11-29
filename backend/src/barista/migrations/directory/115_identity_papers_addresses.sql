-- module: parties, core — lý do: ADR 0270 mục C — người / tổ chức là hồ sơ trung tâm: giấy tờ tuỳ thân + địa chỉ có loại là bảng con của party (một nguồn cho mọi giấy tờ soạn về người đó), tài nguyên quyền riêng parties.identity cho công ty có trước, và loại hồ sơ parties.party trong sổ core.subject_kinds
-- Chỉ THÊM (bảng mới, dòng quyền mới, loại hồ sơ mới) ⇒ bản cũ chạy song song không vướng, không cần bảo trì.
--  * id_documents: giấy tờ tuỳ thân CÓ LOẠI (CCCD / CMND, hộ chiếu, giấy tờ khác) — số, ngày cấp, nơi cấp, hạn. Một người nhiều giấy (đổi CMND sang CCCD,
--    có cả hộ chiếu) ⇒ bảng con; giấy ghi sau cùng của mỗi loại là giấy hiện hành. MÃ SỐ THUẾ không ở đây: nó đã có MỘT chỗ là parties.identifiers
--    (kind 'tax_code', khoá khớp tổ chức — duy nhất theo công ty).
--  * addresses: địa chỉ CÓ LOẠI (thường trú / liên hệ / khác), mỗi loại một dòng cho một người.
--  Riêng tư: RLS theo tài nguyên parties.identity (như ngày sinh theo parties.contacts — ADR 0112): quyền danh mục (kế toán chọn bên nhận tiền) KHÔNG đọc
--  được số giấy tờ / địa chỉ. Module khác chỉ đọc / ghi qua hợp đồng hẹp parties.identity_facts / note_identity sau khi đã kiểm người gọi thấy hồ sơ của họ.
SET LOCAL lock_timeout = '10s';

CREATE TABLE parties.id_documents (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL DEFAULT core.tenant(),
 party_id UUID NOT NULL,
 kind TEXT NOT NULL CHECK (kind IN ('national_id', 'passport', 'other')),
 number TEXT NOT NULL CHECK (btrim(number) <> '' AND number = btrim(number)),
 label TEXT NOT NULL DEFAULT '',
 issued_on DATE,
 issued_by TEXT NOT NULL DEFAULT '',
 expires_on DATE,
 source TEXT NOT NULL DEFAULT '',
 recorded_by UUID,
 at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY (tenant_id, party_id) REFERENCES parties.parties (tenant_id, id),
 UNIQUE (tenant_id, party_id, kind, number),
 CHECK (issued_on IS NULL OR issued_on >= DATE '1900-01-01'),
 CHECK (expires_on IS NULL OR issued_on IS NULL OR expires_on >= issued_on)
);
CALL core.secure_table('parties.id_documents', 'parties.identity');
GRANT SELECT, INSERT, UPDATE, DELETE ON parties.id_documents TO barista_app;
COMMENT ON COLUMN parties.id_documents.number IS 'Dữ liệu cá nhân nhạy cảm: không chép vào nhật ký thao tác (ô khai audit=False), không đưa vào payload sự kiện';

CREATE TABLE parties.addresses (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL DEFAULT core.tenant(),
 party_id UUID NOT NULL,
 kind TEXT NOT NULL CHECK (kind IN ('permanent', 'contact', 'other')),
 address TEXT NOT NULL CHECK (btrim(address) <> ''),
 source TEXT NOT NULL DEFAULT '',
 recorded_by UUID,
 at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY (tenant_id, party_id) REFERENCES parties.parties (tenant_id, id),
 UNIQUE (tenant_id, party_id, kind)
);
CALL core.secure_table('parties.addresses', 'parties.identity');
GRANT SELECT, INSERT, UPDATE, DELETE ON parties.addresses TO barista_app;

-- Quyền mặc định mới của gói cho công ty có trước (Pack(grants=…) chỉ chạy khi cài mới): quản trị quản lý, giám đốc xem giấy tờ tuỳ thân & địa chỉ. Theo dõi bằng
-- pack_installs (như base/118): quản trị đã gỡ dòng quyền thì không tự cấp lại.
INSERT INTO core.grants (tenant_id, role, resource, scope, actions)
SELECT r.tenant_id, r.key, 'parties.identity', 'all', CASE WHEN r.key = 'admin' THEN ARRAY['read', 'write', 'manage'] ELSE ARRAY['read'] END
FROM core.roles r JOIN core.tenant_packs tp ON tp.tenant_id = r.tenant_id AND tp.pack = 'directory'
WHERE r.key IN ('admin', 'director')
  AND NOT EXISTS (SELECT 1 FROM core.pack_installs i WHERE i.tenant_id = r.tenant_id AND i.kind = 'grant' AND i.key = r.key || '|parties.identity')
ON CONFLICT DO NOTHING;
INSERT INTO core.pack_installs (tenant_id, kind, key, pack, version)
SELECT r.tenant_id, 'grant', r.key || '|parties.identity', 'directory', NULL
FROM core.roles r JOIN core.tenant_packs tp ON tp.tenant_id = r.tenant_id AND tp.pack = 'directory'
WHERE r.key IN ('admin', 'director')
ON CONFLICT DO NOTHING;

-- Người / tổ chức là LOẠI HỒ SƠ (m.subject): tệp, trao đổi, dòng thời gian bám được vào một người. Ai thấy hồ sơ = ai đọc được LIÊN HỆ của người đó cả
-- công ty (parties.contacts) — hẹp hơn quyền danh mục: thứ bám vào một người (bản chụp giấy tờ, trao đổi về họ) là dữ liệu cá nhân, kế toán chỉ có quyền
-- danh mục để chọn bên nhận tiền thì không thấy. Hàm chạy bằng quyền người gọi (RLS của parties.parties áp).
CREATE FUNCTION parties.subject_visible_party(id uuid) RETURNS boolean LANGUAGE sql STABLE
    AS $_$ SELECT core.can_see('parties.contacts', NULL::uuid, NULL::uuid) AND EXISTS (SELECT 1 FROM parties.parties p WHERE p.id = $1) $_$;
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('parties.party', 'parties.subject_visible_party', 'directory');
