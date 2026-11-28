-- module: core — ADR 0269 (P14): thông tin pháp nhân MỘT nguồn. Các ô CHỈ in trên giấy (viết tắt trong số ký hiệu, điện thoại, địa danh, chức vụ + họ
-- tên người ký) thành cột của core.legal_entities; tên / mã số thuế / địa chỉ vốn đã ở đây. Chép từ papers.settings (bảng một dòng / công ty, trùng tên
-- / MST / địa chỉ với pháp nhân) sang pháp nhân MẶC ĐỊNH: ô in giấy chép nguyên; MST / địa chỉ chỉ điền khi pháp nhân còn trống (pháp nhân là nguồn);
-- tên pháp nhân lấy tên in trên giấy khi pháp nhân còn mang tên tự đặt lúc tạo công ty (= tên công ty). Bảng papers.settings bỏ ở finance/115 (gói
-- Tài chính chạy sau gói nền, cần đọc số tài khoản nhận tiền trước khi bỏ). Chỉ THÊM cột có mặc định ⇒ không bảo trì.
SET LOCAL lock_timeout = '10s';

ALTER TABLE core.legal_entities
    ADD COLUMN short_name   TEXT NOT NULL DEFAULT '' CHECK (short_name ~ '^[A-ZĐ0-9]{0,10}$'),   -- viết tắt trong số ký hiệu (vd 05/QĐ-SM)
    ADD COLUMN phone        TEXT NOT NULL DEFAULT '' CHECK (length(phone) <= 30),                -- chữ tự do in trên giấy (không phải SĐT E.164)
    ADD COLUMN city         TEXT NOT NULL DEFAULT '' CHECK (length(city) <= 60),                 -- địa danh ghi ngày tháng; trống = mặc định ở mã
    ADD COLUMN signer_title TEXT NOT NULL DEFAULT '' CHECK (length(signer_title) <= 60),
    ADD COLUMN signer_name  TEXT NOT NULL DEFAULT '' CHECK (length(signer_name) <= 120);

UPDATE core.legal_entities e
   SET short_name = s.short_name, phone = left(s.phone, 30), city = left(s.city, 60), signer_title = left(s.signer_title, 60),
       signer_name = left(s.signer_name, 120),
       tax_code = CASE WHEN e.tax_code = '' AND s.tax_code ~ '^[0-9-]{1,20}$' THEN s.tax_code ELSE e.tax_code END,
       address = CASE WHEN e.address = '' THEN left(s.address, 300) ELSE e.address END,
       name = CASE WHEN btrim(s.company_name) <> '' AND e.name = t.name THEN left(btrim(s.company_name), 200) ELSE e.name END
  FROM papers.settings s JOIN core.tenants t ON t.id = s.tenant_id
 WHERE s.tenant_id = e.tenant_id AND e.is_default;
