-- module: core
-- Danh mục công khai toàn bản cài. Nguồn Địa Chỉ Việt CC BY 4.0, 20/09/2026.
-- Bước dữ liệu stage_vn_20260920 kiểm SHA-256, COPY và đối chiếu đích trong cùng giao dịch.
CREATE TABLE core.locations (
    country text NOT NULL CHECK (country ~ '^[A-Z]{2}$'),
    code text NOT NULL,
    parent_code text,
    kind text NOT NULL,
    name text NOT NULL,
    name_key text NOT NULL CHECK (name_key <> ''),
    resolution text,
    as_of date NOT NULL,
    PRIMARY KEY (country, code),
    FOREIGN KEY (country, parent_code) REFERENCES core.locations (country, code),
    CHECK (country <> 'VN' OR (
        (parent_code IS NULL AND code ~ '^[0-9]{2}$' AND kind IN ('Tỉnh', 'Thành phố'))
        OR (parent_code IS NOT NULL AND parent_code ~ '^[0-9]{2}$' AND code ~ '^[0-9]{5}$'
            AND kind IN ('Xã', 'Phường', 'Đặc khu'))
    ))
);
INSERT INTO core.locations (country, code, parent_code, kind, name, name_key, resolution, as_of)
SELECT 'VN', code, parent_code, kind, name, name_key, resolution, DATE '2026-09-20' FROM pg_temp.vn_units;
CREATE INDEX locations_parent ON core.locations (country, parent_code, code);
CREATE INDEX locations_name ON core.locations (country, name_key text_pattern_ops);

-- Mã có thể được dùng lại. Không trỏ mã cũ vào danh mục hiện tại.
CREATE TABLE core.location_changes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    country text NOT NULL,
    old_code text,
    old_name text NOT NULL,
    old_alias text,
    old_district text,
    old_province text,
    name_key text,
    alias_key text,
    district_key text,
    province_key text,
    new_code text NOT NULL,
    scope text NOT NULL CHECK (scope <> ''),
    FOREIGN KEY (country, new_code) REFERENCES core.locations (country, code),
    CHECK (country <> 'VN' OR (new_code ~ '^[0-9]{5}$' AND (old_code IS NULL OR old_code ~ '^[0-9]{5}$'))),
    UNIQUE (country, old_code, new_code)
);
INSERT INTO core.location_changes (country, old_code, old_name, old_alias, old_district, old_province,
                                   name_key, alias_key, district_key, province_key, new_code, scope)
SELECT 'VN', old_code, old_name, old_alias, old_district, old_province,
       name_key, alias_key, district_key, province_key, new_code, scope
FROM pg_temp.vn_changes;
CREATE INDEX location_changes_name ON core.location_changes (country, name_key);
CREATE INDEX location_changes_alias ON core.location_changes (country, alias_key) WHERE alias_key IS NOT NULL;
CREATE INDEX location_changes_new ON core.location_changes (country, new_code);

ALTER TABLE core.locations ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.locations FORCE ROW LEVEL SECURITY;
ALTER TABLE core.location_changes ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.location_changes FORCE ROW LEVEL SECURITY;
CREATE POLICY p_read ON core.locations FOR SELECT USING (true);
CREATE POLICY p_read ON core.location_changes FOR SELECT USING (true);
REVOKE ALL ON core.locations, core.location_changes FROM PUBLIC, barista_app;
GRANT SELECT ON core.locations, core.location_changes TO barista_app;
