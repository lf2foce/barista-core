-- module: acct
-- Phiếu kế toán là loại HỒ SƠ của lõi (ADR 0270): lệnh ghi và đảo mang khoá của bút toán phiếu; ai thấy dòng ``ledger.journals`` (RLS) thấy hồ sơ.
CREATE FUNCTION acct.subject_visible_voucher(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM ledger.journals j WHERE j.id = $1 AND j.source = 'acct.voucher') $_$;
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('acct.voucher', 'acct.subject_visible_voucher', 'finance');
