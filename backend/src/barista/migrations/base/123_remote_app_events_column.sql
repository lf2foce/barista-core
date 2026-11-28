-- module: core — ADR 0269 (P7, phần an toàn): danh sách sự kiện một app từ xa nhận là MỘT cột mảng của core.remote_apps (trước: bảng
-- core.remote_app_events, một dòng / sự kiện, không cột nào khác, không vòng đời riêng). Chỉ là "app nghe gì": quyền xem dữ liệu vẫn kiểm lại lúc gửi
-- (kernel/webhooks.py) nên gộp không đổi ranh giới bảo mật. KHÔNG gộp trong ADR này (đã xác minh, giữ nguyên): core.remote_app_grants (trần quyền
-- của app do DB giữ — không core.admin, chỉ read / write — và luôn GIAO với quyền người bảo lãnh) và core.remote_app_tokens (gắn phiên bản khoá của
-- app, RLS + quyền cột khác core.mcp_tokens). Bản cũ chạy song song còn đọc bảng bị bỏ ⇒ DỪNG dịch vụ (deployment.json).
SET LOCAL lock_timeout = '10s';

ALTER TABLE core.remote_apps ADD COLUMN events TEXT[] NOT NULL DEFAULT '{}'
    CHECK (cardinality(events) <= 100 AND array_to_string(events, ' ') ~ '^([a-z]+\.[a-z_]+( |$))*$');
UPDATE core.remote_apps a SET events = e.events
  FROM (SELECT app_id, array_agg(event ORDER BY event) AS events FROM core.remote_app_events GROUP BY app_id) e WHERE e.app_id = a.id;
GRANT UPDATE (events) ON core.remote_apps TO barista_app;
DROP TABLE core.remote_app_events;
