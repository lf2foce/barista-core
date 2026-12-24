"""Mã một lần qua email cho người ngoài công ty: phụ huynh, học viên, khách đăng nhập web riêng của gói (2.32, ADR 0298).

``send(ctx, email, app=…)`` gửi mã và trả ``Sent(id, expires_in)``; ``check(ctx, id, mã)`` trả email đã chứng minh giữ hộp thư, hoặc None; ``forget(ctx, email)`` khi họ xoá tài khoản. Tài khoản và phiên là của
gói (``barista.api.links``). Lõi giữ mọi luật chống dò và chống gửi thư rác."""

from barista.kernel.one_time_code import Sent, available, check, forget, send

__all__ = ["Sent", "available", "check", "forget", "send"]
