-- module: core
-- ADR 0300. No guessed dates for legacy settings. The first change records the previous baseline.
CREATE TABLE core.setting_history (
    tenant_id uuid NOT NULL DEFAULT core.tenant(),
    id bigint GENERATED ALWAYS AS IDENTITY,
    key text NOT NULL,
    effective_from date NOT NULL,
    cancels bigint,
    previous boolean NOT NULL,
    enabled boolean NOT NULL,
    changed_by uuid DEFAULT core.me() REFERENCES core.users(id),
    changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, id),
    UNIQUE (tenant_id, cancels),
    FOREIGN KEY (tenant_id, cancels) REFERENCES core.setting_history(tenant_id, id),
    FOREIGN KEY (tenant_id, key) REFERENCES core.settings(tenant_id, key) ON DELETE CASCADE
);
CREATE INDEX setting_history_lookup ON core.setting_history (tenant_id, key, effective_from DESC, id DESC);
CALL core.secure_tenant('core.setting_history');
GRANT SELECT, INSERT ON core.setting_history TO barista_app;

-- Resolve on read even if no worker runs at midnight. The caller supplies the tenant's local day.
CREATE FUNCTION core.setting_value(p_tenant uuid, p_key text, p_base boolean, p_day date) RETURNS boolean
    LANGUAGE sql STABLE AS $$
    SELECT coalesce((SELECT h.enabled FROM core.setting_history h
                     WHERE h.tenant_id=p_tenant AND h.key=p_key AND h.effective_from <= p_day
                       AND h.cancels IS NULL
                       AND NOT EXISTS (SELECT FROM core.setting_history c WHERE c.tenant_id=h.tenant_id AND c.cancels=h.id)
                     ORDER BY h.effective_from DESC, h.id DESC LIMIT 1), p_base)
$$;
CREATE OR REPLACE FUNCTION core.setting_on(p_key text, p_default boolean) RETURNS boolean
    LANGUAGE sql STABLE AS $$
    SELECT coalesce((SELECT core.setting_value(s.tenant_id, s.key, s.enabled, core.today())
                     FROM core.settings s WHERE s.tenant_id = core.tenant() AND s.key = p_key), p_default)
$$;
