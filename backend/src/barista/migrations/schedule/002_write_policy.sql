-- module: schedule
-- QUYỀN SỬA LỊCH Ở TẦNG DB. Chính sách ``p_detail`` của ``schedule.events`` / ``schedule.series`` là chính sách XEM (người tham dự, người được xếp, người
-- có quyền xem chi tiết đều thấy dòng) nhưng không khai ``FOR`` nên trước đây cũng là chính sách sửa: ai xem được dòng thì sửa được ở tầng DB, chỉ mã của lệnh
-- (``_may_change`` / ``_may_write_at``) chặn. Thêm một chính sách HẠN CHẾ riêng cho UPDATE, cùng luật với mã: quyền hệ thống (lệnh nội bộ của module khác),
-- người tạo một lịch tự đặt (không do module khác đặt), quyền lịch cả công ty, hoặc quyền lịch theo đội ở đội mình quản lý. INSERT giữ nguyên ``p_detail``;
-- role app không có quyền DELETE trên hai bảng. Chỉ thêm chính sách — không đổi bảng, không cần dừng dịch vụ.

CREATE POLICY p_write ON schedule.events AS RESTRICTIVE FOR UPDATE USING (
    (SELECT core.is_system())
    OR (created_by IS NOT NULL AND created_by = (SELECT core.me()) AND source = '')
    OR (SELECT core.scope('schedule')) = 'all'
    OR ((SELECT core.scope('schedule')) = 'team' AND team_id IS NOT NULL AND team_id = ANY ((SELECT core.my_teams())::uuid[]))
);

CREATE POLICY p_write ON schedule.series AS RESTRICTIVE FOR UPDATE USING (
    (SELECT core.is_system())
    OR (created_by IS NOT NULL AND created_by = (SELECT core.me()))
    OR (SELECT core.scope('schedule')) = 'all'
    OR ((SELECT core.scope('schedule')) = 'team' AND team_id IS NOT NULL AND team_id = ANY ((SELECT core.my_teams())::uuid[]))
);
