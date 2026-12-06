"""File Word người dùng đưa vào — gói gọi qua đây (api 1.95, ADR 0279 lát 3): ``check`` (một cửa kiểm vỏ file: cỡ, bom nén, macro — lỗi ``BadDocx`` có lời cho
người dùng); ``outline`` (dàn bài đoạn / bảng của file để xem), ``tokens`` / ``problems`` (ô ``{{khoá}}`` của file và chỗ đặt ô sai), ``fill`` (điền ô TẠI CHỖ —
phần không phải ô giữ nguyên từng byte)."""

from barista.kernel.docx_fill import DOCX_MIME, MAX_BYTES, BadDocx, check, fill, outline, problems, tokens

__all__ = ["DOCX_MIME", "MAX_BYTES", "BadDocx", "check", "fill", "outline", "problems", "tokens"]
