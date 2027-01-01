-- module: apps
-- Bộ lọc của app tự tạo chỉ còn một kiểu (hàng trên đầu): bỏ mục "filters" khỏi định nghĩa đã lưu, kể cả các phiên bản để khôi phục.
-- Không đổi bảng ⇒ rolling.
UPDATE apps.items SET spec = spec - 'filters' WHERE spec ? 'filters';
UPDATE apps.versions SET spec = spec - 'filters' WHERE spec ? 'filters';
