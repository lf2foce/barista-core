-- module: core, ledger, flow — lý do: một hợp đồng phục hồi cho các module nền của gói; mỗi câu chỉ chạm trigger / hàm của đúng schema nêu trong câu
-- HỢP ĐỒNG PHỤC HỒI (ADR 0272): chính sách của từng trigger bắn lúc INSERT khi một công ty được nạp nguyên văn vào bản cài khác, và hàm kiểm trạng thái cuối
-- của schema. Khuôn + ý nghĩa: ``barista/tenant_move.py``. Chỉ thêm chú thích / hàm chỉ đọc — không đổi bảng, không cần dừng dịch vụ.
-- Sửa một trigger hoặc thân hàm của nó ⇒ dấu ``fp`` lệch ⇒ công cụ chuyển dừng: đánh giá lại rồi khai lại ở migration mới (``python -m barista.tenant_move triggers``).

COMMENT ON TRIGGER approvals_immutable ON core.approvals IS 'restore: skip rule fp=ceae6e3b5527 — lúc TẠO phiếu không được mang sẵn quyết định là luật lúc ghi; phiếu lịch sử đã có quyết định là trạng thái hợp lệ';
COMMENT ON TRIGGER grants_operator_only ON core.grants IS 'restore: skip rule fp=aabf5bb87bd1 — chặn theo NGƯỜI ghi (phiên app không cấp được quyền của nhà vận hành); dòng đã cấp là trạng thái hợp lệ';
COMMENT ON TRIGGER trg_notifications_new ON core.notifications IS 'restore: skip notify fp=795772f896d6 — chỉ pg_notify cho app đang mở; thông báo cũ không báo lại';
COMMENT ON TRIGGER team_terms_sync ON core.team_members IS 'restore: skip copied check=core.team_terms_match_members fp=7dd98b0be845 — ghi kỳ thành viên vào core.team_terms (được chép nguyên văn, kể cả kỳ đã đóng); chạy lại sẽ mở kỳ trùng tính từ hôm nay';
COMMENT ON TRIGGER team_parent_sync ON core.teams IS 'restore: skip copied check=core.teams_have_open_parent_log fp=4f77f1b7f5b3 — ghi nhật ký cấp trên vào core.team_parent_log (được chép nguyên văn); chạy lại sẽ thêm dòng trùng tính từ hôm nay';
COMMENT ON TRIGGER task_done_guard ON flow.tasks IS 'restore: skip state check=flow.tasks_closed_the_allowed_way fp=be3437c272b4 — ai được đóng / huỷ việc là luật lúc ghi; cách đóng đã lưu phải hợp lệ (tự đóng chỉ khi không có bộ kiểm, đóng ngoại lệ có người xin + người duyệt khác người xin) kiểm ở trạng thái cuối';
COMMENT ON TRIGGER t_journals_entity ON ledger.journals IS 'restore: skip stored fp=2f460a7bfdef — chỉ điền pháp nhân mặc định khi dòng chưa có; dòng đã lưu mang sẵn pháp nhân';
COMMENT ON TRIGGER t_journals_period_lock ON ledger.journals IS 'restore: skip rule fp=594518b383d4 — chặn ghi vào kỳ ĐÃ khoá tại lúc ghi; bút toán có trước lúc khoá kỳ là trạng thái hợp lệ; ngày hạch toán đã nằm trong dòng';
COMMENT ON TRIGGER t_journals_written_in ON ledger.journals IS 'restore: skip stamp fp=7b2129d51d23 — đóng dấu mã giao dịch của cụm đang ghi; mã của cụm nguồn không đi theo (xuất NULL) nên bút toán cũ ở đích không nhận thêm dòng';
COMMENT ON TRIGGER t_period_locks_guard ON ledger.period_locks IS 'restore: skip state check=ledger.period_lock_rollbacks_approved fp=a10cfc25ded7 — lùi / gỡ mốc khoá kỳ chỉ qua lệnh có duyệt: phần ai ghi là luật lúc ghi, phần mốc lùi phải mang người duyệt kiểm ở trạng thái cuối';
COMMENT ON TRIGGER t_postings_period_lock ON ledger.postings IS 'restore: skip rule fp=03fc3cd20902 — chặn thêm dòng vào kỳ ĐÃ khoá tại lúc ghi; dòng có trước lúc khoá kỳ là trạng thái hợp lệ';
COMMENT ON TRIGGER t_postings_same_entry ON ledger.postings IS 'restore: skip rule fp=7858062fc248 — chỉ nhận dòng trong đúng giao dịch tạo bút toán; lúc nạp là giao dịch khác — bút toán cân và đủ dòng do trigger ràng buộc (vẫn chạy) giữ';

CREATE FUNCTION core.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog'
    AS $$
    SELECT 'core.team_terms_match_members'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT tm.user_id::text || ':' || tm.team_id::text AS ref FROM core.team_members tm
        WHERE tm.tenant_id = p_tenant AND (SELECT count(*) FROM core.team_terms x WHERE x.tenant_id = tm.tenant_id AND x.user_id = tm.user_id AND x.team_id = tm.team_id AND x.valid_to IS NULL) <> 1
        UNION ALL
        SELECT x.id::text FROM core.team_terms x WHERE x.tenant_id = p_tenant AND x.valid_to IS NULL
          AND NOT EXISTS (SELECT 1 FROM core.team_members tm WHERE tm.tenant_id = x.tenant_id AND tm.user_id = x.user_id AND tm.team_id = x.team_id)
    ) v
    UNION ALL
    SELECT 'core.teams_have_open_parent_log'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT t.id::text AS ref FROM core.teams t WHERE t.tenant_id = p_tenant
          AND (SELECT count(*) FROM core.team_parent_log l WHERE l.tenant_id = t.tenant_id AND l.team_id = t.id AND l.valid_to IS NULL) <> 1
    ) v
$$;
COMMENT ON FUNCTION core.restore_check(uuid) IS 'Kiểm trạng thái cuối của schema cho MỘT công ty — chỉ đọc; một dòng mỗi phép kiểm (ADR 0272)';

CREATE FUNCTION ledger.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog'
    AS $$
    SELECT 'ledger.journals_balanced'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT j.id::text AS ref FROM ledger.journals j WHERE j.tenant_id = p_tenant
          AND (SELECT count(*) < 2 OR coalesce(sum(p.amount_vnd), 0) <> 0 FROM ledger.postings p WHERE p.journal_id = j.id)
    ) v
    UNION ALL
    SELECT 'ledger.period_lock_rollbacks_approved'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT l.id::text AS ref FROM (
            SELECT k.id, k.locked_through, k.approved_by, lag(k.locked_through) OVER w AS was, row_number() OVER w AS n
            FROM ledger.period_locks k WHERE k.tenant_id = p_tenant WINDOW w AS (PARTITION BY k.entity_id ORDER BY k.id)) l
        WHERE NOT (l.locked_through IS NOT NULL AND (l.n = 1 OR l.was IS NULL OR l.locked_through > l.was)) AND cardinality(l.approved_by) = 0
    ) v
$$;
COMMENT ON FUNCTION ledger.restore_check(uuid) IS 'Kiểm trạng thái cuối của schema cho MỘT công ty — chỉ đọc; một dòng mỗi phép kiểm (ADR 0272)';

CREATE FUNCTION flow.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog'
    AS $$
    SELECT 'flow.tasks_closed_the_allowed_way'::text, count(*), coalesce((array_agg(v.ref ORDER BY v.ref))[1:5], '{}'::text[]) FROM (
        SELECT t.id::text AS ref FROM flow.tasks t WHERE t.tenant_id = p_tenant AND (
            (t.status <> 'done' AND t.done_by IS NOT NULL)
            OR (t.status = 'done' AND (t.done_by IS NULL OR t.done_by NOT IN ('self', 'evidence', 'override')
                OR (t.done_by = 'self' AND t.done_check IS NOT NULL) OR (t.done_by = 'evidence' AND t.done_check IS NULL)
                OR (t.done_by = 'override' AND (t.done_check IS NULL OR t.override_asked_by IS NULL OR cardinality(t.override_by) = 0
                                                OR t.override_asked_by = ANY (t.override_by))))))
    ) v
$$;
COMMENT ON FUNCTION flow.restore_check(uuid) IS 'Kiểm trạng thái cuối của schema cho MỘT công ty — chỉ đọc; một dòng mỗi phép kiểm (ADR 0272)';
