"""Bản cài: Barista và từng gói đang ở phiên bản nào, có bản mới không, xin cập nhật (ADR 0278, 0304)."""

import asyncio
from datetime import datetime
from typing import Any, Literal

from barista.api import Ctx, Input, Invalid, NoInput, field, ui
from barista.api import __version__ as CORE_VERSION
from barista.kernel import clock, instance_update, loader, packs, registry
from barista.modules.admin.base import m
from barista.modules.admin.settings import _when


def _update() -> dict[str, Any]:
    """Chỉ báo mới nhất khi máy chủ xác nhận bản đang chạy khớp kênh."""
    st = instance_update.status() or {}
    checked = _when(_parsed(st.get("checked_at")))
    last = st.get("last") or {}
    installed = _when(_parsed(last.get("at"))) if last.get("ok") and last.get("release") == st.get("running") else ""
    new = st.get("available") or {}
    if not st.get("button"):
        state, new = "managed", {}
    elif instance_update.pending():
        state = "requested"
    elif st.get("attention"):
        state = "attention"
    elif st.get("current") is True:
        state = "current"
    elif st.get("deferred") in ("held", "skipped"):
        state = st["deferred"]
    elif new.get("release") and new.get("mode") in ("rolling", "maintenance"):
        state = "available"
    else:
        state = "unknown"
    note = str(st.get("message", ""))
    if state == "available" and not (st.get("requested") or {}).get("outcome"):
        note = str(new.get("notes", ""))
    return {"state": state, "release": str(new.get("release", "")), "mode": new.get("mode"), "version": str(new.get("version", "")),
            "packs": {k: str(v).removeprefix("v") for k, v in (new.get("packs") or {}).items()},
            "note": note, "checked": checked, "installed": installed, "window": st.get("window")}


def _parsed(at: Any) -> Any:
    try:
        return datetime.fromisoformat(str(at))
    except ValueError:
        return None


def _changes(up: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    """(khoá, tên, đang dùng, bản mới) của Barista rồi từng gói; bản mới rỗng khi không đổi."""
    out = [("barista", "Barista", CORE_VERSION, up["version"])]
    out += [(k, registry.pack_title(k), have, up["packs"].get(k, "")) for k, have in loader.outside_versions().items()]
    return [(k, title, have, new if new != have else "") for k, title, have, new in out]


@m.query("instance_update", resource="core.admin", title="Cập nhật")
async def instance_update_page(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Barista và từng gói công ty đang bật ở phiên bản nào, bản mới gồm những gì; một nút cập nhật cho cả bộ. Bản cài nhiều công ty / không bật nút: chỉ xem."""
    up = _update()
    on = await packs.enabled(ctx.conn, ctx.p.tenant_id)
    rows = [{"id": k, "name": title, "current": have, "new": new} for k, title, have, new in _changes(up) if k == "barista" or k in on]
    stop = "Dịch vụ sẽ dừng vài phút." if up["mode"] == "maintenance" else "Không cần dừng dịch vụ."
    schedule = f"Tự cập nhật trong khung {up['window']} (giờ Việt Nam)." if up["window"] else ""
    changes = [f"{r['name']} {r['new']}" for r in rows if r["new"]]
    n = len(changes)
    target = ", ".join(changes[:3]) or "bản vá mới"
    if n > 3:
        target += f" và {n - 3} gói khác"
    head = {
        "available": lambda: ui.b_callout("info", f"Có bản mới cho {n} phần" if n else "Có bản vá mới",
                                          " ".join(filter(None, (stop, schedule, up["note"]))),
                                          actions=[ui.act("admin.request_update", "Gửi yêu cầu cập nhật", {"release": up["release"], "mode": up["mode"]},
                                                          style="primary", confirm=f"Yêu cầu cài ngay {target} cho mọi người dùng trên máy chủ này? {stop}")]),
        "requested": lambda: ui.b_callout("info", "Đã yêu cầu cập nhật", "Đang chờ máy chủ kiểm tra bản đã xác nhận."),
        "attention": lambda: ui.b_callout("warn", "Cần người vận hành xem", up["note"]),
        "current": lambda: ui.b_callout("ok", "Đang dùng bản mới nhất"),
        "held": lambda: ui.b_callout("info", "Đang giữ phiên bản hiện tại", "Máy chủ tạm dừng nhận bản mới."),
        "skipped": lambda: ui.b_callout("warn", "Đã bỏ qua bản cập nhật", "Lần cài trước chưa thành công. Máy chủ sẽ chờ bản tiếp theo."),
        "unknown": lambda: ui.b_callout("info", "Chưa xác nhận được phiên bản mới nhất", up["note"]),
        "managed": lambda: ui.b_callout("info", "Nhà vận hành cập nhật", "Barista và các gói được cập nhật cùng nhau."),
    }[up["state"]]()
    defaults = ui.b_list([{"title": "Phần mặc định chưa cài", "subtitle": "Xem quyền và thiết lập cần duyệt sau khi nâng cấp",
                           "open": {"query": "admin.defaults_drift", "input": {}}}])
    columns = [ui.col("name", "Tên", width=280), ui.col("current", "Đang dùng", width=140)]
    if n:
        columns.append(ui.col("new", "Bản mới", width=140))
    times = [f"{label} lúc {at}" for label, at in (("Đã cập nhật", up["installed"]), ("Máy chủ kiểm", up["checked"])) if at]
    page = ui.table(sorted(rows, key=lambda r: not r["new"]), columns, title="Cập nhật", header=[head, defaults],
                    note=" · ".join(times))
    page["reference_only"] = True
    return page


class RequestUpdate(Input):
    release: str = field("Mã bản đã xem", hidden=True)
    mode: Literal["rolling", "maintenance"] = field("Cách cài đã xem", hidden=True)


@m.command("request_update", purpose="Cập nhật Barista và các gói trên máy chủ này lên bản mới — máy chủ tự kiểm chữ ký rồi cài trong vài phút.",
           irreversible=True,   # không có "chạm là chạy": mọi app hiện hộp nói hệ quả trước (luật xác nhận một chỗ — ADR 0253)
           effect="Máy chủ sẽ cài bản mới cho MỌI người dùng của bản cài này trong vài phút tới. Bản mới không khởi động được thì bản đang dùng chạy tiếp; "
                  "bản phải dừng dịch vụ thì máy chủ sao lưu trước khi chuyển.",
           resource="core.admin", action="manage", title="Cập nhật bản cài", agent="deny", risk="authority", category="setup")
async def request_update(ctx: Ctx, inp: RequestUpdate) -> dict[str, Any]:
    """Ghi một yêu cầu cho máy chủ (ADR 0278), gắn với ĐÚNG bản người bấm đang thấy — KHÔNG tự cài gì: bộ hẹn giờ trên máy chủ đọc yêu cầu, kiểm bản đã ký của kênh đã cấu hình rồi cài.
    Trợ lý không bấm thay. Chỉ chạy khi bản cài bật nút và máy chủ báo có bản mới bấm được."""
    up = _update()
    if up["state"] == "managed":
        raise Invalid("Bản cài này do nhà vận hành cập nhật — không cập nhật từ app")
    if up["state"] == "requested":
        raise Invalid("Đã có yêu cầu cập nhật đang chờ máy chủ thực hiện")
    if up["state"] != "available":
        raise Invalid("Không có bản mới nào để cập nhật lúc này")
    if (inp.release, inp.mode) != (up["release"], up["mode"]):
        raise Invalid("Bản cập nhật hoặc cách cài đã thay đổi. Hãy tải lại trang và xem lại trước khi xác nhận.")
    on = await packs.enabled(ctx.conn, ctx.p.tenant_id)
    changes = [{"label": title, "before": have, "after": new} for k, title, have, new in _changes(up) if new and (k == "barista" or k in on)]
    stop = [{"label": "Gián đoạn", "before": "Không", "after": "Dịch vụ dừng vài phút trong lúc cập nhật"}] if inp.mode == "maintenance" else []
    who = await ctx.val("SELECT name FROM core.users WHERE id = %s", (ctx.p.user_id,)) or "Quản trị"
    company = await ctx.val("SELECT name FROM core.tenants") or ""
    await asyncio.to_thread(instance_update.request, str(who), str(company), clock.now(), inp.release, inp.mode)
    return {"summary": f"Đã yêu cầu cập nhật{' — DỊCH VỤ SẼ DỪNG VÀI PHÚT' if inp.mode == 'maintenance' else ''}; máy chủ thực hiện trong vài phút. "
                       "Có bản mới hơn trước lúc đó thì máy chủ không cài, màn này báo lại để xem bản mới",
            "subject": {"label": "Bản cài", "open": None},
            "changes": [*(changes or [{"label": "Bản cài", "before": "Đang dùng", "after": "Bản vá mới"}]), *stop]}
