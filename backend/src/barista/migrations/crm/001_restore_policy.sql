-- module: crm, parties — lý do: trigger trên crm.customers gọi hàm của Danh mục (parties.ensure_for_customer) do gói này tạo từ bản gốc
-- HỢP ĐỒNG PHỤC HỒI (ADR 0272): chính sách của từng trigger bắn lúc INSERT khi một công ty được nạp nguyên văn vào bản cài khác, và hàm kiểm trạng thái cuối
-- của schema. Khuôn + ý nghĩa: ``barista/tenant_move.py``. Chỉ thêm chú thích / hàm chỉ đọc — không đổi bảng, không cần dừng dịch vụ.
-- Sửa một trigger hoặc thân hàm của nó ⇒ dấu ``fp`` lệch ⇒ công cụ chuyển dừng: đánh giá lại rồi khai lại ở migration mới (``python -m barista.tenant_move triggers``).

COMMENT ON TRIGGER customer_has_party ON crm.customers IS 'restore: skip copied check=crm.customers_have_party fp=fc860d30215e — tạo / nối định danh ở parties.parties + parties.identifiers (được chép nguyên văn) và điền party_id đã nằm trong dòng; chạy lại sẽ tạo định danh trùng';
COMMENT ON TRIGGER t_pipeline_follows_phase ON crm.leads IS 'restore: skip stored fp=0ba1b2301ec1 — lúc thêm chỉ điền bước quy trình khi dòng chưa có; giá trị đã nằm trong dòng';

CREATE FUNCTION crm.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog'
    AS $$
    SELECT 'crm.customers_have_party'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT c.id::text AS ref FROM crm.customers c WHERE c.tenant_id = p_tenant AND c.party_id IS NULL
    ) v
$$;
COMMENT ON FUNCTION crm.restore_check(uuid) IS 'Kiểm trạng thái cuối của schema cho MỘT công ty — chỉ đọc; một dòng mỗi phép kiểm (ADR 0272)';
