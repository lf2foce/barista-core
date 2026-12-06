-- module: asks
-- ADR 0281: mục yêu cầu gửi bên ngoài kiểu ``choice_file`` — MỘT thẻ vừa bấm chọn vừa chụp ảnh / nộp tệp (vd "khoản 35tr ngày 14/10 là gì?" + ảnh hoá đơn).
-- Trước đây một dòng sao kê phải tách thành hai mục (chọn, tệp). Chỉ nới ràng buộc: bản cũ không ghi kiểu mới ⇒ chạy cùng lúc được (rolling).
ALTER TABLE asks.items DROP CONSTRAINT items_kind_check;
ALTER TABLE asks.items ADD CONSTRAINT items_kind_check CHECK (kind = ANY (ARRAY['file'::text, 'choice'::text, 'text'::text, 'choice_file'::text]));
ALTER TABLE asks.items DROP CONSTRAINT items_check;
ALTER TABLE asks.items ADD CONSTRAINT items_check CHECK (kind NOT IN ('choice', 'choice_file') OR (cardinality(options) >= 2 AND cardinality(options) <= 8));
