"""KẾT NỐI & KỸ NĂNG (ADR 0261) — MỘT màn gom mọi thứ "cắm thêm" vào Barista, kiểu Plugins / Skills của ChatGPT. Màn chỉ GOM và chia tầng theo người xem; mỗi
loại vẫn đi cơ chế + luật duyệt riêng của nó (không cơ chế mới):

* ỨNG DỤNG — hàng kiểu cửa hàng ứng dụng, ba nhóm: CÓ SẴN (gói năng lực: Khách hàng, Tài chính…), GÓI NGÀNH (Bất động sản, Hoa hồng, Đào tạo…) và
  APP BÊN NGOÀI — thứ ở ngoài NỐI VÀO Barista: ChatGPT / Claude của chính người xem (MCP, 0093) và app của công ty gọi vào bằng khoá riêng (``connect``, 0140).
  Quản trị thấy cả gói có thể thêm (dữ liệu của trang Store, bấm ⇒ trang gói có nút bật); người khác thấy gói công ty đang dùng. Gói lõi không hiện.
* KẾT NỐI — chiều ngược lại, Barista NỐI RA lấy dữ liệu: nguồn dữ liệu của công ty (``connectors``, 0244) và kết nối cá nhân của người xem (bộ nối khai
  ``personal``, 0293 — lịch Google / Outlook / Apple); Gmail, Google Drive riêng, Canva chưa có.
* KỸ NĂNG (``core.ai_skills``, 0198): cách trợ lý làm một việc — người xem thấy kỹ năng đang dùng cho vai mình.
Phần của công ty đọc bằng CHÍNH truy vấn của module đó và quyền người xem; không có quyền ⇒ phần đó không hiện.
Tầng hệ thống (gói, Store) không ở đây."""

from typing import Any

from barista.config import settings
from barista.kernel import ai_skills, connectors, executor, oauth, packs, registry, ui
from barista.kernel.core_ops import m
from barista.kernel.errors import Denied, NotFound
from barista.kernel.executor import Ctx
from barista.kernel.fields import NoInput
from barista.kernel.screens import Screen, Workspace

HEALTH = {"ok": ("Đang chạy", "green"), "error": ("Lỗi", "red"), "new": ("Chưa chạy", "gray")}


def _mcp_address() -> str:
    return settings.public_api_url.rstrip("/") + "/mcp"


async def _my_ai_apps(ctx: Ctx) -> int:
    return len(await _my_ai_names(ctx))


async def _my_ai_names(ctx: Ctx) -> list[str]:
    """Tên (chữ thường) các ứng dụng AI đang nối vào tài khoản của người xem ở công ty này — tên do ứng dụng tự khai khi đăng ký (``client_name``)."""
    rows = await ctx.all("""SELECT DISTINCT client_id FROM core.mcp_tokens
                            WHERE tenant_id = core.tenant() AND kind IN ('access', 'refresh') AND revoked_at IS NULL AND expires_at > now()""")
    return await oauth.client_names([r["client_id"] for r in rows])


async def _rows(ctx: Ctx, query: str) -> list[dict[str, Any]] | None:
    """Dòng của truy vấn danh sách một module, bằng quyền người xem; không xem được ⇒ None (phần đó không hiện)."""
    try:
        page = await ctx.call(query)
    except (Denied, NotFound):
        return None
    return list((page or {}).get("rows") or [])


@m.query("plugin_apps", resource=None, title="Ứng dụng", category="core")
async def plugin_apps(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    return await _apps(ctx)


@m.query("my_skills", resource=None, title="Kỹ năng", category="core")
async def my_skills(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    from barista.kernel.guided_skills import cards
    guided = await cards(ctx)
    skills = await ai_skills.for_role(ctx.conn, ctx.p)
    tiles = [{"title": s["title"], "subtitle": s["when_to_use"], "badge": "Đang dùng", "tone": "green"} for s in skills]
    return ui.card("Kỹ năng", [*guided, ui.b_tiles(tiles, "Kỹ năng nghiệp vụ") if tiles else
                                ui.b_callout("info", "Vai của bạn chưa có kỹ năng nghiệp vụ",
                                             "Kỹ năng là cách trợ lý làm một việc hay gặp (soạn báo giá, đối soát…). Quản trị soạn hoặc bật thêm.")],
                   subtitle="Thiết lập quy trình của gói và xem kỹ năng trợ lý dùng khi trò chuyện" if guided else "Cách trợ lý làm những việc hay gặp của công ty",
                   actions=[ui.act("core.save_skill", "Soạn kỹ năng nghiệp vụ")])


@m.query("connections", resource=None, title="Kết nối", category="core")
async def connections(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = []
    sources = await _rows(ctx, "connectors.list")
    tiles = []
    for r in sources or []:
        label, tone = HEALTH.get(str(r.get("health") or "new"), HEALTH["new"])
        active = r.get("status") == "active"
        tiles.append({"title": r.get("label") or r.get("kind") or "", "subtitle": f"Nguồn dữ liệu · {r.get('kind') or ''}".rstrip(" ·"),
                      "badge": label if active else "Tạm dừng", "tone": tone if active else "gray", "module": "connectors",
                      "open": {"query": "connectors.list", "input": {}}})
    if tiles:
        blocks.append(ui.b_tiles(tiles, "Của công ty", rows=True))
    mine = await _personal(ctx) + [{"title": title, "subtitle": sub, "logo": logo, "badge": "Sắp có", "tone": "gray"} for title, sub, logo in PERSONAL]
    return ui.card("Kết nối", [ui.b_tiles(mine, "Của bạn", rows=True), *blocks],
                   subtitle="Tài khoản của bạn và nguồn dữ liệu của công ty đang nối vào Barista")


@m.query("ai_link", resource=None, title="Dùng Barista trong ChatGPT / Claude", category="core")
async def ai_link(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    n = await _my_ai_apps(ctx)
    how = (f"1. Mở phần kết nối (connector / MCP) của ChatGPT hoặc Claude.\n2. Thêm máy chủ MCP với địa chỉ `{_mcp_address()}`.\n"
           "3. Đăng nhập Barista và đồng ý. Ứng dụng AI chỉ đọc được những gì bạn đọc được; muốn ghi gì cũng chỉ thành đề xuất chờ bạn xác nhận trong Barista.")
    return ui.card("Dùng Barista trong ChatGPT / Claude", [
        ui.b_kpis([ui.kpi("Ứng dụng AI đang nối", n)]),
        ui.b_text(how, "Cách nối"),
    ], subtitle="Trợ lý AI của bạn đọc Barista bằng chính quyền của bạn",
        actions=[ui.act("core.disconnect_ai_apps", "Ngắt tất cả", style="destructive")] if n else [])


@m.command("disconnect_ai_apps", resource=None, title="Ngắt ChatGPT / Claude khỏi tài khoản", agent="deny", category="core",
           purpose="Thu hồi quyền của mọi ứng dụng AI (ChatGPT, Claude…) đang nối vào tài khoản của bạn ở công ty này.",
           irreversible=True, effect="Ứng dụng AI đã nối mất quyền ngay; muốn dùng lại phải nối và đồng ý lại.")
async def disconnect_ai_apps(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    gone = await ctx.exec("""UPDATE core.mcp_tokens SET revoked_at = now()
                             WHERE user_id = core.me() AND tenant_id = core.tenant() AND revoked_at IS NULL""")
    return {"revoked": gone, "summary": "Đã ngắt các ứng dụng AI khỏi tài khoản" if gone else "Không có ứng dụng AI nào đang nối"}


async def _personal(ctx: Ctx) -> list[dict[str, Any]]:
    """Bộ nối CÁ NHÂN (ADR 0293): một ô mỗi bộ nối mà người xem mở được trang của gói. Đã nối mà không còn mở được trang (đổi vai, gói tắt) ⇒ vẫn có ô, mở
    trang ngắt của lõi: thứ người ta tự nối thì họ luôn tự gỡ được."""
    on, have, out = await packs.enabled(ctx.conn, ctx.p.tenant_id) | registry.always_on(), await connectors.mine(ctx), []
    for key, kind in connectors.KINDS.items():
        page = registry.OPS.get(kind.cls.page) if kind.cls.personal else None
        got = have.get(key)
        usable = page is not None and registry.MODULE_PACK.get(kind.owner, "base") in on | {"base"} and executor.allowed(ctx.p, page)
        if page is None or not (usable or got):
            continue
        badge, tone = ("Nối", "accent") if got is None else ("Đang lỗi", "red") if got["failing"] else ("Đã nối", "green")
        out.append({"title": kind.cls.label, "subtitle": kind.cls.about, "logo": kind.cls.logo, "badge": badge, "tone": tone,
                    "open": {"query": kind.cls.page, "input": {}} if usable else {"query": "connectors.mine", "input": {"kind": key}}})
    return out


# tài khoản CÁ NHÂN sẽ nối được: mỗi người đăng nhập tài khoản của mình, trợ lý dùng bằng quyền người đó. Hiện để người dùng thấy chỗ; có bộ nối cá nhân thật
# (``_personal``) thì bỏ khỏi đây. (tên, mô tả, khoá biểu tượng)
PERSONAL = (("Gmail", "Đọc, tìm và soạn thư", "gmail"), ("Google Drive", "Tài liệu, bảng tính, slide", "gdrive"), ("Canva", "Thiết kế, ấn phẩm", "canva"))
ROW_BADGE = {"on": ("Đang dùng", "green"), "available": ("Thêm", "accent")}   # nhãn nút bên phải theo trạng thái; "locked" giữ nhãn của Store (vd "Cần …", "Liên hệ")
GROUPS = (("capability", "Có sẵn trong Barista"), ("industry", "Gói ngành"), ("company", "Riêng của công ty"))


async def _apps(ctx: Ctx) -> dict[str, Any]:
    admin = "admin.pack_store" in registry.OPS and executor.allowed(ctx.p, registry.OPS["admin.pack_store"])
    if admin:
        store = await ctx.call("admin.pack_store")
        tiles = [t for b in store.get("blocks", []) if b.get("type") == "tiles" for t in b.get("items", []) if t.get("state") and t.get("kind") != "core"]
        for t in tiles:
            t["badge"], t["tone"] = ROW_BADGE.get(t["state"], (t.get("badge"), "gray"))
        hint = "Bấm một ứng dụng để xem gồm gì và bật — bật kèm phần nó cần, cài sẵn vai, quyền, quy trình mặc định."
    else:
        on, hidden = await packs.enabled(ctx.conn, ctx.p.tenant_id), await packs.hidden(ctx.conn, ctx.p.tenant_id)
        tiles = []
        for k, pk in registry.PACKS.items():   # cả gói chưa bật (để biết còn gì) — chỉ xem, không mở trang bật gói
            if pk.kind == "core" or k in hidden:
                continue
            used = k in registry.always_on() or k in on
            tiles.append({"title": pk.title, "subtitle": pk.description, "badge": "Đang dùng" if used else "Chưa bật", "tone": "green" if used else "gray",
                          "module": registry.pack_module(k), "state": "on" if used else "available", "kind": pk.kind})
        hint = "Muốn thêm ứng dụng, nhờ quản trị bật."
    order = {"on": 0, "available": 1, "locked": 2}
    blocks = [ui.b_tiles(sorted(items, key=lambda t: order.get(t["state"], 3)), title, rows=True)
              for kind, title in GROUPS if (items := [t for t in tiles if t.get("kind") == kind])]
    names = await _my_ai_names(ctx)
    # ChatGPT / Claude của CHÍNH người xem (MCP): một dòng mỗi app cho dễ nhận, cùng trang hướng dẫn nối; số đang nối là tổng ứng dụng AI của người này
    outside = [{"title": title, "subtitle": f"Hỏi số liệu, soạn đề xuất trong Barista ngay từ {title}, bằng đúng quyền của bạn", "logo": logo,
                "badge": "Đã nối" if (on := any(w in nm for nm in names for w in words)) else "Nối", "tone": "green" if on else "accent",
                "open": {"query": "core.ai_link", "input": {}}}
               for title, logo, words in (("ChatGPT", "chatgpt", ("chatgpt", "openai")), ("Claude", "claude", ("claude", "anthropic")))]
    for r in await _rows(ctx, "connect.apps") or []:
        active = r.get("status") == "active"
        outside.append({"title": r.get("name") or "", "subtitle": "App của công ty gửi / nhận dữ liệu với Barista bằng khoá riêng", "module": "connect",
                        "badge": "Đang dùng" if active else "Đã thu hồi", "tone": "green" if active else "gray", "open": {"query": "connect.apps", "input": {}}})
    blocks.append(ui.b_tiles(outside, "App bên ngoài nối vào Barista", rows=True))
    return ui.card("Ứng dụng", blocks, subtitle=hint, icon="square.grid.2x2", actions=[ui.act("connect.install", "Thêm app bên ngoài")])


# PHÂN HỆ CHÍNH, luôn trên thanh bên cho MỌI vai (``fixed``), menu con như ChatGPT. Màn nào trống với người xem thì tự nói vì sao; phần của công ty chỉ hiện theo quyền.
m.workspace(Workspace("plugins", "Kết nối & kỹ năng", "puzzlepiece.extension", (
    Screen("plugin_apps", "Ứng dụng", "square.grid.2x2", "core.plugin_apps", tint="purple", pinnable=False,
           about="Ứng dụng có sẵn, gói ngành và app bên ngoài nối vào Barista (ChatGPT, Claude…); quản trị bấm vào để xem gồm gì và bật thêm."),
    Screen("connections", "Nguồn dữ liệu", "tray.and.arrow.down", "core.connections", tint="teal", pinnable=False,
           about="Barista lấy dữ liệu từ đâu: lịch riêng và tài khoản của bạn, nguồn dữ liệu của công ty (sheet, CRM cũ…)."),
    Screen("my_skills", "Kỹ năng", "sparkles", "core.my_skills", tint="orange", pinnable=False,
           about="Những việc trợ lý của bạn biết làm theo cách của công ty."),
), order=95, fixed=True))
