-- module: parties
-- TÀI KHOẢN NHẬN TIỀN của một cá nhân / tổ chức (ADR 0280 "còn mở" mục 1). Trước đây tài khoản người nhận chỉ là chữ tự do gõ lại trên TỪNG đề nghị chi
-- (``acct.payouts.recipient_instruction``); nay ghi MỘT lần ở hồ sơ người đó, đề nghị chi để trống ô "Tài khoản nhận" thì chụp tài khoản này lên lệnh chi.
-- * Mỗi người MỘT tài khoản nhận hiện hành (ghi lại là thay, như địa chỉ theo loại); người đã gộp đọc tài khoản ghi sau cùng của cả cụm.
-- * Tài nguyên quyền RIÊNG ``parties.bank`` (không gộp ``parties.identity``): kế toán ghi / dùng tài khoản để chi mà không thấy số CCCD; mặc định quản trị +
--   kế toán quản lý, giám đốc xem (phạm vi cả công ty). Số tài khoản không chép vào nhật ký thao tác.
-- * ``account_no`` chỉ gồm chữ số (đã bỏ khoảng trắng / gạch) để so với số tài khoản máy đọc trên uỷ nhiệm chi.
-- Chỉ thêm — bản cũ không đọc / ghi bảng mới ⇒ chạy cùng lúc được (rolling).

CREATE TABLE parties.bank_accounts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    party_id uuid NOT NULL,
    bank text NOT NULL,
    account_no text NOT NULL,
    holder text NOT NULL,
    source text DEFAULT ''::text NOT NULL,
    recorded_by uuid,
    at timestamp with time zone DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (tenant_id, party_id),
    CONSTRAINT bank_accounts_bank_check CHECK (btrim(bank) <> ''),
    CONSTRAINT bank_accounts_account_no_check CHECK (account_no ~ '^[0-9]{6,20}$'),
    CONSTRAINT bank_accounts_holder_check CHECK (btrim(holder) <> ''),
    FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, party_id) REFERENCES parties.parties(tenant_id, id),
    FOREIGN KEY (recorded_by) REFERENCES core.users(id)
);
COMMENT ON COLUMN parties.bank_accounts.account_no IS 'Dữ liệu nhạy cảm: không chép vào nhật ký thao tác (ô khai audit=False), không đưa vào payload sự kiện';
CALL core.secure_table('parties.bank_accounts', 'parties.bank');
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE parties.bank_accounts TO barista_app;
