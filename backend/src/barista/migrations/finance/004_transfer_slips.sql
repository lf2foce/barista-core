-- module: acct
-- ADR 0280: CHỨNG TỪ CHUYỂN KHOẢN (uỷ nhiệm chi) của tiền RA + lệnh chi là HỒ SƠ.
-- * ``acct.transfer_slips``: mỗi dòng MỘT tệp kế toán tải lên (ảnh / PDF uỷ nhiệm chi). ``read`` = các ô máy đọc (số tiền, mã giao dịch, ngày, người nhận,
--   số tài khoản) + ``unsure`` = ô máy đọc mà mã không thấy nguyên văn trên chữ ⇒ "cần xem lại". ``payout_id`` = lệnh chi (cả lệnh chi nội bộ lẫn chi trả
--   thu hộ — cùng bảng ``acct.payouts``) chứng từ thuộc về: máy GHÉP (``matched`` — chưa ai xác nhận), kế toán xác nhận đã chuyển kèm chứng từ
--   (``confirmed``); chưa ghép được (``unmatched``) nằm chờ người chọn lệnh chi; nhầm tệp ⇒ ``dropped``. Chứng từ KHÔNG ghi sổ: sổ cái chỉ ghi khi người
--   xác nhận lệnh chi (``acct.confirm_payout`` / ``confirm_remittance``).
-- * Một tệp (theo mã băm) chỉ sống một dòng — tải lại trỏ về dòng cũ. Một lệnh chi nhiều nhất MỘT chứng từ đang chờ xác nhận (``matched``).
-- * ``acct.payout`` thành loại hồ sơ của lõi (ADR 0270): lệnh trên lệnh chi mang khoá hồ sơ, có trang riêng; ai thấy dòng ``acct.payouts`` (RLS) thấy hồ sơ.
-- Chỉ thêm — bản cũ không đọc / ghi bảng mới ⇒ chạy cùng lúc được (rolling).

CREATE TABLE acct.transfer_slips (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    file_id uuid NOT NULL,
    filename text NOT NULL,
    sha256 text NOT NULL,
    source text NOT NULL,
    read jsonb DEFAULT '{}'::jsonb NOT NULL,
    unsure text[] DEFAULT '{}'::text[] NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    status text DEFAULT 'unmatched'::text NOT NULL,
    payout_id uuid,
    uploaded_by uuid DEFAULT core.me(),
    uploaded_at timestamp with time zone DEFAULT now() NOT NULL,
    decided_by uuid,
    decided_at timestamp with time zone,
    PRIMARY KEY (id),
    UNIQUE (tenant_id, id),
    CONSTRAINT transfer_slips_filename_check CHECK (btrim(filename) <> ''),
    CONSTRAINT transfer_slips_sha256_check CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT transfer_slips_source_check CHECK (source IN ('model', 'none')),
    CONSTRAINT transfer_slips_status_check CHECK (status IN ('unmatched', 'matched', 'confirmed', 'dropped')),
    CONSTRAINT transfer_slips_payout_check CHECK ((status IN ('matched', 'confirmed')) = (payout_id IS NOT NULL)),
    CONSTRAINT transfer_slips_decided_check CHECK ((status IN ('confirmed', 'dropped')) = (decided_at IS NOT NULL)),
    FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, file_id) REFERENCES core.files(tenant_id, id),
    FOREIGN KEY (tenant_id, payout_id) REFERENCES acct.payouts(tenant_id, id),
    FOREIGN KEY (uploaded_by) REFERENCES core.users(id),
    FOREIGN KEY (decided_by) REFERENCES core.users(id)
);
COMMENT ON TABLE acct.transfer_slips IS 'resource=acct';
CREATE UNIQUE INDEX ux_transfer_slips_live_file ON acct.transfer_slips (tenant_id, sha256) WHERE status <> 'dropped';
CREATE UNIQUE INDEX ux_transfer_slips_one_pending ON acct.transfer_slips (tenant_id, payout_id) WHERE status = 'matched';
CREATE INDEX ix_transfer_slips_payout ON acct.transfer_slips (tenant_id, payout_id) WHERE payout_id IS NOT NULL;
CREATE INDEX ix_transfer_slips_status ON acct.transfer_slips (tenant_id, status, uploaded_at DESC);
CALL core.secure_table('acct.transfer_slips', 'acct', 'uploaded_by');
GRANT SELECT, INSERT, UPDATE ON TABLE acct.transfer_slips TO barista_app;

CREATE FUNCTION acct.subject_visible_payout(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM acct.payouts p WHERE p.id = $1) $_$;
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('acct.payout', 'acct.subject_visible_payout', 'finance');
