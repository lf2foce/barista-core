-- module: timekeeping
-- HỢP ĐỒNG PHỤC HỒI (ADR 0272): chính sách của từng trigger bắn lúc INSERT khi một công ty được nạp nguyên văn vào bản cài khác, và hàm kiểm trạng thái cuối
-- của schema. Khuôn + ý nghĩa: ``barista/tenant_move.py``. Chỉ thêm chú thích / hàm chỉ đọc — không đổi bảng, không cần dừng dịch vụ.
-- Sửa một trigger hoặc thân hàm của nó ⇒ dấu ``fp`` lệch ⇒ công cụ chuyển dừng: đánh giá lại rồi khai lại ở migration mới (``python -m barista.tenant_move triggers``).

COMMENT ON TRIGGER close_lines_guard ON timekeeping.close_lines IS 'restore: skip state check=timekeeping.close_lines_match_their_close fp=38c72f5a7950 — dòng bảng công mang đúng người chốt của lần chốt và không ai tự chốt cho mình — bất biến kiểm ở trạng thái cuối; chưa có xác nhận lúc tạo là luật lúc ghi';
COMMENT ON TRIGGER enrolments_self ON timekeeping.enrolments IS 'restore: skip state check=timekeeping.enrolments_not_self_assigned fp=68984e0b2c1a — không tự gán cách chấm công cho mình — bất biến trên chính dòng, kiểm ở trạng thái cuối';
COMMENT ON TRIGGER leave_ledger_self ON timekeeping.leave_ledger IS 'restore: skip state check=timekeeping.leave_not_self_granted fp=101ba14e1776 — không tự cấp / điều chỉnh phép cho mình — bất biến trên chính dòng, kiểm ở trạng thái cuối';
COMMENT ON TRIGGER leave_requests_guard ON timekeeping.leave_requests IS 'restore: skip state check=timekeeping.leave_requests_approved_by_others fp=633026df0a41 — đơn đã duyệt phải có người duyệt khác người xin — bất biến kiểm ở trạng thái cuối; tháng đã chốt tại lúc ghi là luật lúc ghi';
COMMENT ON TRIGGER overtime_requests_guard ON timekeeping.overtime_requests IS 'restore: skip state check=timekeeping.overtime_requests_approved_by_others fp=7b8c4d3b152d — đơn đã duyệt phải có người duyệt khác người xin — bất biến kiểm ở trạng thái cuối; tháng đã chốt tại lúc ghi là luật lúc ghi';
COMMENT ON TRIGGER punch_reviews_guard ON timekeeping.punch_reviews IS 'restore: skip state check=timekeeping.punches_not_self_reviewed fp=a4414d512059 — không tự xét giờ chấm của mình — bất biến kiểm ở trạng thái cuối; tháng đã chốt tại lúc ghi là luật lúc ghi';
COMMENT ON TRIGGER punches_guard ON timekeeping.punches IS 'restore: skip state check=timekeeping.punches_entered_by_the_right_person fp=e86337e1fc08 — nhập hộ không cho chính mình, giờ bổ sung không tự duyệt, chấm trên app là của chính người chấm — bất biến trên chính dòng, kiểm ở trạng thái cuối; tháng đã chốt tại lúc ghi là luật lúc ghi';

CREATE FUNCTION timekeeping.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog'
    AS $$
    SELECT 'timekeeping.close_lines_match_their_close'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT l.id::text AS ref FROM timekeeping.close_lines l LEFT JOIN timekeeping.closes c ON c.tenant_id = l.tenant_id AND c.id = l.close_id
        WHERE l.tenant_id = p_tenant AND (c.closed_by IS DISTINCT FROM l.closed_by OR (l.user_id IS NOT NULL AND l.user_id = c.closed_by))
    ) v
    UNION ALL
    SELECT 'timekeeping.enrolments_not_self_assigned'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT e.id::text AS ref FROM timekeeping.enrolments e WHERE e.tenant_id = p_tenant AND e.user_id = e.created_by
    ) v
    UNION ALL
    SELECT 'timekeeping.leave_not_self_granted'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT g.id::text AS ref FROM timekeeping.leave_ledger g WHERE g.tenant_id = p_tenant AND g.kind IN ('grant', 'adjust') AND g.user_id = g.created_by
    ) v
    UNION ALL
    SELECT 'timekeeping.leave_requests_approved_by_others'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT r.id::text AS ref FROM timekeeping.leave_requests r
        WHERE r.tenant_id = p_tenant AND r.status = 'approved' AND (r.user_id = ANY (r.approved_by) OR cardinality(r.approved_by) = 0)
    ) v
    UNION ALL
    SELECT 'timekeeping.overtime_requests_approved_by_others'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT r.id::text AS ref FROM timekeeping.overtime_requests r
        WHERE r.tenant_id = p_tenant AND r.status = 'approved' AND (r.user_id = ANY (r.approved_by) OR cardinality(r.approved_by) = 0)
    ) v
    UNION ALL
    SELECT 'timekeeping.punches_not_self_reviewed'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT v.id::text AS ref FROM timekeeping.punch_reviews v JOIN timekeeping.punches p ON p.tenant_id = v.tenant_id AND p.id = v.punch_id
        WHERE v.tenant_id = p_tenant AND p.user_id IS NOT NULL AND p.user_id = v.reviewed_by
    ) v
    UNION ALL
    SELECT 'timekeeping.punches_entered_by_the_right_person'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT p.id::text AS ref FROM timekeeping.punches p WHERE p.tenant_id = p_tenant AND (
            (p.method = 'import' AND p.user_id = p.created_by) OR (p.method = 'correction' AND p.user_id IS NOT NULL AND p.user_id = ANY (p.approved_by))
            OR (p.method = 'web' AND p.user_id IS DISTINCT FROM p.created_by))
    ) v
$$;
COMMENT ON FUNCTION timekeeping.restore_check(uuid) IS 'Kiểm trạng thái cuối của schema cho MỘT công ty — chỉ đọc; một dòng mỗi phép kiểm (ADR 0272)';
