-- module: pay
-- HỢP ĐỒNG PHỤC HỒI (ADR 0272): chính sách của từng trigger bắn lúc INSERT khi một công ty được nạp nguyên văn vào bản cài khác, và hàm kiểm trạng thái cuối
-- của schema. Khuôn + ý nghĩa: ``barista/tenant_move.py``. Chỉ thêm chú thích / hàm chỉ đọc — không đổi bảng, không cần dừng dịch vụ.
-- Sửa một trigger hoặc thân hàm của nó ⇒ dấu ``fp`` lệch ⇒ công cụ chuyển dừng: đánh giá lại rồi khai lại ở migration mới (``python -m barista.tenant_move triggers``).

COMMENT ON TRIGGER slip_entries_guard ON pay.slip_entries IS 'restore: skip state check=pay.shadow_runs_hold_no_entries fp=9d4db63b4a17 — thêm dòng chỉ khi kỳ còn nháp là luật lúc ghi; kỳ chạy bóng không giữ dòng công là bất biến kiểm ở trạng thái cuối';
COMMENT ON TRIGGER slip_lines_guard ON pay.slip_lines IS 'restore: skip rule fp=aae8a0848949 — chặn thêm dòng khi kỳ lương KHÔNG còn nháp tại lúc ghi; dòng của kỳ đã chốt là trạng thái hợp lệ';
COMMENT ON TRIGGER slips_guard ON pay.slips IS 'restore: skip state check=pay.slips_kind_matches_run fp=00c86e68423c — chặn thêm phiếu khi kỳ không còn nháp (luật lúc ghi) VÀ giữ loại kỳ của phiếu = loại kỳ — phần sau kiểm ở trạng thái cuối';
COMMENT ON TRIGGER work_entries_self ON pay.work_entries IS 'restore: skip state check=pay.work_entries_not_self_dealt fp=b4cfab00c285 — không tự ghi / tự duyệt khoản lương cho mình, khoản nhập tay phải có người duyệt — bất biến trên chính dòng, kiểm ở trạng thái cuối';

CREATE FUNCTION pay.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog'
    AS $$
    SELECT 'pay.slips_kind_matches_run'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT s.id::text AS ref FROM pay.slips s LEFT JOIN pay.runs x ON x.tenant_id = s.tenant_id AND x.id = s.run_id
        WHERE s.tenant_id = p_tenant AND s.run_kind IS DISTINCT FROM x.kind
    ) v
    UNION ALL
    SELECT 'pay.shadow_runs_hold_no_entries'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT e.id::text AS ref FROM pay.slip_entries e JOIN pay.slips s ON s.tenant_id = e.tenant_id AND s.id = e.slip_id
        JOIN pay.runs x ON x.tenant_id = s.tenant_id AND x.id = s.run_id WHERE e.tenant_id = p_tenant AND x.kind = 'shadow'
    ) v
    UNION ALL
    SELECT 'pay.work_entries_not_self_dealt'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT w.id::text AS ref FROM pay.work_entries w WHERE w.tenant_id = p_tenant AND (
            (w.source IN ('pay.import', 'pay.manual') AND w.user_id IS NOT NULL AND (w.user_id = w.created_by OR w.user_id = ANY (w.approved_by)))
            OR (w.source = 'pay.manual' AND cardinality(w.approved_by) = 0))
    ) v
$$;
COMMENT ON FUNCTION pay.restore_check(uuid) IS 'Kiểm trạng thái cuối của schema cho MỘT công ty — chỉ đọc; một dòng mỗi phép kiểm (ADR 0272)';
