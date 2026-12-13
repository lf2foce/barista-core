-- module: acct
-- ADR 0290. Same owner and entity for both kinds, exact source for recovery.
CREATE OR REPLACE FUNCTION acct.check_offset_party() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE p acct.payables; a acct.payables; BEGIN
 SELECT * INTO p FROM acct.payables WHERE tenant_id=NEW.tenant_id AND id=NEW.payable_id;
 SELECT * INTO a FROM acct.payables WHERE tenant_id=NEW.tenant_id AND id=NEW.advance_id;
 IF p.id IS NULL OR a.id IS NULL OR p.kind<>'payable' OR a.kind NOT IN ('advance','recovery') OR (a.kind='recovery' AND a.source IS DISTINCT FROM p.source) OR p.party_id IS DISTINCT FROM a.party_id OR p.entity_id<>a.entity_id
 THEN RAISE EXCEPTION 'Cấn ứng hoặc thu hồi khác người nhận/pháp nhân hoặc sai loại'; END IF;
 RETURN NEW;
END $$;
COMMENT ON TRIGGER offset_party ON acct.advance_offsets IS 'restore: skip state check=acct.offsets_same_party fp=20f7350de544 — cùng người và pháp nhân, thu hồi cùng nguồn. Kiểm lại sau phục hồi';

CREATE OR REPLACE FUNCTION acct.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog'
    AS $$
    SELECT 'acct.receivables_match_receipts'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT r.code AS ref FROM acct.receivables_off_receipts() r WHERE r.tenant_id = p_tenant
    ) v
    UNION ALL
    SELECT 'acct.bank_lines_match_receipts'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT l.id::text AS ref FROM acct.bank_lines_off_receipts() l WHERE l.tenant_id = p_tenant
    ) v
    UNION ALL
    SELECT 'acct.offsets_same_party'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT o.id::text AS ref FROM acct.advance_offsets o
        LEFT JOIN acct.payables p ON p.tenant_id = o.tenant_id AND p.id = o.payable_id LEFT JOIN acct.payables a ON a.tenant_id = o.tenant_id AND a.id = o.advance_id
        WHERE o.tenant_id = p_tenant AND (p.id IS NULL OR a.id IS NULL OR p.kind <> 'payable' OR a.kind NOT IN ('advance','recovery') OR (a.kind='recovery' AND a.source IS DISTINCT FROM p.source) OR p.party_id IS DISTINCT FROM a.party_id OR p.entity_id <> a.entity_id)
    ) v
    UNION ALL
    SELECT 'acct.allocations_same_party'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT al.id::text AS ref FROM acct.payout_allocations al
        LEFT JOIN acct.payables p ON p.tenant_id = al.tenant_id AND p.id = al.payable_id LEFT JOIN acct.payouts x ON x.tenant_id = al.tenant_id AND x.id = al.payout_id
        WHERE al.tenant_id = p_tenant AND (p.id IS NULL OR x.id IS NULL OR x.kind <> 'payout' OR p.party_id IS DISTINCT FROM x.party_id OR p.entity_id IS DISTINCT FROM x.entity_id)
    ) v
    UNION ALL
    SELECT 'acct.reversals_within_payment'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT c.payment_id::text AS ref FROM acct.corrections c LEFT JOIN acct.payments p ON p.id = c.payment_id
        WHERE c.tenant_id = p_tenant AND c.payment_id IS NOT NULL GROUP BY c.payment_id, p.amount_vnd HAVING p.amount_vnd IS NULL OR sum(c.amount_vnd) > p.amount_vnd
    ) v
$$;
