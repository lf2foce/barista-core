"""TỪ ĐIỂN MÀN HÌNH (ADR 0260): mỗi màn để làm gì (``Screen.about``) và có ai dùng không. Đọc bộ đếm lượt đọc (``core.usage_reads`` — ``kernel/usage.py``) theo TÊN TRUY VẤN, ghép với danh sách màn của công ty
(gói đã bật, nghiệp vụ còn bật) ⇒ mỗi màn: số lượt đọc, số người, lần gần nhất; xếp theo phân hệ như menu — chỗ để quyết định giữ / gộp / bỏ
theo SỐ LIỆU. Chỉ đếm người thật (``via = human``); thẻ gọn tự tải của bàn việc và trợ lý không tính."""

from typing import Any, Literal

from barista.kernel import company_settings, ui
from barista.kernel.core_ops import m
from barista.kernel.executor import Ctx
from barista.kernel.fields import Input, field

WINDOW_DAYS = 30


class ScreenFilter(Input):
    show: Literal["all", "unused"] = field("Hiện", "all", options={"all": "Mọi màn", "unused": "Chưa ai mở"})


@m.query("screen_usage", resource="core.admin", title="Từ điển màn hình", category="core", min_scope="all")
async def screen_usage(ctx: Ctx, inp: ScreenFilter) -> dict[str, Any]:
    """Mỗi màn của công ty: lượt đọc và số người trong 30 ngày qua. Màn dùng chung một truy vấn (vd trang quản trị và trang chuyên môn cùng một số liệu)
    chia chung số đếm — không tách được ai mở trang nào."""
    from barista.workspaces import INBOX, workspaces  # nạp muộn: workspaces đọc sổ đăng ký, sổ đăng ký nạp module này

    rows = await ctx.all(
        """SELECT query, sum(queries)::int AS reads, count(DISTINCT user_id)::int AS users
           FROM core.usage_reads WHERE via = 'human' AND query <> '' AND day > core.today() - %s GROUP BY query""", (WINDOW_DAYS,))
    used = {r["query"]: r for r in rows}
    since = await ctx.val("SELECT min(day) FROM core.usage_reads WHERE query <> ''")
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for w in workspaces():
        if ctx.p.packs is not None and w.pack and w.pack not in ctx.p.packs:
            continue
        for s in (*w.screens, *((INBOX,) if w.key == "inbox" else ())):
            if (w.key, s.key) in seen or (s.feature and not company_settings.on(ctx.p.settings, s.feature)):
                continue
            seen.add((w.key, s.key))
            u = used.get(s.query)
            out.append({"id": f"{w.key}/{s.key}", "screen": s.title, "space": w.title, "about": s.about,
                        "reads": u["reads"] if u else 0, "users": u["users"] if u else 0, "used": f"{u['reads']} lượt · {u['users']} người" if u else "Chưa ai mở", "state": "used" if u else "unused"})
    total, never = len(out), sum(1 for r in out if not r["reads"])
    if inp.show == "unused":
        out = [r for r in out if not r["reads"]]
    started = f"Đang đếm từ {since:%d/%m/%Y}. " if since else "Chưa có lượt đọc nào được ghi — số đếm bắt đầu từ khi bản này chạy. "
    return ui.table(out, [ui.col("screen", "Màn", width=200), ui.col("about", "Để làm gì"), ui.col("space", "Phân hệ", "badge"), ui.col("reads", "Lượt mở", "number"),
                          ui.col("users", "Số người", "number"), ui.col("state", "", "badge", labels={"unused": "Chưa ai mở", "used": ""}, tones={"unused": "orange"})],
                    title=f"Từ điển màn hình · lượt mở {WINDOW_DAYS} ngày qua", limit=1000,
                    kpis=[ui.kpi("Màn của công ty", total), ui.kpi("Chưa ai mở", never, tone="orange" if never else None, drill=ui.drill("core.screen_usage", {"show": "unused"}))], empty="Chưa có màn nào.",
                    views=ui.views(rows=ui.rows_view("screen", note="about", group="space", progress="used")),
                    note=started + "Chỉ đếm người thật mở; không ghi nội dung hay điều họ xem. Màn dùng chung một truy vấn chia chung số đếm.")
