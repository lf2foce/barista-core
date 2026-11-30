-- module: schedule
-- HỢP ĐỒNG PHỤC HỒI (ADR 0272): chính sách của từng trigger bắn lúc INSERT khi một công ty được nạp nguyên văn vào bản cài khác, và hàm kiểm trạng thái cuối
-- của schema. Khuôn + ý nghĩa: ``barista/tenant_move.py``. Chỉ thêm chú thích / hàm chỉ đọc — không đổi bảng, không cần dừng dịch vụ.
-- Sửa một trigger hoặc thân hàm của nó ⇒ dấu ``fp`` lệch ⇒ công cụ chuyển dừng: đánh giá lại rồi khai lại ở migration mới (``python -m barista.tenant_move triggers``).

COMMENT ON TRIGGER fill_booking ON schedule.bookings IS 'restore: skip stored fp=144c1abf8c1b — điền khoảng giờ / đội / tên nguồn lực từ sự kiện + nguồn lực lúc đặt; giá trị đã nằm trong dòng (lúc nạp hai bảng kia có thể chưa vào)';
COMMENT ON TRIGGER guard_slots ON schedule.bookings IS 'restore: skip state check=schedule.bookings_within_slots fp=7798d897a1ef — nguồn lực dùng chung không vượt số lượt trong một khoảng giờ; lúc nạp kiểm từng dòng theo thứ tự bất kỳ không có nghĩa nên kiểm ở trạng thái cuối';

CREATE FUNCTION schedule.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog'
    AS $$
    SELECT 'schedule.bookings_within_slots'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT b.id::text AS ref FROM schedule.bookings b JOIN schedule.resources r ON r.tenant_id = b.tenant_id AND r.id = b.resource_id
        WHERE b.tenant_id = p_tenant AND b.active AND b.shared AND schedule.load_of(b.tenant_id, b.resource_id, b.during, NULL, b.id) + 1 > coalesce(r.slots, 1)
    ) v
$$;
COMMENT ON FUNCTION schedule.restore_check(uuid) IS 'Kiểm trạng thái cuối của schema cho MỘT công ty — chỉ đọc; một dòng mỗi phép kiểm (ADR 0272)';
