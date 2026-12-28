-- module: core, onboard, mgmt — lý do: ADR 0300, chỉ đọc hai mốc chặn của công ty, kể cả khi ẩn gói báo cáo.
ALTER TABLE core.setting_history
    ADD COLUMN is_baseline boolean NOT NULL DEFAULT false,
    ADD COLUMN approved_by uuid[] NOT NULL DEFAULT '{}',
    ADD CONSTRAINT baseline_review CHECK (NOT is_baseline OR
        (cancels IS NULL AND changed_by IS NOT NULL AND cardinality(approved_by)>0 AND NOT changed_by=ANY(approved_by)));

CREATE FUNCTION core.setting_baseline_open() RETURNS boolean LANGUAGE plpgsql STABLE AS $$
BEGIN
    IF core.tenant() IS NULL OR EXISTS (SELECT FROM onboard.live WHERE tenant_id=core.tenant()) THEN
        RETURN false;
    END IF;
    IF to_regclass('mgmt.snapshots') IS NOT NULL THEN
        RETURN NOT EXISTS (SELECT FROM mgmt.snapshots WHERE tenant_id=core.tenant());
    END IF;
    RETURN true;
END $$;

-- Giữ mọi lần chọn cũ để kiểm tra. Mốc gốc mới thay cả các lần đổi theo ngày trước nó.
CREATE OR REPLACE FUNCTION core.setting_value(p_tenant uuid, p_key text, p_base boolean, p_day date) RETURNS boolean
    LANGUAGE sql STABLE AS $$
    SELECT coalesce((SELECT h.enabled FROM core.setting_history h
                     WHERE h.tenant_id=p_tenant AND h.key=p_key AND (h.is_baseline OR h.effective_from <= p_day)
                       AND h.cancels IS NULL
                       AND NOT EXISTS (SELECT FROM core.setting_history c WHERE c.tenant_id=h.tenant_id AND c.cancels=h.id)
                     ORDER BY h.id DESC LIMIT 1), p_base)
$$;

INSERT INTO core.approval_rules (tenant_id, command, chain)
SELECT tenant_id, 'admin.apply_setting_baseline', key FROM core.approval_chains WHERE key='onboard_signoff'
ON CONFLICT DO NOTHING;
