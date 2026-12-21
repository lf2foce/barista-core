-- module: onboard
-- Chỉ ghi nối tiếp. Định danh nguồn độc lập giữa các công ty, hệ thống, loại hồ sơ và loại địa chỉ.
CREATE TABLE onboard.address_sources (
    tenant_id uuid NOT NULL DEFAULT core.tenant(),
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    source text NOT NULL,
    entity text NOT NULL,
    source_id text NOT NULL CHECK (btrim(source_id) <> ''),
    kind text NOT NULL,
    original_address text NOT NULL CHECK (btrim(original_address) <> ''),
    lookup jsonb NOT NULL,
    staged_on date NOT NULL,
    staged_by uuid NOT NULL REFERENCES core.users(id),
    at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, id),
    UNIQUE (tenant_id, source, entity, source_id, kind)
);
CREATE INDEX address_queue ON onboard.address_sources (tenant_id, at, id);
CALL core.secure_tenant('onboard.address_sources');
CREATE POLICY p_onboard ON onboard.address_sources AS RESTRICTIVE
    USING ((SELECT core.scope('onboard')) = 'all');
GRANT SELECT, INSERT ON onboard.address_sources TO barista_app;

CREATE TABLE onboard.address_confirmations (
    tenant_id uuid NOT NULL DEFAULT core.tenant(),
    address_id uuid NOT NULL,
    country text NOT NULL DEFAULT 'VN' CHECK (country = 'VN'),
    location_as_of date NOT NULL,
    province_code text NOT NULL CHECK (province_code ~ '^[0-9]{2}$'),
    ward_code text NOT NULL CHECK (ward_code ~ '^[0-9]{5}$'),
    address_detail text NOT NULL CHECK (btrim(address_detail) <> ''),
    normalized_address text NOT NULL,
    evidence text NOT NULL,
    confirmed_by uuid NOT NULL REFERENCES core.users(id),
    at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, address_id, location_as_of),
    FOREIGN KEY (tenant_id, address_id) REFERENCES onboard.address_sources(tenant_id, id),
    FOREIGN KEY (country, location_as_of, province_code) REFERENCES core.locations(country, as_of, code),
    FOREIGN KEY (country, location_as_of, ward_code) REFERENCES core.locations(country, as_of, code)
);
CALL core.secure_tenant('onboard.address_confirmations');
CREATE POLICY p_onboard ON onboard.address_confirmations AS RESTRICTIVE
    USING ((SELECT core.scope('onboard')) = 'all');
GRANT SELECT, INSERT ON onboard.address_confirmations TO barista_app;

CREATE FUNCTION onboard.subject_visible_address(id uuid) RETURNS boolean
    LANGUAGE sql STABLE AS $$
    SELECT core.scope('onboard') = 'all' AND EXISTS (SELECT 1 FROM onboard.address_sources s WHERE s.id = $1)
    $$;
INSERT INTO core.subject_kinds (kind, visible_fn, pack)
VALUES ('onboard.address','onboard.subject_visible_address','base');
