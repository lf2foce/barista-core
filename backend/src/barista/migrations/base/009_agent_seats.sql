-- module: core
-- GHẾ AGENT THAY MẶT NGƯỜI ỦY QUYỀN (ADR 0284 lát 1). Agent tự vận hành (vòng quét / việc nền của gói) chạy bằng quyền của MỘT người ủy quyền, giới hạn bởi
-- ỦY QUYỀN là dữ liệu: năng lực (lệnh / truy vấn được gọi, kèm phạm vi hồ sơ tuỳ chọn), hạn mức tiền (mỗi lần / tổng / theo kỳ), ngân sách model bằng TIỀN,
-- thời hạn; nút dừng ba trạng thái. Lõi giữ và kiểm (kernel/seat_gate.py) — gói chỉ KHAI mẫu ghế (``Module.seat``).
-- * ``core.seat_templates``: mẫu ghế gói khai, cài qua ``admin.install_defaults`` (chỉ thêm) — danh sách chọn khi tạo ghế.
-- * ``core.agent_seats``: ghế — đúng MỘT người ủy quyền; quyền xem / sửa theo tài nguyên ``core.seats`` (của mình = người ủy quyền).
-- * ``core.seat_mandates``: ủy quyền của ghế, CÓ PHIÊN BẢN, CHỈ THÊM (bản mới thay bản cũ; ứng dụng không có quyền UPDATE / DELETE).
-- * ``core.seat_holds``: sổ GIỮ CHỖ ngân sách của ghế, CHỈ THÊM: mỗi khoản (mã lệnh) có các dòng sự kiện hold → settle | release | unknown; khoá chống lặp
--   (ghế, loại, mã, sự kiện). Khoản chưa quyết toán (hold / unknown) tính như ĐÃ TIÊU — không trả ngân sách khi chưa biết tiền đã đi hay chưa.
-- * Cột ``seat_id`` ở nhật ký thao tác và lượt dùng AI: dòng do ghế làm ghi ghế + người ủy quyền (``user_id``).
-- Chỉ thêm — bản cũ không đọc / ghi bảng mới, cột mới cho phép NULL ⇒ chạy cùng lúc được (rolling).

CREATE TABLE core.seat_templates (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    module text NOT NULL,
    label text NOT NULL,
    help text DEFAULT ''::text NOT NULL,
    capabilities text[] DEFAULT '{}'::text[] NOT NULL,
    installed_at timestamp with time zone DEFAULT now() NOT NULL,
    PRIMARY KEY (tenant_id, key),
    CONSTRAINT seat_templates_key_check CHECK (key ~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$'),
    CONSTRAINT seat_templates_label_check CHECK (btrim(label) <> ''),
    FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE
);
CALL core.secure_tenant('core.seat_templates');
GRANT SELECT, INSERT, UPDATE ON TABLE core.seat_templates TO barista_app;

CREATE TABLE core.agent_seats (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    template text NOT NULL,
    module text NOT NULL,
    label text NOT NULL,
    delegator_id uuid NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    expires_at timestamp with time zone,
    created_by uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    status_at timestamp with time zone DEFAULT now() NOT NULL,
    status_by uuid,
    status_note text DEFAULT ''::text NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (tenant_id, id),
    CONSTRAINT agent_seats_status_check CHECK (status = ANY (ARRAY['active'::text, 'paused'::text, 'stopping'::text, 'stopped'::text])),
    CONSTRAINT agent_seats_label_check CHECK (btrim(label) <> ''),
    FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, template) REFERENCES core.seat_templates(tenant_id, key),
    FOREIGN KEY (delegator_id) REFERENCES core.users(id),
    FOREIGN KEY (created_by) REFERENCES core.users(id),
    FOREIGN KEY (status_by) REFERENCES core.users(id)
);
CREATE INDEX agent_seats_delegator ON core.agent_seats (tenant_id, delegator_id);
CALL core.secure_table('core.agent_seats', 'core.seats', 'delegator_id');
GRANT SELECT, INSERT, UPDATE ON TABLE core.agent_seats TO barista_app;

CREATE TABLE core.seat_mandates (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    seat_id uuid NOT NULL,
    version integer NOT NULL,
    -- [{command, subject_kind?, subject_ids?: [mã], own?: bool}] — phạm vi hồ sơ chỉ cho lệnh khai khoá hồ sơ (ADR 0270 mục A); lõi kiểm lúc lưu
    capabilities jsonb DEFAULT '[]'::jsonb NOT NULL,
    money_per_call_vnd bigint,
    money_total_vnd bigint,
    money_period text,
    money_period_vnd bigint,
    model_budget_vnd bigint,
    model_per_call_vnd bigint,
    expires_at timestamp with time zone,
    note text DEFAULT ''::text NOT NULL,
    created_by uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (seat_id, version),
    CONSTRAINT seat_mandates_version_check CHECK (version >= 1),
    CONSTRAINT seat_mandates_capabilities_check CHECK (jsonb_typeof(capabilities) = 'array'),
    CONSTRAINT seat_mandates_period_check CHECK (money_period IS NULL OR money_period = ANY (ARRAY['day'::text, 'week'::text, 'month'::text])),
    CONSTRAINT seat_mandates_period_pair CHECK ((money_period IS NULL) = (money_period_vnd IS NULL)),
    CONSTRAINT seat_mandates_money_check CHECK (coalesce(money_per_call_vnd, 0) >= 0 AND coalesce(money_total_vnd, 0) >= 0
                                                AND coalesce(money_period_vnd, 0) >= 0 AND coalesce(model_budget_vnd, 0) >= 0
                                                AND coalesce(model_per_call_vnd, 0) >= 0),
    FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, seat_id) REFERENCES core.agent_seats(tenant_id, id),
    FOREIGN KEY (created_by) REFERENCES core.users(id)
);
CALL core.secure_child('core.seat_mandates', 'core.agent_seats', 'seat_id');
GRANT SELECT, INSERT ON TABLE core.seat_mandates TO barista_app;

CREATE TABLE core.seat_holds (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    seat_id uuid NOT NULL,
    kind text NOT NULL,
    ref text NOT NULL,
    event text NOT NULL,
    amount_vnd bigint NOT NULL,
    currency text DEFAULT 'VND'::text NOT NULL,
    period text DEFAULT ''::text NOT NULL,
    command text DEFAULT ''::text NOT NULL,
    provider text DEFAULT ''::text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    by_user uuid,
    at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (seat_id, kind, ref, event),
    CONSTRAINT seat_holds_kind_check CHECK (kind = ANY (ARRAY['money'::text, 'model'::text])),
    CONSTRAINT seat_holds_event_check CHECK (event = ANY (ARRAY['hold'::text, 'settle'::text, 'release'::text, 'unknown'::text])),
    CONSTRAINT seat_holds_amount_check CHECK (amount_vnd >= 0),
    CONSTRAINT seat_holds_ref_check CHECK (btrim(ref) <> ''),
    FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, seat_id) REFERENCES core.agent_seats(tenant_id, id),
    FOREIGN KEY (by_user) REFERENCES core.users(id)
);
CREATE INDEX seat_holds_seat ON core.seat_holds (seat_id, kind, period);
CALL core.secure_child('core.seat_holds', 'core.agent_seats', 'seat_id');
GRANT SELECT, INSERT ON TABLE core.seat_holds TO barista_app;

ALTER TABLE core.audit_log ADD COLUMN seat_id uuid;
COMMENT ON COLUMN core.audit_log.seat_id IS 'Ghế agent đã làm thao tác (ADR 0284) — user_id là người ủy quyền; NULL = người / trợ lý trong lượt chat / hệ thống';
CREATE INDEX audit_log_seat ON core.audit_log (tenant_id, seat_id, subject_kind, subject_id) WHERE seat_id IS NOT NULL;
ALTER TABLE core.ai_usage ADD COLUMN seat_id uuid;
COMMENT ON COLUMN core.ai_usage.seat_id IS 'Ghế agent của lượt (ADR 0284) — user_id là người ủy quyền chịu hạn mức';

-- Ghế là một LOẠI HỒ SƠ (ADR 0270 mục A): lệnh trên ghế mang khoá hồ sơ ``core.seat`` trên nhật ký / phiếu / đề xuất; thấy hồ sơ = thấy dòng ghế (RLS ``core.seats``)
CREATE FUNCTION core.subject_visible_seat(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM core.agent_seats s WHERE s.id = $1) $_$;
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('core.seat', 'core.subject_visible_seat', 'base');
