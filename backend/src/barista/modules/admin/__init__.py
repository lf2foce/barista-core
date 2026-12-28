"""QUẢN TRỊ — người dùng, cây tổ chức, vai trò & ma trận quyền, chuỗi duyệt, luật duyệt, nhật ký, sự kiện lỗi.

Mọi thứ ở đây là DỮ LIỆU công ty tự sửa (không cần lập trình viên): thêm vai trò "trưởng chi nhánh", cho sale xem
khách của cả đội, bắt huỷ giao dịch phải qua giám đốc… Bất biến giữ bằng code: luôn còn ít nhất một người quản trị và một CHỦ TÀI KHOẢN
đang hoạt động (0029). Quản trị không tự nâng quyền: đổi quyền / vai / luật / chuỗi duyệt / chủ tài khoản / trưởng đội đi qua chuỗi
"access_change" → chủ tài khoản (luật mặc định của gói nền; ``sensitive`` của từng lệnh nói lần gọi nào thuộc luật + mô tả cho người duyệt).
"""

from barista.modules.admin import (  # noqa: F401 — nạp để khai lệnh / truy vấn / màn
    assistant,
    audit,
    base,
    config,
    install,
    instance,
    options,
    people,
    roles,
    rules,
    screens,
    settings,
    setup,
    store,
)
from barista.modules.admin.base import m

__all__ = ["m"]
