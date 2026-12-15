-- module: onboard
-- Thêm dữ liệu, tương thích khi nâng cuốn chiếu. Chỉ cấp quyền ghi nối tiếp cho nhật ký xử lý.
ALTER TABLE onboard.runs
    ADD COLUMN required_settings text[] NOT NULL DEFAULT '{}',
    ADD COLUMN review_actions jsonb NOT NULL DEFAULT '{}';
ALTER TABLE onboard.exceptions ADD COLUMN amount_vnd bigint,
    ADD UNIQUE (tenant_id, run_id, id);

CREATE TABLE onboard.exception_reviews (
    tenant_id uuid NOT NULL DEFAULT core.tenant(),
    run_id uuid NOT NULL,
    exception_id bigint NOT NULL,
    revision bigint GENERATED ALWAYS AS IDENTITY,
    status text NOT NULL CHECK (status IN ('assigned', 'waiting', 'accepted')),
    handler uuid NOT NULL REFERENCES core.users(id),
    reviewed_by uuid NOT NULL REFERENCES core.users(id),
    note text NOT NULL CHECK (length(btrim(note)) BETWEEN 3 AND 1000),
    grouped boolean NOT NULL,
    at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, run_id, exception_id, revision),
    FOREIGN KEY (tenant_id, run_id, exception_id) REFERENCES onboard.exceptions(tenant_id, run_id, id)
);
COMMENT ON TABLE onboard.exception_reviews IS 'Nhật ký giao việc, chờ bổ sung và xác nhận từng ngoại lệ chuyển dữ liệu';
CALL core.secure_tenant('onboard.exception_reviews');
GRANT SELECT, INSERT ON TABLE onboard.exception_reviews TO barista_app;
CREATE UNIQUE INDEX exception_accepted ON onboard.exception_reviews(tenant_id,run_id,exception_id) WHERE status='accepted';
CREATE FUNCTION onboard.subject_visible_run(id uuid) RETURNS boolean
    LANGUAGE sql STABLE AS $$
    SELECT core.scope('onboard') = 'all' AND EXISTS (SELECT 1 FROM onboard.runs r WHERE r.id = $1)
    $$;
INSERT INTO core.subject_kinds (kind, visible_fn, pack)
VALUES ('onboard.run','onboard.subject_visible_run','base');
