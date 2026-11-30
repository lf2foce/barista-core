-- module: parties, core — lý do: trigger party_for_member do gói này gắn trên core.memberships (mỗi thành viên có một định danh ở Danh mục)
-- HỢP ĐỒNG PHỤC HỒI (ADR 0272): chính sách của từng trigger bắn lúc INSERT khi một công ty được nạp nguyên văn vào bản cài khác, và hàm kiểm trạng thái cuối
-- của schema. Khuôn + ý nghĩa: ``barista/tenant_move.py``. Chỉ thêm chú thích / hàm chỉ đọc — không đổi bảng, không cần dừng dịch vụ.
-- Sửa một trigger hoặc thân hàm của nó ⇒ dấu ``fp`` lệch ⇒ công cụ chuyển dừng: đánh giá lại rồi khai lại ở migration mới (``python -m barista.tenant_move triggers``).

COMMENT ON TRIGGER party_for_member ON core.memberships IS 'restore: skip copied check=parties.members_have_party fp=398f4df31d4e — tạo định danh của thành viên ở parties.parties (được chép nguyên văn); tên lấy từ core.users là bảng dùng chung được chép kèm';

CREATE FUNCTION parties.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog'
    AS $$
    SELECT 'parties.members_have_party'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT m.user_id::text AS ref FROM core.memberships m WHERE m.tenant_id = p_tenant
          AND NOT EXISTS (SELECT 1 FROM parties.parties p WHERE p.tenant_id = m.tenant_id AND p.user_id = m.user_id)
    ) v
$$;
COMMENT ON FUNCTION parties.restore_check(uuid) IS 'Kiểm trạng thái cuối của schema cho MỘT công ty — chỉ đọc; một dòng mỗi phép kiểm (ADR 0272)';
