"""Bản cài: Barista và từng gói đang ở phiên bản nào, có bản mới không, xin cập nhật (ADR 0278, 0304)."""

import asyncio
from datetime import datetime, timedelta
from typing import Any, Literal

from barista.api import Ctx, Input, Invalid, NoInput, field, ui
from barista.api import __version__ as CORE_VERSION
from barista.kernel import clock, instance_update, loader, pack_art, packs, registry
from barista.modules.admin import install
from barista.modules.admin.base import m
from barista.modules.admin.settings import _when


def _update() -> dict[str, Any]:
    """Trạng thái cho màn, đọc từ tệp máy chủ ghi. Chỉ nói "mới nhất" khi máy chủ xác nhận bản đang chạy khớp kênh."""
    st = instance_update.status() or {}
    last, new, note = st.get("last") or {}, st.get("available") or {}, str(st.get("message", ""))
    offered = bool(new.get("release")) and new.get("mode") in ("rolling", "maintenance")
    if not st.get("button"):
        state, new = "managed", {}
    elif instance_update.pending():
        state = "requested"
    elif st.get("installing"):
        state = "installing"
    elif offered:
        state = "available"
    elif st.get("attention"):
        state = "attention"
    elif st.get("current") is True:
        state = "current"
    elif st.get("deferred") in ("held", "skipped"):
        state = st["deferred"]
    else:
        state = "unknown"
    checked = _parsed(st.get("checked_at"))
    outcome = (st.get("requested") or {}).get("outcome")   # máy chủ không làm theo lần bấm gần nhất, kèm lý do
    return {"state": state, "release": str(new.get("release", "")), "mode": new.get("mode"), "version": str(new.get("version", "")),
            "packs": {k: str(v).removeprefix("v") for k, v in (new.get("packs") or {}).items()},
            "note": note if outcome or state != "available" else "", "news": str(new.get("notes", "")),
            "silent": _when(checked) if checked and clock.now() - checked > SILENT else "", "window": st.get("window"), "auto": st.get("auto"),
            "installed": _when(_parsed(last.get("at"))) if last.get("ok") and last.get("release") == st.get("running") else "",
            "failed": _when(_parsed(last.get("at"))) if last.get("ok") is False and last.get("release") == new.get("release") else ""}


def _parsed(at: Any) -> Any:
    try:
        return datetime.fromisoformat(str(at))
    except ValueError:
        return None


def _changes(up: dict[str, Any], on: set[str] | frozenset[str]) -> list[tuple[str, str, str, str]]:
    """(khoá, tên, đang dùng, bản mới) của Barista rồi từng gói công ty đang bật; bản mới rỗng khi không đổi."""
    out = [("barista", "Barista", CORE_VERSION, up["version"])]
    out += [(k, registry.pack_title(k), have, up["packs"].get(k, "")) for k, have in loader.outside_versions().items() if k in on]
    return [(k, title, have, new if new != have else "") for k, title, have, new in out]


SILENT = timedelta(days=1)   # máy chủ kiểm vài phút một lần; im quá một ngày là bộ hẹn giờ đã dừng
WAIT_S = 10   # màn tự tải lại khi đang chờ máy chủ cài
SAYS = {"requested": "Đang chờ máy chủ bắt đầu, thường dưới 5 phút. Mọi người cứ làm việc bình thường.",
        "attention": "Cần người vận hành xem.", "current": "Đang dùng bản mới nhất.", "held": "Máy chủ đang giữ phiên bản này, tạm dừng nhận bản mới.",
        "skipped": "Bản mới cài chưa được nên đã bỏ qua. Mọi người vẫn dùng bản cũ bình thường, máy chủ chờ bản tiếp theo.", "unknown": "Chưa xác nhận được phiên bản mới nhất.",
        "managed": "Nhà vận hành cập nhật Barista và các ứng dụng."}


@m.query("instance_update", resource="core.admin", title="Cập nhật")
async def instance_update_page(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Barista và từng ứng dụng công ty đang bật ở phiên bản nào, bản mới gồm những gì; một nút cập nhật cho cả bộ. Bản cài nhiều công ty / không bật nút: chỉ xem."""
    up = _update()
    (_, _, core, core_new), *apps = _changes(up, await packs.enabled(ctx.conn, ctx.p.tenant_id))
    fresh, same = [a for a in apps if a[3]], [a for a in apps if not a[3]]
    stop = "Dịch vụ sẽ dừng vài phút." if up["mode"] == "maintenance" else "Không cần dừng dịch vụ."
    what = ("Có bản mới." if core_new else f"Có bản mới cho {len(fresh)} ứng dụng." if fresh else "Có bản vá mới.")
    says = {**SAYS, "installing": "Đang cài. " + ("Dịch vụ dừng vài phút rồi tự mở lại." if up["mode"] == "maintenance" else "Mọi người cứ làm việc bình thường."),
            "available": " ".join(filter(None, (what, stop, f"Tự cài trong khung {up['window']}." if up["window"] else "")))}[up["state"]]
    blocks = [ui.b_tiles([{"title": f"Barista {core_new or core}", "subtitle": says, **pack_art.image("base")}], style="hero")]
    if up["failed"]:
        blocks.append(ui.b_callout("warn", f"Lần cài lúc {up['failed']} chưa thành công", "Công ty vẫn dùng bản cũ bình thường. Có thể thử lại; vẫn chưa được thì báo nhà vận hành."))
    if up["note"] and up["state"] in ("available", "attention", "unknown"):
        blocks.append(ui.b_callout("warn", "Máy chủ báo", up["note"]))
    if up["silent"]:
        blocks.append(ui.b_callout("warn", f"Máy chủ chưa kiểm bản mới từ {up['silent']}", "Báo nhà vận hành xem lại bộ hẹn giờ trên máy chủ."))
    if up["news"]:
        blocks.append(ui.b_text(up["news"], "Có gì mới"))
    if fresh:
        blocks.append(ui.b_tiles([{**_app(k, title), "subtitle": f"{have} → {new}", "dot": True} for k, title, have, new in fresh], "Ứng dụng được nâng cấp", style="rows"))
    if same:
        still = ui.b_tiles([{**_app(k, title), "subtitle": f"Phiên bản {have}"} for k, title, have, _ in same], "" if fresh else "Ứng dụng đang dùng", style="rows")
        blocks += ui.fold_row("Không đổi", ", ".join(a[1] for a in same[:3]) + (f" và {len(same) - 3} ứng dụng khác" if len(same) > 3 else ""), [still]) if fresh else [still]
    if waiting := await install.waiting(ctx):
        blocks.append(ui.b_list([{"title": f"{waiting} mục chờ duyệt", "subtitle": "Vai, quyền và thiết lập bản mới thêm vào", "tone": "warn",
                                  "open": {"query": "admin.defaults_drift", "input": {}}}]))
    facts = [("Cập nhật lần cuối", up["installed"]), ("Tự cập nhật", up["auto"] or "Tắt" if up["state"] != "managed" else "")]
    if shown := [{"title": v, "subtitle": k} for k, v in facts if v]:
        blocks.append(ui.b_tiles(shown, style="facts"))
    changes = [f"Barista {core_new}"] * bool(core_new) + [f"{title} {new}" for _, title, _, new in fresh]
    target = (", ".join(changes[:3]) or "bản vá mới") + (f" và {len(changes) - 3} ứng dụng khác" if len(changes) > 3 else "")
    button = ui.act("admin.request_update", "Thử lại" if up["failed"] else "Cập nhật ngay", {"release": up["release"], "mode": up["mode"]}, style="primary",
                    confirm=f"Cài {target} cho mọi người dùng trên máy chủ này? {stop}")
    return ui.card("Cập nhật", blocks, actions=[button] if up["state"] == "available" else [], refresh_s=WAIT_S if up["state"] in ("requested", "installing") else 0)


def _app(pack: str, title: str) -> dict[str, Any]:
    return {"title": title, "pack": pack, "module": registry.pack_module(pack), **pack_art.image(pack)}


class RequestUpdate(Input):
    release: str = field("Mã bản đã xem", hidden=True)
    mode: Literal["rolling", "maintenance"] = field("Cách cài đã xem", hidden=True)


@m.command("request_update", purpose="Cập nhật Barista và các gói trên máy chủ này lên bản mới — máy chủ tự kiểm chữ ký rồi cài trong vài phút.",
           irreversible=True,   # không có "chạm là chạy": mọi app hiện hộp nói hệ quả trước (luật xác nhận một chỗ — ADR 0253)
           effect="Máy chủ sẽ cài bản mới cho MỌI người dùng của bản cài này trong vài phút tới. Bản mới không khởi động được thì bản đang dùng chạy tiếp; "
                  "bản phải dừng dịch vụ thì máy chủ sao lưu trước khi chuyển, hỏng thì trở về bản sao lưu đó.",
           resource="core.admin", action="manage", title="Cập nhật bản cài", agent="deny", risk="authority", category="setup")
async def request_update(ctx: Ctx, inp: RequestUpdate) -> dict[str, Any]:
    """Ghi một yêu cầu cho máy chủ (ADR 0278), gắn với ĐÚNG bản người bấm đang thấy — KHÔNG tự cài gì: bộ hẹn giờ trên máy chủ đọc yêu cầu, kiểm bản đã ký của kênh đã cấu hình rồi cài.
    Trợ lý không bấm thay. Chỉ chạy khi bản cài bật nút và máy chủ báo có bản mới bấm được."""
    up = _update()
    if up["state"] == "managed":
        raise Invalid("Bản cài này do nhà vận hành cập nhật — không cập nhật từ app")
    if up["state"] in ("requested", "installing"):
        raise Invalid("Máy chủ đang thực hiện một lần cập nhật")
    if up["state"] != "available":
        raise Invalid("Không có bản mới nào để cập nhật lúc này")
    if (inp.release, inp.mode) != (up["release"], up["mode"]):
        raise Invalid("Bản cập nhật hoặc cách cài đã thay đổi. Hãy tải lại trang và xem lại trước khi xác nhận.")
    on = await packs.enabled(ctx.conn, ctx.p.tenant_id)
    changes = [{"label": title, "before": have, "after": new} for _, title, have, new in _changes(up, on) if new]
    stop = [{"label": "Gián đoạn", "before": "Không", "after": "Dịch vụ dừng vài phút trong lúc cập nhật"}] if inp.mode == "maintenance" else []
    who = await ctx.val("SELECT name FROM core.users WHERE id = %s", (ctx.p.user_id,)) or "Quản trị"
    company = await ctx.val("SELECT name FROM core.tenants") or ""
    await asyncio.to_thread(instance_update.request, str(who), str(company), clock.now(), inp.release, inp.mode)
    return {"summary": f"Đã yêu cầu cập nhật{' — DỊCH VỤ SẼ DỪNG VÀI PHÚT' if inp.mode == 'maintenance' else ''}; máy chủ thực hiện trong vài phút. "
                       "Có bản mới hơn trước lúc đó thì máy chủ không cài, màn này báo lại để xem bản mới",
            "subject": {"label": "Bản cài", "open": None},
            "changes": [*(changes or [{"label": "Bản cài", "before": "Đang dùng", "after": "Bản vá mới"}]), *stop]}
