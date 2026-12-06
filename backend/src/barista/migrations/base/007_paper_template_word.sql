-- module: papers
-- ADR 0279 lát 3: phiên bản mẫu có thân là FILE WORD của công ty (tải lên, có ô {{khoá}}) — lúc lập giấy điền TẠI CHỖ, mọi thứ ngoài ô giữ nguyên.
-- ``body_file_id`` (→ sổ tệp của lõi; khoá ngoại giữ tệp còn dùng — 0122) có ⇒ thân là file; ``body`` khi đó là CHỮ trích từ file (xem mẫu, tìm, so phiên
-- bản, trợ lý đọc), không phải nguồn dựng giấy. Giấy lập từ phiên bản đó mang khuôn ``word``: khung trang (quốc hiệu, số, khối ký) là của chính file.
-- Chỉ thêm — bản cũ không đọc / ghi cột mới, không tạo giấy khuôn ``word`` ⇒ chạy cùng lúc được (rolling).

ALTER TABLE papers.template_versions ADD COLUMN body_file_id uuid;
ALTER TABLE papers.template_versions ADD CONSTRAINT template_versions_body_file_id_fkey FOREIGN KEY (tenant_id, body_file_id) REFERENCES core.files(tenant_id, id);
GRANT UPDATE (body_file_id) ON TABLE papers.template_versions TO barista_app;   -- tải bản Word mới thay file của bản nháp (bản đã phát hành khoá bằng trigger)

ALTER TABLE papers.documents DROP CONSTRAINT documents_layout_check,
    ADD CONSTRAINT documents_layout_check CHECK (layout IN ('official', 'handout', 'contract', 'word'));
