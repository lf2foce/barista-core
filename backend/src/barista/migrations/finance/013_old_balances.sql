-- module: acct
-- SO VỚI PHẦN MỀM CŨ (31/12/2026): bảng cân đối tài khoản xuất từ phần mềm kế toán đang dùng, thả vào để so với sổ của Barista trước ngày chạy thật.
-- Chỉ để so: không bút toán nào sinh ra từ bảng này. Mỗi (pháp nhân, ngày) một bảng, thả lại thì thay cả bảng.
-- Chỉ thêm — bản cũ không đọc / ghi bảng mới ⇒ chạy cùng lúc được (rolling).
CREATE TABLE acct.old_balances (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    entity_id uuid NOT NULL,
    as_of date NOT NULL,
    account text NOT NULL,
    name text DEFAULT ''::text NOT NULL,
    debit_vnd bigint DEFAULT 0 NOT NULL,
    credit_vnd bigint DEFAULT 0 NOT NULL,
    created_by uuid DEFAULT core.me(),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (tenant_id, entity_id, as_of, account),
    CONSTRAINT old_balances_account_check CHECK (account ~ '^[0-9]{3,12}$'),
    FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id),
    FOREIGN KEY (created_by) REFERENCES core.users(id)
);
CALL core.secure_table('acct.old_balances', 'acct');
GRANT SELECT, INSERT, DELETE ON TABLE acct.old_balances TO barista_app;
