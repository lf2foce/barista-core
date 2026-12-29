"""KHUÔN IN văn bản theo Nghị định 30/2020/NĐ-CP (ADR 0279 lát 2, api 1.94) — một bộ dựng .docx cho mọi chỗ in văn bản có thể thức: khổ A4, lề, phông;
phần đầu (tên cơ quan + số, ký hiệu | quốc hiệu, tiêu ngữ + địa danh, ngày tháng); tên loại + trích yếu; Kính gửi; phần cuối (nơi nhận | quyền hạn, chức vụ,
họ tên người ký) hoặc khối ký nhiều bên theo cột. Gói dựng tệp riêng (vd khung soạn) dùng đúng khuôn này thay vì tự kẻ — giấy của công ty trông như một.

``new_document(size)`` · ``para(container, text, size=, bold=, italic=, align=, indent=, after=, rule=)`` · ``grid(d, widths)`` (bảng không viền, cm) ·
``date_line(place, day | None)`` (ngày / tháng 1–2 có số 0; None ⇒ chỗ trống ``GAP``) · ``head(d, org=, number=, dated=, about=)`` · ``nation(d, dated=)`` (quốc hiệu giữa trang) · ``title(d, name, about)`` ·
``to(d, recipient)`` · ``sign_single(d, receivers=, authority=, name=)`` · ``sign_columns(d, [(nhãn, họ tên)], note=)``. Hợp đồng: ``kernel/print_layout.py``."""

from barista.kernel.print_layout import (
    GAP,
    MOTTO,
    NATION,
    date_line,
    grid,
    head,
    nation,
    new_document,
    para,
    sign_columns,
    sign_single,
    title,
    to,
)

__all__ = ["GAP", "MOTTO", "NATION", "date_line", "grid", "head", "nation", "new_document", "para", "sign_columns", "sign_single", "title", "to"]
