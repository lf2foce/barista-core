-- module: hr, core — lý do: ADR 0269 đợt 0, bảng của lõi nhưng hr/068 ghi vào nên phải bỏ SAU hr/068 — bỏ bảng ghi chú một lần của lần chép cơ cấu (ADR 0256). Bảng tạo ở base/112, hr/068 ghi vào; không mã, không màn nào đọc.
-- Bỏ ở gói này (không ở gói nền) vì gói nền chạy TRƯỚC: bỏ ở đó thì hr/068 đổ trên DB dựng mới. Bản cũ chạy song song không đọc / ghi bảng này
-- ⇒ không bảo trì.
SET LOCAL lock_timeout = '10s';
DROP TABLE core.team_terms_migration_notes;
