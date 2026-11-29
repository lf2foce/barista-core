"""Trường tuỳ biến theo công ty (0060, 1.50) — phần gói cần ngoài ``Module.extensible`` / ``Module.command(extra=)``: chữ hiện của các trường công ty
đang dùng trên một bản ghi (``shown(ctx.p.fields, "<đối tượng>", row["extra"])`` ⇒ [(nhãn, chữ)]). Kiểm kiểu và gộp ô ``x_<khoá>`` do lõi làm ở executor.

Cách một gói mở trường riêng cho đối tượng của mình (ADR 0060; đủ từ api 1.87):
1. bảng đối tượng có cột ``extra jsonb NOT NULL DEFAULT '{}'`` (migration của gói);
2. ``m.extensible("<đối tượng>", "<nhãn>", kind="<module>.<loại>")`` — ``kind`` (tuỳ chọn) là loại hồ sơ đã khai ``m.subject`` để trường riêng có lịch sử;
3. lệnh tạo / sửa khai ``extra="<đối tượng>"`` và có ô ``extra: dict[str, Any] = field(…, {}, hidden=True, agent=False)`` — form, mẫu Excel, công cụ trợ lý
   tự có ô ``x_<khoá>``; handler lưu ``inp.extra`` (sửa: ``SET extra = extra || %s``) rồi ``await ctx.track_extra("<đối tượng>", id, extra cũ, extra mới)``;
4. thẻ chi tiết hiện ``shown(ctx.p.fields, "<đối tượng>", row["extra"])``; ô tìm của danh sách thêm ``*search_cols(ctx.p.fields, "<đối tượng>", "<bí danh>.extra")``
   vào ``SearchTerms.match``.
Định nghĩa trường là dữ liệu công ty (Quản trị › Trường riêng của công ty) và đi theo gói cấu hình xuất / nhập (tài nguyên ``fields``) — gói không làm gì thêm."""

from barista.kernel.extra_fields import search_cols, shown

__all__ = ["search_cols", "shown"]
