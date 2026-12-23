"""Bản cài: đang chạy bản nào, có bản mới không, xin cập nhật (ADR 0278)."""

import asyncio
from datetime import datetime
from typing import Any

from barista.api import Ctx, Invalid, NoInput, ui
from barista.config import settings
from barista.kernel import clock, instance_update
from barista.modules.admin.base import m
from barista.modules.admin.settings import _when

# ── Bản cài: đang chạy bản nào, có bản mới không, xin cập nhật (ADR 0278) ──

def _instance_row() -> dict[str, Any]:
    """Một dòng mô tả bản cài, từ ``status.json`` máy chủ ghi. ``state``: ``available`` (bấm Cập nhật được) | ``requested`` (đã xin, chờ máy chủ) |
    ``current`` | ``attention`` | ``managed`` (bản cài không có nút — nhà vận hành cập nhật)."""
    running = settings.release[:8] if settings.release != "dev" else "bản thử tại máy"
    st = instance_update.status()
    if st is None or not st.get("button"):
        return {"id": "instance", "running": running, "state": "managed", "status": "Nhà vận hành cập nhật", "new": "", "note": "", "release": "", "stops": False,
                "checked": _when(_parsed(st.get("checked_at"))) if st else ""}
    new = st.get("available") or None
    if instance_update.pending():
        state, label = "requested", "Đã yêu cầu — máy chủ sẽ cập nhật trong vài phút"
    elif st.get("attention"):
        state, label = "attention", "Cần người vận hành xem"
    elif new:
        state, label = "available", "Có bản mới"
    else:
        state, label = "current", "Đang dùng bản mới nhất"
    stop = " · sẽ gián đoạn vài phút khi cập nhật" if new and new.get("mode") == "maintenance" else ""
    return {"id": "instance", "running": running, "state": state, "status": label, "release": str(new.get("release", "")) if new else "",
            "stops": bool(new and new.get("mode") == "maintenance"),
            "new": f"{str(new.get('release', ''))[:8]}{stop}" if new else "", "note": (str(new.get("notes", "")) if new else "") or str(st.get("message", "")),
            "checked": _when(_parsed(st.get("checked_at")))}


def _parsed(at: Any) -> Any:
    try:
        return datetime.fromisoformat(str(at))
    except ValueError:
        return None


@m.query("instance_update", resource="core.admin", title="Bản cài")
async def instance_update_page(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Bản Barista đang chạy trên máy chủ này, có bản mới không, lần máy chủ kiểm gần nhất. Bản cài nhiều công ty / không bật nút: chỉ xem."""
    tones = {"Có bản mới": "blue", "Đang dùng bản mới nhất": "green", "Cần người vận hành xem": "red", "Nhà vận hành cập nhật": "gray",
             "Đã yêu cầu — máy chủ sẽ cập nhật trong vài phút": "orange"}
    return ui.table([_instance_row()],
                    [ui.col("running", "Đang chạy", width=140), ui.col("status", "", "badge", tones=tones), ui.col("new", "Bản mới", width=220),
                     ui.col("note", "Ghi chú", width=360), ui.col("checked", "Máy chủ kiểm lúc", width=180)],
                    title="Bản cài")


@m.command("request_update", purpose="Cập nhật Barista trên máy chủ này lên bản mới của kênh phát hành — máy chủ tự kiểm chữ ký rồi cài trong vài phút.",
           irreversible=True,   # không có "chạm là chạy": mọi app hiện hộp nói hệ quả trước (luật xác nhận một chỗ — ADR 0253)
           effect="Máy chủ sẽ cài bản Barista mới cho MỌI người dùng của bản cài này trong vài phút tới; dịch vụ có thể gián đoạn ngắn. Không hoàn tác từ app — "
                  "bản mới lỗi thì máy chủ tự trả về bản cũ.",
           resource="core.admin", action="manage", title="Cập nhật bản cài", agent="deny", risk="authority", category="setup")
async def request_update(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Ghi một yêu cầu cho máy chủ (ADR 0278), gắn với ĐÚNG bản người bấm đang thấy — KHÔNG tự cài gì: bộ hẹn giờ trên máy chủ đọc yêu cầu, kiểm bản đã ký của kênh đã cấu hình rồi cài.
    Trợ lý không bấm thay. Chỉ chạy khi bản cài bật nút và máy chủ báo có bản mới bấm được."""
    row = _instance_row()
    if row["state"] == "managed":
        raise Invalid("Bản cài này do nhà vận hành cập nhật — không cập nhật từ app")
    if row["state"] == "requested":
        raise Invalid("Đã có yêu cầu cập nhật đang chờ máy chủ thực hiện")
    if row["state"] != "available":
        raise Invalid("Không có bản mới nào để cập nhật lúc này")
    who = await ctx.val("SELECT name FROM core.users WHERE id = %s", (ctx.p.user_id,)) or "Quản trị"
    company = await ctx.val("SELECT name FROM core.tenants") or ""
    await asyncio.to_thread(instance_update.request, str(who), str(company), clock.now(), row["release"])
    stop = [{"label": "Gián đoạn", "before": "Không", "after": "Dịch vụ dừng vài phút trong lúc cập nhật"}] if row["stops"] else []
    return {"summary": f"Yêu cầu cập nhật lên bản {row['release'][:8]}{' — DỊCH VỤ SẼ DỪNG VÀI PHÚT' if row['stops'] else ''}; máy chủ thực hiện trong vài phút. "
                       "Kênh chuyển sang bản khác trước lúc đó thì máy chủ không cài, màn này báo lại để xem bản mới",
            "subject": {"label": "Bản cài", "open": None},
            "changes": [{"label": "Bản cài", "before": row["running"], "after": row["release"][:8]}, *stop]}
