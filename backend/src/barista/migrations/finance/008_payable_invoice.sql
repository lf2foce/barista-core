-- module: acct
-- Một khoản phải trả chỉ có một hoá đơn đang hiệu lực. Tra cứu số dư theo khoản không quét toàn bộ sổ chi phí.
CREATE UNIQUE INDEX uq_bills_active_payable ON acct.bills (tenant_id, payable_id)
    WHERE payable_id IS NOT NULL AND cancelled_on IS NULL;
