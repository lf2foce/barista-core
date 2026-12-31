-- module: core — lý do: phân hệ tiền của giao dịch đổi khoá ``accounting`` → ``transactions``; ``accounting`` từ nay là ứng dụng Kế toán bật thêm
-- Chỗ người dùng đã ghim và thanh bên công ty đã đặt đi theo khoá mới. Không đổi bảng ⇒ rolling.
UPDATE core.user_pins SET workspace = 'transactions' WHERE workspace = 'accounting';
UPDATE core.roles SET rail = array_replace(rail, 'accounting', 'transactions') WHERE 'accounting' = ANY (rail);
