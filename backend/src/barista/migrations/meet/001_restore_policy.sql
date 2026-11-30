-- module: meet
-- HỢP ĐỒNG PHỤC HỒI (ADR 0272): chính sách của từng trigger bắn lúc INSERT khi một công ty được nạp nguyên văn vào bản cài khác, và hàm kiểm trạng thái cuối
-- của schema. Khuôn + ý nghĩa: ``barista/tenant_move.py``. Chỉ thêm chú thích / hàm chỉ đọc — không đổi bảng, không cần dừng dịch vụ.
-- Sửa một trigger hoặc thân hàm của nó ⇒ dấu ``fp`` lệch ⇒ công cụ chuyển dừng: đánh giá lại rồi khai lại ở migration mới (``python -m barista.tenant_move triggers``).

COMMENT ON TRIGGER seats_wake ON meet.seats IS 'restore: skip notify fp=c1e60f7b5eb9 — chỉ pg_notify đánh thức cuộc gọi đang mở';
COMMENT ON TRIGGER signals_wake ON meet.signals IS 'restore: skip notify fp=adbf6ee1d925 — chỉ pg_notify đánh thức cuộc gọi đang mở';
