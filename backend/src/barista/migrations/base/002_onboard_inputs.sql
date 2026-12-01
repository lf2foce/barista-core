-- module: onboard
-- Nạp bù (ADR 0263 bổ sung 01/12/2026): sổ mã gốc nhớ ĐẦU VÀO lệnh của lần đồng bộ gần nhất — căn cứ ``prev`` để bộ chuyển tính bước điều chỉnh
-- (``Entity.adjust``) khi nguồn đổi sau khi nạp, và bước gỡ (``Entity.retire``) khi nguồn đã xoá. Trống = nạp trước khi có cột này (lượt chạy lại với
-- đúng bản kéo + ánh xạ đã nạp tự điền khi dấu vân tay khớp). Chỉ thêm cột, không bảo trì.
ALTER TABLE onboard.source_ids ADD COLUMN input jsonb;
COMMENT ON COLUMN onboard.source_ids.input IS 'Đầu vào lệnh tạo của lần đồng bộ gần nhất (sau ánh xạ, dạng JSON) — {} = đã gỡ vì nguồn xoá; NULL = chưa nhớ';
