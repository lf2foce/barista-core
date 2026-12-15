-- module: onboard
-- Không suy chữ ký hay dấu nguồn cho các lượt cũ.
ALTER TABLE onboard.runs ADD COLUMN review_groups text[] NOT NULL DEFAULT '{}';
ALTER TABLE onboard.exceptions ADD COLUMN source_hash text;
ALTER TABLE onboard.exception_reviews
    ADD COLUMN batch_hash text,
    ADD COLUMN inherited_run_id uuid,
    ADD COLUMN inherited_exception_id bigint,
    ADD CHECK ((inherited_run_id IS NULL) = (inherited_exception_id IS NULL)),
    ADD FOREIGN KEY (tenant_id, inherited_run_id, inherited_exception_id)
        REFERENCES onboard.exceptions(tenant_id, run_id, id);
CREATE INDEX exceptions_by_source ON onboard.exceptions(tenant_id,run_id,entity,source_id);
