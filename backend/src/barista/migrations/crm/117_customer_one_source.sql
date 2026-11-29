-- module: crm, parties — lý do: ADR 0270 mục C — ngày sinh và email của khách có MỘT nguồn là danh mục cá nhân & tổ chức (parties.birth_dates, parties.identifiers); trước khi bỏ hai cột chép ở crm.customers, chép giá trị còn thiếu sang danh mục (ngày sinh đã ghi ở danh mục thắng — ADR 0112; email đã thuộc người khác giữ nguyên chỗ cũ).
-- Cột GIỮ ở crm.customers vì là KHOÁ TRA CỨU có chỉ mục: ``phone`` (một SĐT = một khách, UNIQUE theo công ty; tìm theo số) và ``name`` (tìm / sắp theo tên trên
-- mọi danh sách khách) — cả hai được khớp theo danh mục bằng sự kiện parties.contact_changed / parties.party_renamed cho mọi đường ghi.
SET LOCAL lock_timeout = '10s';

INSERT INTO parties.birth_dates (tenant_id, party_id, born_on, source)
SELECT c.tenant_id, c.party_id, c.birthday, 'crm' FROM crm.customers c
WHERE c.birthday IS NOT NULL AND c.birthday >= DATE '1900-01-01'
ON CONFLICT (tenant_id, party_id) DO NOTHING;

INSERT INTO parties.identifiers (tenant_id, party_id, kind, value, source)
SELECT DISTINCT ON (c.tenant_id, lower(btrim(c.email))) c.tenant_id, c.party_id, 'email', lower(btrim(c.email)), 'crm' FROM crm.customers c
WHERE btrim(c.email) <> ''
ORDER BY c.tenant_id, lower(btrim(c.email)), c.created_at
ON CONFLICT (tenant_id, kind, value) DO NOTHING;

-- Trigger "khách chèn thẳng vẫn có định danh" (crm/024) đọc NEW.email — bỏ nhánh đó cùng lúc bỏ cột: email đi vào danh mục qua parties.ensure_person như mọi liên hệ.
CREATE OR REPLACE FUNCTION parties.ensure_for_customer() RETURNS TRIGGER LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE found UUID;
BEGIN
 IF NEW.party_id IS NOT NULL THEN RETURN NEW; END IF;
 IF NEW.phone IS NOT NULL THEN
  SELECT party_id INTO found FROM parties.identifiers WHERE tenant_id = NEW.tenant_id AND kind = 'phone' AND value = NEW.phone;
 END IF;
 IF found IS NULL THEN
  INSERT INTO parties.parties (tenant_id, kind, display_name, listed) VALUES (NEW.tenant_id, 'person', NEW.name, false) RETURNING id INTO found;
  IF NEW.phone IS NOT NULL THEN
   INSERT INTO parties.identifiers (tenant_id, party_id, kind, value, source) VALUES (NEW.tenant_id, found, 'phone', NEW.phone, 'crm');
  END IF;
 END IF;
 NEW.party_id := found;
 RETURN NEW;
END $$;

ALTER TABLE crm.customers DROP COLUMN birthday, DROP COLUMN email;
