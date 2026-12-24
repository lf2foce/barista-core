-- module: core
-- MÃ MỘT LẦN CHO NGƯỜI NGOÀI CÔNG TY (ADR 0298): phụ huynh, học viên, khách hàng của một công ty đăng nhập web riêng của gói bằng mã gửi vào email. Tách hẳn
-- khỏi ``core.login_codes`` (mã của nhân sự): mã ở đây không bao giờ mở được phiên Barista. Chỉ kernel đọc / ghi (như ``core.login_codes``: chính sách false,
-- không cấp quyền cho barista_app). Chỉ thêm bảng ⇒ rolling.
CREATE TABLE core.outside_codes (
    id          uuid PRIMARY KEY,
    tenant_id   uuid NOT NULL REFERENCES core.tenants (id) ON DELETE CASCADE,
    module      text NOT NULL CHECK (module ~ '^[a-z_]+$'),
    email       text NOT NULL CHECK (length(email) BETWEEN 3 AND 254),
    code_hash   text NOT NULL,
    attempts    integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz NOT NULL,
    used_at     timestamptz
);
CREATE INDEX idx_outside_codes_email ON core.outside_codes (tenant_id, module, email, created_at DESC);
CREATE INDEX idx_outside_codes_created ON core.outside_codes (tenant_id, created_at);
ALTER TABLE core.outside_codes ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.outside_codes FORCE ROW LEVEL SECURITY;
CREATE POLICY p_outside_codes ON core.outside_codes USING (false);
COMMENT ON TABLE core.outside_codes IS 'Mã một lần gửi qua email cho người ngoài công ty (ADR 0298): băm, 10 phút, tối đa 5 lần sai';
