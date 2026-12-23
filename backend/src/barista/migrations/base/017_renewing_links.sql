-- module: core
-- LINK TỰ GIA HẠN KHI CÒN ĐƯỢC ĐỌC (ADR 0293). Link công khai (``core.public_links``) tối đa 60 ngày. Có thứ cần một địa chỉ sống lâu — vd lịch của một
-- người mà Google / Outlook / Apple tự đọc lại mỗi ngày. Thay vì link không hạn: mỗi lần ĐỌC ĐÚNG thì hạn lùi thêm ``renew_days`` ngày ⇒ còn dùng thì còn
-- sống, bỏ quên thì tự chết trong đúng ngần ấy ngày. NULL = link thường (hạn cố định, như trước). Chỉ thêm cột cho phép NULL ⇒ rolling.
ALTER TABLE core.public_links ADD COLUMN renew_days smallint;
ALTER TABLE core.public_links ADD CONSTRAINT public_links_renew_check CHECK (renew_days IS NULL OR renew_days BETWEEN 1 AND 60);
COMMENT ON COLUMN core.public_links.renew_days IS 'Mỗi lần đọc đúng, hạn lùi tới now() + ngần này ngày; NULL = hạn cố định';
