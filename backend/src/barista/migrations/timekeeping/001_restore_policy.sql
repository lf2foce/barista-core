-- module: timekeeping
-- HỢP ĐỒNG PHỤC HỒI (ADR 0272): chính sách của từng trigger bắn lúc INSERT khi một công ty được nạp nguyên văn vào bản cài khác, và hàm kiểm trạng thái cuối
-- của schema. Khuôn + ý nghĩa: ``barista/tenant_move.py``. Chỉ thêm chú thích / hàm chỉ đọc — không đổi bảng, không cần dừng dịch vụ.
-- Sửa một trigger hoặc thân hàm của nó ⇒ dấu ``fp`` lệch ⇒ công cụ chuyển dừng: đánh giá lại rồi khai lại ở migration mới (``python -m barista.tenant_move triggers``).

COMMENT ON TRIGGER close_lines_guard ON timekeeping.close_lines IS 'restore: skip rule fp=38c72f5a7950 — lúc thêm: dòng mang đúng người chốt, không tự chốt cho mình, chưa có xác nhận — dòng lịch sử đã được người lao động xác nhận là trạng thái hợp lệ';
COMMENT ON TRIGGER enrolments_self ON timekeeping.enrolments IS 'restore: skip rule fp=68984e0b2c1a — luật lúc ghi về NGƯỜI (không tự làm cho mình) và về tháng đã chốt tại lúc ghi; điều kiện về người chỉ đọc cột của chính dòng, dòng chép nguyên văn';
COMMENT ON TRIGGER leave_ledger_self ON timekeeping.leave_ledger IS 'restore: skip rule fp=101ba14e1776 — luật lúc ghi về NGƯỜI (không tự làm cho mình) và về tháng đã chốt tại lúc ghi; điều kiện về người chỉ đọc cột của chính dòng, dòng chép nguyên văn';
COMMENT ON TRIGGER leave_requests_guard ON timekeeping.leave_requests IS 'restore: skip rule fp=633026df0a41 — luật lúc ghi về NGƯỜI (không tự làm cho mình) và về tháng đã chốt tại lúc ghi; điều kiện về người chỉ đọc cột của chính dòng, dòng chép nguyên văn';
COMMENT ON TRIGGER overtime_requests_guard ON timekeeping.overtime_requests IS 'restore: skip rule fp=7b8c4d3b152d — luật lúc ghi về NGƯỜI (không tự làm cho mình) và về tháng đã chốt tại lúc ghi; điều kiện về người chỉ đọc cột của chính dòng, dòng chép nguyên văn';
COMMENT ON TRIGGER punch_reviews_guard ON timekeeping.punch_reviews IS 'restore: skip rule fp=a4414d512059 — luật lúc ghi về NGƯỜI (không tự làm cho mình) và về tháng đã chốt tại lúc ghi; điều kiện về người chỉ đọc cột của chính dòng, dòng chép nguyên văn';
COMMENT ON TRIGGER punches_guard ON timekeeping.punches IS 'restore: skip rule fp=e86337e1fc08 — luật lúc ghi về NGƯỜI (không tự làm cho mình) và về tháng đã chốt tại lúc ghi; điều kiện về người chỉ đọc cột của chính dòng, dòng chép nguyên văn';
