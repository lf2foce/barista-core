-- module: core — ADR 0270 mục C: bỏ cột chết core.users.birthday (không mã nào đọc / ghi; ngày sinh của một người có MỘT nguồn là parties.birth_dates —
-- riêng tư theo parties.contacts, ADR 0112). Quyền UPDATE(birthday) của barista_app mất theo cột. Bản cũ chạy song song không chạm cột ⇒ không bảo trì.
SET LOCAL lock_timeout = '10s';
ALTER TABLE core.users DROP COLUMN birthday;
