-- module: parties
-- Địa chỉ trên giấy tờ giữ nguyên đến khi người quản lý đối chiếu. Không suy mã từ tên.
-- Tham chiếu danh mục của gói nền qua thao tác core.locations, không nhân bản danh mục.
ALTER TABLE parties.addresses
    ADD COLUMN country text,
    ADD COLUMN location_as_of date,
    ADD COLUMN province_code text,
    ADD COLUMN ward_code text,
    ADD COLUMN address_detail text,
    ADD COLUMN original_address text,
    ADD CONSTRAINT addresses_location_complete CHECK (
        (num_nonnulls(country, location_as_of, province_code, ward_code, address_detail, original_address) = 0)
        OR (num_nonnulls(country, location_as_of, province_code, ward_code, address_detail) = 5
            AND country = 'VN' AND province_code ~ '^[0-9]{2}$' AND ward_code ~ '^[0-9]{5}$'
            AND btrim(address_detail) <> '')
    );
