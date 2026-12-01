-- module: acct
-- HỢP ĐỒNG PHỤC HỒI (ADR 0272): chính sách của từng trigger bắn lúc INSERT khi một công ty được nạp nguyên văn vào bản cài khác, và hàm kiểm trạng thái cuối
-- của schema. Khuôn + ý nghĩa: ``barista/tenant_move.py``. Chỉ thêm chú thích / hàm chỉ đọc — không đổi bảng, không cần dừng dịch vụ.
-- Sửa một trigger hoặc thân hàm của nó ⇒ dấu ``fp`` lệch ⇒ công cụ chuyển dừng: đánh giá lại rồi khai lại ở migration mới (``python -m barista.tenant_move triggers``).

COMMENT ON TRIGGER offset_party ON acct.advance_offsets IS 'restore: skip state check=acct.offsets_same_party fp=fe545fb581b6 — cấn ứng phải cùng người nhận + pháp nhân và đúng loại hai đầu; lúc nạp bảng nghĩa vụ có thể chưa vào nên kiểm ở trạng thái cuối';
COMMENT ON TRIGGER t_bank_accounts_entity ON acct.bank_accounts IS 'restore: skip stored fp=9ad0f5611bbe — chỉ điền pháp nhân mặc định khi dòng chưa có; dòng đã lưu mang sẵn pháp nhân';
COMMENT ON TRIGGER t_bank_lines_entity ON acct.bank_lines IS 'restore: skip stored fp=46a024ce49b8 — chỉ điền pháp nhân mặc định khi dòng chưa có; dòng đã lưu mang sẵn pháp nhân';
COMMENT ON TRIGGER payment_reversal_cap ON acct.corrections IS 'restore: skip state check=acct.reversals_within_payment fp=be24e79ffb33 — tổng đảo không vượt số của phiếu thu; lúc nạp phiếu thu có thể chưa vào nên kiểm ở trạng thái cuối';
COMMENT ON TRIGGER t_payments_entity ON acct.payments IS 'restore: skip stored fp=c14b71d122f9 — chỉ điền pháp nhân mặc định khi dòng chưa có; dòng đã lưu mang sẵn pháp nhân';
COMMENT ON TRIGGER allocation_party ON acct.payout_allocations IS 'restore: skip state check=acct.allocations_same_party fp=8fb8b5b4eb1c — phân bổ lệnh chi phải cùng người nhận + pháp nhân với nghĩa vụ; lúc nạp hai bảng kia có thể chưa vào nên kiểm ở trạng thái cuối';
COMMENT ON TRIGGER t_payouts_entity ON acct.payouts IS 'restore: skip stored fp=4dac38d11760 — chỉ điền pháp nhân mặc định khi dòng chưa có; dòng đã lưu mang sẵn pháp nhân';
COMMENT ON TRIGGER t_receivable_issued_facts ON acct.receivables IS 'restore: skip stored fp=40b2b12cca4d — lúc thêm đặt số lúc lập = số được chèn; khoản đã có giấy báo có mang số lúc lập KHÁC số hiện tại — chạy lại sẽ ghi đè số lúc lập';
COMMENT ON TRIGGER t_receivables_entity ON acct.receivables IS 'restore: skip stored fp=fea8a384ec7a — chỉ điền pháp nhân mặc định khi dòng chưa có; dòng đã lưu mang sẵn pháp nhân';

-- Định nghĩa "lệch tiền" — MỘT nguồn: vòng quét kiểm bất biến tiền + Sức khoẻ dữ liệu (modules/acct/integrity.py) và acct.restore_check cùng đọc hai hàm này.
-- Hàm SQL thường (không SECURITY DEFINER, không SET) ⇒ chạy bằng quyền + RLS của người gọi và được planner trải vào câu ngoài.
-- Phiếu thu đã đảo (acct.corrections có payment_id) trừ khỏi số đã thu / đã phân bổ; giấy báo có cộng đúng bằng credited_vnd, điều chỉnh tăng cộng đúng bằng
-- debited_vnd. Mỗi bảng con gộp MỘT lần rồi nối.
CREATE FUNCTION acct.receivables_off_receipts() RETURNS SETOF acct.receivables
    LANGUAGE sql STABLE
    AS $$
    SELECT r.* FROM acct.receivables r
    LEFT JOIN (SELECT p.receivable_id AS id, sum(p.amount_vnd) - coalesce(sum(x.reversed_vnd), 0) AS net_vnd
               FROM acct.payments p LEFT JOIN (SELECT payment_id, sum(amount_vnd) AS reversed_vnd FROM acct.corrections WHERE payment_id IS NOT NULL GROUP BY payment_id) x
                 ON x.payment_id = p.id
               WHERE p.receivable_id IS NOT NULL GROUP BY p.receivable_id) pay ON pay.id = r.id
    LEFT JOIN (SELECT receivable_id AS id, sum(amount_vnd) FILTER (WHERE kind = 'receivable_credit') AS credited_vnd,
                      sum(amount_vnd) FILTER (WHERE kind = 'receivable_debit') AS debited_vnd
               FROM acct.corrections WHERE kind IN ('receivable_credit', 'receivable_debit') GROUP BY receivable_id) cr ON cr.id = r.id
    WHERE r.paid_vnd <> coalesce(pay.net_vnd, 0) OR r.credited_vnd <> coalesce(cr.credited_vnd, 0) OR r.debited_vnd <> coalesce(cr.debited_vnd, 0)
       OR r.paid_vnd > r.amount_vnd OR (r.status = 'paid' AND r.paid_vnd <> r.amount_vnd)
       OR (r.status = 'partial' AND NOT r.paid_vnd BETWEEN 1 AND r.amount_vnd - 1) OR (r.status = 'open' AND r.paid_vnd <> 0)
$$;
COMMENT ON FUNCTION acct.receivables_off_receipts() IS 'Khoản phải thu lệch với phiếu thu / giấy báo có (lỗi phần mềm) — định nghĩa duy nhất của "lệch tiền" phía phải thu';

CREATE FUNCTION acct.bank_lines_off_receipts() RETURNS SETOF acct.bank_lines
    LANGUAGE sql STABLE
    AS $$
    SELECT l.* FROM acct.bank_lines l
    LEFT JOIN (SELECT p.line_id AS id, sum(p.amount_vnd) - coalesce(sum(x.reversed_vnd), 0) AS net_vnd
               FROM acct.payments p LEFT JOIN (SELECT payment_id, sum(amount_vnd) AS reversed_vnd FROM acct.corrections WHERE payment_id IS NOT NULL GROUP BY payment_id) x
                 ON x.payment_id = p.id
               WHERE p.line_id IS NOT NULL GROUP BY p.line_id) pay ON pay.id = l.id
    LEFT JOIN (SELECT line_id AS id, sum(amount_vnd) AS v FROM acct.recovery_receipts GROUP BY line_id) rec ON rec.id = l.id
    LEFT JOIN (SELECT line_id AS id, sum(amount_vnd) AS v FROM acct.placement_receipts GROUP BY line_id) plc ON plc.id = l.id
    LEFT JOIN (SELECT line_id AS id, sum(amount_vnd) AS v FROM acct.line_deductions GROUP BY line_id) ded ON ded.id = l.id
    WHERE l.direction = 'in' AND (l.allocated_vnd > l.amount_vnd + l.deducted_vnd OR l.deducted_vnd <> coalesce(ded.v, 0)
       OR l.allocated_vnd <> coalesce(pay.net_vnd, 0) + coalesce(rec.v, 0) + coalesce(plc.v, 0))
$$;
COMMENT ON FUNCTION acct.bank_lines_off_receipts() IS 'Dòng tiền về lệch với phiếu thu / thu hồi / tiền đặt / khấu trừ (lỗi phần mềm) — định nghĩa duy nhất của "lệch tiền" phía sao kê';

CREATE FUNCTION acct.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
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
        WHERE o.tenant_id = p_tenant AND (p.id IS NULL OR a.id IS NULL OR p.kind <> 'payable' OR a.kind <> 'advance' OR p.party_id <> a.party_id OR p.entity_id <> a.entity_id)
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
COMMENT ON FUNCTION acct.restore_check(uuid) IS 'Kiểm trạng thái cuối của schema cho MỘT công ty — chỉ đọc; một dòng mỗi phép kiểm (ADR 0272)';
