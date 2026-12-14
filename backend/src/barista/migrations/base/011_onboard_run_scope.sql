-- module: onboard
-- PHẠM VI + CHỈ SỐ BẮT BUỘC của một lượt chuyển (ADR 0263 chặng 3, siết 14/12/2026): lượt chạy trên MỘT PHẦN dữ liệu nguồn (vài hồ sơ, một dự án) đạt
-- đối chiếu không chứng minh được cả bộ chuyển ⇒ không tính vào "lượt chuyển thử đạt".
-- * ``scope``: ``full`` (toàn bộ nguồn) / ``partial`` (từng phần) / ``supplement`` (nạp bổ sung sau một lượt toàn bộ). Lượt CŨ không khai phạm vi ⇒
--   ``partial`` (không ai chứng được là toàn bộ) — điều kiện chặng 3 của công ty đang đưa vào dùng có thể tụt lại, chạy lại hai lượt toàn bộ.
-- * ``required_metrics``: tên các chỉ số đối chiếu bộ chuyển khai BẮT BUỘC lúc mở lượt (tiền, số hồ sơ…). Lượt chỉ được tính khi mọi chỉ số này có
--   dòng đối chiếu và không dòng nào ``loi`` (không tính được) — ký biên bản chấp nhận được LỆCH, không thay được chỉ số chưa đo.
-- Chỉ thêm cột (mặc định giữ nghĩa an toàn) ⇒ bản cũ chạy cùng lúc được (rolling).

ALTER TABLE onboard.runs
    ADD COLUMN scope text DEFAULT 'partial'::text NOT NULL,
    ADD COLUMN required_metrics text[] DEFAULT '{}'::text[] NOT NULL;
ALTER TABLE onboard.runs ADD CONSTRAINT runs_scope_check CHECK (scope = ANY (ARRAY['full'::text, 'partial'::text, 'supplement'::text]));
ALTER TABLE onboard.runs ADD CONSTRAINT runs_required_metrics_check CHECK (cardinality(required_metrics) <= 100);
