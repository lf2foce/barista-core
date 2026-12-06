"""Thân giấy cho gói (2.0.0 — ADR 0279): gói soạn tài liệu của mình (``papers.save_draft``) viết THẲNG khối — hình duy nhất lõi lưu, dựng .docx và vẽ trên màn.

``heading(chữ)`` · ``para(chữ, italic=, bold=)`` · ``bullet(chữ)`` · ``table(cột, dòng, total=, align=)`` · ``check(khối)`` (đúng hình ⇒ chính nó, sai ⇒ ValueError).
Chữ là chữ nguyên (không đọc dấu định dạng). Mã băm / chữ ký nội dung của gói tính trên chính danh sách khối gửi đi — đó cũng là thứ được lưu."""

from barista.kernel.paper_body import TYPES, bullet, check, heading, para, table

__all__ = ["TYPES", "bullet", "check", "heading", "para", "table"]
