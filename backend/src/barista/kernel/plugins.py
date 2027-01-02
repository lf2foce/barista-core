"""ỨNG DỤNG (ADR 0305, thay phần chia nhóm của 0261) — mỗi gói là một ứng dụng, xem và bật như trên điện thoại. Một phân hệ, mỗi việc một tab:

* ĐANG DÙNG — lưới icon: bấm là mở phân hệ của gói. Người xem chỉ thấy ứng dụng họ mở được; quản trị thấy mọi gói đang bật (gói không có màn ⇒ mở trang gói).
* KHÁM PHÁ — mọi gói của bản cài kèm câu ngắn; quản trị bấm vào để xem gồm gì và bật. Thêm app Ở NGOÀI NỐI VÀO Barista: ChatGPT / Claude của chính người
  xem (MCP, 0093) và app của công ty gọi vào bằng khoá riêng (``connect``, 0140).
* NGUỒN DỮ LIỆU — chiều ngược lại, Barista NỐI RA: nguồn dữ liệu của công ty (``connectors``, 0244) và kết nối cá nhân (bộ nối khai ``personal``, 0293).
* KỸ NĂNG (``core.ai_skills``, 0198) — cách trợ lý làm một việc, theo vai người xem.
* CẬP NHẬT — module quản trị góp (``admin.instance_update``): phiên bản và nút cập nhật cả bộ.
Phần của công ty đọc bằng CHÍNH truy vấn của module đó và quyền người xem; không có quyền ⇒ phần đó không hiện."""

from typing import Any

from barista.config import settings
from barista.kernel import ai_skills, connectors, executor, oauth, pack_art, packs, registry, ui
from barista.kernel.core_ops import m
from barista.kernel.errors import Denied, NotFound
from barista.kernel.executor import Ctx
from barista.kernel.fields import Input, NoInput, field
from barista.kernel.screens import WORKSPACES, Screen, Workspace
from barista.kernel.text import fold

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
        blocks.append(ui.b_tiles(tiles, "Của công ty", style="rows"))
    mine = await _personal(ctx) + [{"title": title, "subtitle": sub, "logo": logo, "badge": "Sắp có", "tone": "gray"} for title, sub, logo in PERSONAL]
    return ui.card("Kết nối", [ui.b_tiles(mine, "Của bạn", style="rows"), *blocks],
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
ROW_BADGE = {"on": ("Đang dùng", "gray"), "available": ("Bật", "accent")}   # nhãn bên phải theo trạng thái; "locked" giữ nhãn của Store (vd "Cần …", "Liên hệ")
GROUPS = (("company", "Riêng của công ty"), ("industry", "Theo ngành"), ("capability", "Ngành nào cũng dùng"))
SETUP = ("Thiết lập", "Nâng cao")   # nhóm màn thiết lập: không phải màn đầu tiên người ta muốn thấy khi mở một ứng dụng


async def _packs(ctx: Ctx) -> list[dict[str, Any]]:
    """Ô của mọi gói (trừ lõi). Quản trị: dữ liệu của trang Store (đủ trạng thái được dùng hay chưa, bấm mở trang gói). Người khác: chỉ biết đang dùng hay chưa."""
    if "admin.pack_store" in registry.OPS and executor.allowed(ctx.p, registry.OPS["admin.pack_store"]):
        store = await ctx.call("admin.pack_store")
        return [t for b in store.get("blocks", []) if b.get("type") == "tiles" for t in b.get("items", []) if t.get("pack") and t.get("kind") != "core"]
    on, hidden = await packs.enabled(ctx.conn, ctx.p.tenant_id) | registry.always_on(), await packs.hidden(ctx.conn, ctx.p.tenant_id)
    return [{"title": pk.title, "subtitle": pk.tagline or pk.description, "module": registry.pack_module(k), **pack_art.image(k), "kind": pk.kind, "pack": k,
             "state": "on" if k in on else "available"} for k, pk in registry.PACKS.items() if pk.kind != "core" and k not in hidden]


def homes(ctx: Ctx) -> dict[str, str]:
    """Gói → truy vấn của màn mở ra khi bấm icon, theo đúng menu người này thấy: màn đầu của CHÍNH gói trong phân hệ của gói; phân hệ chỉ để gom màn của gói
    khác (Báo cáo quản trị) thì màn đầu phân hệ; gói không có phân hệ ⇒ màn đầu nó góp vào phân hệ khác hay bàn việc. Màn thiết lập đứng sau cùng. Xếp theo
    thứ tự menu (phân hệ chính của vai lên đầu), gói có phân hệ riêng đứng trước."""
    from barista.workspaces import manifest  # nạp muộn: workspaces đọc sổ đăng ký

    def pack_of(query: str) -> str:
        return registry.MODULE_PACK.get(query.split(".")[0], "base")

    menu = manifest(ctx.p, "")
    own: dict[str, str] = {}
    lent: dict[str, str] = {}
    for w in menu["workspaces"]:
        spec, screens = WORKSPACES[w["key"]], sorted(w["screens"], key=lambda s: s["group"] in SETUP)
        gathers = all(pack_of(s.query) != spec.pack for s in spec.screens)
        if first := next((s for s in screens if gathers or pack_of(s["query"]) == spec.pack), None):
            own.setdefault(spec.pack, first["query"])
    for s in [*sorted((s for w in menu["workspaces"] for s in w["screens"]), key=lambda s: s["group"] in SETUP), *menu["desk"]]:
        lent.setdefault(pack_of(s["query"]), s["query"])
    return own | {k: q for k, q in lent.items() if k not in own}


@m.query("plugin_apps", resource=None, title="Ứng dụng", category="core")
async def plugin_apps(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    at = homes(ctx)
    updates = await _updates(ctx)
    tiles = []
    for t in await _packs(ctx):
        goto = {"query": at[t["pack"]], "input": {}} if t["pack"] in at else t.get("open")
        if t["state"] == "on" and goto:
            tiles.append({**{k: v for k, v in t.items() if k not in ("badge", "tone")}, "open": goto, **({"dot": True} if t["pack"] in updates else {})})
    place = {k: n for n, k in enumerate(at)}
    tiles.sort(key=lambda t: (place.get(t["pack"], len(place)), t["title"]))
    return ui.card("Ứng dụng", [ui.b_tiles(tiles, style="home") if tiles else
                                ui.b_callout("muted", "Bạn chưa có ứng dụng nào", "Nhờ quản trị bật ứng dụng hoặc cấp quyền cho bạn.")], icon="square.grid.2x2")


async def _updates(ctx: Ctx) -> set[str]:
    """Gói có bản mới, theo đúng màn Cập nhật; người không xem được màn đó thì không có chấm đỏ."""
    if (op := registry.OPS.get("admin.instance_update")) is None or not executor.allowed(ctx.p, op):
        return set()
    page = await ctx.call("admin.instance_update")
    return {t["pack"] for b in page["blocks"] if b["type"] == "tiles" for t in b["items"] if t.get("dot")}


class FindApp(Input):
    q: str = field("Tìm ứng dụng", "", max_length=80)


@m.query("app_store", resource=None, title="Khám phá", category="core")
async def app_store(ctx: Ctx, inp: FindApp) -> dict[str, Any]:
    word = fold(inp.q)
    order = {"available": 0, "locked": 1, "on": 2}

    def found(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [t for t in items if word in fold(f"{t['title']} {t.get('subtitle', '')}")]

    tiles = found(await _packs(ctx))
    for t in tiles:
        t["badge"], t["tone"] = ROW_BADGE.get(t["state"], (t.get("badge"), "gray")) if t.get("open") or t["state"] == "on" else ("Chưa bật", "gray")
    blocks = [ui.b_tiles(sorted(items, key=lambda t: order[t["state"]]), title, style="rows")
              for kind, title in GROUPS if (items := [t for t in tiles if t["kind"] == kind])]
    if outside := found(await _outside(ctx)):
        blocks.append(ui.b_tiles(outside, "App bên ngoài nối vào Barista", style="rows"))
    return ui.card("Khám phá", blocks or [ui.b_callout("muted", f"Không có ứng dụng nào khớp “{inp.q}”", "")],
                   subtitle="" if any(t.get("open") for t in tiles) or not tiles else "Muốn thêm ứng dụng, nhờ quản trị bật.",
                   icon="square.grid.2x2")


async def _outside(ctx: Ctx) -> list[dict[str, Any]]:
    """ChatGPT / Claude của CHÍNH người xem (MCP): một dòng mỗi app cho dễ nhận, cùng trang hướng dẫn nối; rồi app của công ty nối vào bằng khoá riêng."""
    names = await _my_ai_names(ctx)
    out = [{"title": title, "subtitle": f"Hỏi số liệu, soạn đề xuất trong Barista ngay từ {title}, bằng đúng quyền của bạn", "logo": logo,
            "badge": "Đã nối" if (on := any(w in nm for nm in names for w in words)) else "Nối", "tone": "green" if on else "accent",
            "open": {"query": "core.ai_link", "input": {}}}
           for title, logo, words in (("ChatGPT", "chatgpt", ("chatgpt", "openai")), ("Claude", "claude", ("claude", "anthropic")))]
    company = await _rows(ctx, "connect.apps")
    if company == []:   # người quản lý kết nối, công ty chưa nối app nào: một dòng dẫn tới chỗ thêm
        out.append({"title": "Phần mềm của công ty", "subtitle": "Cho phần mềm đang dùng gửi và nhận dữ liệu với Barista", "module": "connect",
                    "badge": "Nối", "tone": "accent", "open": {"query": "connect.apps", "input": {}}})
    for r in company or []:
        active = r.get("status") == "active"
        out.append({"title": r.get("name") or "", "subtitle": "App của công ty gửi / nhận dữ liệu với Barista bằng khoá riêng", "module": "connect",
                    "badge": "Đang dùng" if active else "Đã thu hồi", "tone": "green" if active else "gray", "open": {"query": "connect.apps", "input": {}}})
    return out


# PHÂN HỆ CHÍNH, luôn trên thanh bên cho MỌI vai (``fixed``). Màn nào trống với người xem thì tự nói vì sao; phần của công ty chỉ hiện theo quyền.
m.workspace(Workspace("plugins", "Ứng dụng", "square.grid.2x2", (
    Screen("plugin_apps", "Ứng dụng", "square.grid.2x2", "core.plugin_apps", tint="purple", pinnable=False, tab="Đang dùng",
           about="Những ứng dụng bạn đang dùng."),
    Screen("app_store", "Khám phá", "puzzlepiece.extension", "core.app_store", tint="blue", pinnable=False, tab_of="plugin_apps",
           about="Mọi ứng dụng có trên Barista, và app bên ngoài nối vào."),
    Screen("connections", "Nguồn dữ liệu", "tray.and.arrow.down", "core.connections", tint="teal", pinnable=False, tab_of="plugin_apps",
           about="Barista lấy dữ liệu từ đâu: lịch riêng và tài khoản của bạn, nguồn dữ liệu của công ty (sheet, CRM cũ…)."),
    Screen("my_skills", "Kỹ năng", "sparkles", "core.my_skills", tint="orange", pinnable=False, tab_of="plugin_apps",
           about="Những việc trợ lý của bạn biết làm theo cách của công ty."),
), order=95, fixed=True, page=True))
