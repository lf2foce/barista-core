-- module: pay
-- HỢP ĐỒNG PHỤC HỒI (ADR 0272): chính sách của từng trigger bắn lúc INSERT khi một công ty được nạp nguyên văn vào bản cài khác, và hàm kiểm trạng thái cuối
-- của schema. Khuôn + ý nghĩa: ``barista/tenant_move.py``. Chỉ thêm chú thích / hàm chỉ đọc — không đổi bảng, không cần dừng dịch vụ.
-- Sửa một trigger hoặc thân hàm của nó ⇒ dấu ``fp`` lệch ⇒ công cụ chuyển dừng: đánh giá lại rồi khai lại ở migration mới (``python -m barista.tenant_move triggers``).

COMMENT ON TRIGGER slip_entries_guard ON pay.slip_entries IS 'restore: skip rule fp=9d4db63b4a17 — chặn thêm dòng khi kỳ lương KHÔNG còn nháp tại lúc ghi; dòng của kỳ đã chốt là trạng thái hợp lệ';
COMMENT ON TRIGGER slip_lines_guard ON pay.slip_lines IS 'restore: skip rule fp=aae8a0848949 — chặn thêm dòng khi kỳ lương KHÔNG còn nháp tại lúc ghi; dòng của kỳ đã chốt là trạng thái hợp lệ';
COMMENT ON TRIGGER slips_guard ON pay.slips IS 'restore: skip state check=pay.slips_kind_matches_run fp=00c86e68423c — chặn thêm phiếu khi kỳ không còn nháp (luật lúc ghi) VÀ giữ loại kỳ của phiếu = loại kỳ — phần sau kiểm ở trạng thái cuối';
COMMENT ON TRIGGER work_entries_self ON pay.work_entries IS 'restore: skip rule fp=b4cfab00c285 — không tự ghi / tự duyệt khoản lương cho mình — điều kiện chỉ đọc các cột của chính dòng, dòng chép nguyên văn';

CREATE FUNCTION pay.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog'
    AS $$
    SELECT 'pay.slips_kind_matches_run'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT s.id::text AS ref FROM pay.slips s LEFT JOIN pay.runs x ON x.tenant_id = s.tenant_id AND x.id = s.run_id
        WHERE s.tenant_id = p_tenant AND s.run_kind IS DISTINCT FROM x.kind
    ) v
$$;
COMMENT ON FUNCTION pay.restore_check(uuid) IS 'Kiểm trạng thái cuối của schema cho MỘT công ty — chỉ đọc; một dòng mỗi phép kiểm (ADR 0272)';
