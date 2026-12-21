-- module: core
-- as_of là ngày của ảnh chụp danh mục. Không suy ngược ngày hiệu lực từng địa danh từ bản đầu.
CREATE TABLE core.location_editions (
    country text NOT NULL,
    as_of date NOT NULL,
    previous_date date,
    source text NOT NULL CHECK (btrim(source) <> ''),
    digest text NOT NULL CHECK (digest ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (country, as_of),
    UNIQUE (country, previous_date),
    UNIQUE (country, as_of, previous_date),
    CHECK (previous_date < as_of),
    FOREIGN KEY (country, previous_date) REFERENCES core.location_editions(country, as_of)
);
CREATE UNIQUE INDEX location_first_edition ON core.location_editions(country) WHERE previous_date IS NULL;
INSERT INTO core.location_editions(country, as_of, source, digest)
VALUES ('VN', DATE '2026-09-20', 'Địa Chỉ Việt · https://diachiviet.com/du-lieu-mo/ · CC BY 4.0',
        'ee77bce9b9bb7c274a6205d85c05b9e913f5f2947d8188da43526708f2d6e8af');

-- Bỏ các khóa cũ trong cùng giao dịch. Khi mới có một mốc, truy vấn của bản đang chạy vẫn đọc cùng số dòng.
ALTER TABLE core.location_changes
    DROP CONSTRAINT location_changes_country_new_code_fkey,
    DROP CONSTRAINT location_changes_country_old_code_new_code_key,
    DROP CONSTRAINT location_changes_check,
    ADD COLUMN as_of date NOT NULL DEFAULT DATE '2026-09-20',
    ADD COLUMN previous_date date;
ALTER TABLE core.locations DROP CONSTRAINT locations_country_parent_code_fkey;
ALTER TABLE core.locations DROP CONSTRAINT locations_pkey;
ALTER TABLE core.locations
    ADD PRIMARY KEY (country, as_of, code),
    ADD FOREIGN KEY (country, as_of) REFERENCES core.location_editions(country, as_of),
    ADD FOREIGN KEY (country, as_of, parent_code) REFERENCES core.locations(country, as_of, code);
ALTER TABLE core.location_changes
    ALTER COLUMN as_of DROP DEFAULT,
    ADD UNIQUE (country, as_of, old_code, new_code),
    ADD FOREIGN KEY (country, as_of, new_code) REFERENCES core.locations(country, as_of, code),
    ADD FOREIGN KEY (country, previous_date, old_code) REFERENCES core.locations(country, as_of, code),
    ADD FOREIGN KEY (country, as_of, previous_date) REFERENCES core.location_editions(country, as_of, previous_date),
    ADD CHECK ((previous_date IS NULL) = (country = 'VN' AND as_of = DATE '2026-09-20')),
    ADD CHECK (previous_date IS NULL OR old_code IS NOT NULL),
    ADD CHECK (old_code IS NULL OR length(old_code) = length(new_code));
CREATE INDEX location_successors ON core.location_changes (country, previous_date, old_code);
ALTER TABLE core.location_editions ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.location_editions FORCE ROW LEVEL SECURITY;
CREATE POLICY p_read ON core.location_editions FOR SELECT USING (true);
REVOKE ALL ON core.location_editions FROM PUBLIC, barista_app;
GRANT SELECT ON core.location_editions TO barista_app;
-- Chỉ vai sở hữu bảng khi chạy migration được nối thêm. Không cấp UPDATE, DELETE cho ứng dụng.
CREATE POLICY p_append ON core.location_editions FOR INSERT TO CURRENT_USER WITH CHECK (true);
CREATE POLICY p_append ON core.locations FOR INSERT TO CURRENT_USER WITH CHECK (true);
CREATE POLICY p_append ON core.location_changes FOR INSERT TO CURRENT_USER WITH CHECK (true);
