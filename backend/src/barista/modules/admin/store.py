"""Chợ gói và mức dùng theo gói."""

from datetime import date
from typing import Any
from uuid import UUID

from barista.api import Ctx, Input, NoInput, NotFound, field, ui
from barista.api import __version__ as CORE_VERSION
from barista.kernel import alerts, clock, executor, loader, pack_art, pack_catalog, packs, plugins, registry
from barista.modules.admin.base import GrantQuery, _enabled, m, members_with_grant
from barista.modules.admin.install import _blockers, _default_line, _plan

# ── Chợ gói (0059): thẻ từng gói → xem gói gồm gì, bật sẽ thêm gì, rồi bật. App chỉ vẽ thẻ do server mô tả. ──

KIND_LABEL = {"core": "Lõi", "capability": "Ngành nào cũng dùng", "industry": "Theo ngành", "company": "Riêng công ty"}


def _pack_screens(pack: str) -> list[dict[str, Any]]:
    """Màn của gói = màn có truy vấn thuộc module của gói (đọc menu do server mô tả — không khai lại ở đây)."""
    from barista.workspaces import workspaces

    seen: dict[str, dict[str, Any]] = {}
    for w in workspaces():
        for sc in w.screens:
            if registry.MODULE_PACK.get(sc.query.split(".")[0]) == pack and sc.in_menu and registry.OPS[sc.query].kind == "query" \
                    and not registry.operator_command(sc.query):   # màn của nhà vận hành (0193) không giới thiệu cho khách
                seen.setdefault(sc.title, {"title": sc.title, "icon": sc.icon, "module": sc.query.split(".")[0]})
    return list(seen.values())


@m.query("pack_store", resource="core.admin", title="Gói & ứng dụng")
async def pack_store(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Mỗi gói một thẻ: đang bật / có sẵn / cần bật gói khác trước. Bấm thẻ ⇒ xem gói gồm gì và bật sẽ thêm gì (``admin.pack_info``)."""
    fixed = registry.always_on()
    on = await _enabled(ctx)
    tiles: dict[str, list[dict[str, Any]]] = {"core": [], "capability": [], "industry": [], "company": []}
    allowed_ = await packs.entitled(ctx.conn, ctx.p.tenant_id)
    hidden = await packs.hidden(ctx.conn, ctx.p.tenant_id)   # gói riêng của công ty khác không lên chợ (ADR 0233 D)
    for key, pk in registry.PACKS.items():
        if key in hidden:
            continue
        # gói cần mà công ty chưa bật thì bật KÈM (0157) — chỉ khi công ty chưa có quyền dùng gói cần đó thì mới "Cần …"
        no_right = [registry.pack_title(r) for r in registry.pack_order(key)[:-1] if r not in on and r not in allowed_]
        badge, tone = (("Luôn bật", "muted") if key in fixed else ("Đang bật", "ok") if key in on
                       else ("Liên hệ để mở", "muted") if key not in allowed_      # gói trả tiền: nhà cung cấp cấp quyền
                       else (f"Cần {', '.join(no_right)}", "muted") if no_right else ("Có sẵn", "accent"))
        # ``state``: trạng thái máy đọc (màn Ứng dụng xếp theo nó — ADR 0305), không đọc theo chữ trên nhãn
        state = "on" if key in on else "locked" if key not in allowed_ or no_right else "available"
        tiles[pk.kind].append(
            {"title": pk.title, "subtitle": pk.tagline or pk.description, "badge": badge, "tone": tone, "module": registry.pack_module(key), **pack_art.image(key),
             "open": {"query": "admin.pack_info", "input": {"pack": key}}, "state": state, "kind": pk.kind, "pack": key})
    titles = {"company": "Riêng của công ty bạn", "industry": "Nghiệp vụ theo ngành", "capability": "Năng lực dùng chung — ngành nào cũng dùng", "core": "Lõi"}
    # gói bán được nhưng CHƯA có mã trên bản cài (0163): chỉ thẻ chữ — không thao tác, không màn; bấm ⇒ trang mô tả (``admin.catalog_pack``)
    absent = [{"title": c.title, "subtitle": c.description, "badge": "Chưa có trên bản cài · Liên hệ", "tone": "warn",
               "open": {"query": "admin.catalog_pack", "input": {"pack": c.key}}} for c in pack_catalog.not_installed(set(registry.PACKS))]
    return ui.card("Gói & ứng dụng", [
        ui.b_callout("muted", "Bấm một gói để xem gồm gì và bật sẽ thêm gì",
                     "Lõi + gói là phần mềm chung; cấu hình là của công ty bạn. Bật gói ⇒ bật kèm gói nó cần và cài vai, quyền, đội, quy trình mặc định (chỉ thêm phần chưa có). "
                     "Tắt gói chỉ được khi không còn việc / tiền dở dang; dữ liệu giữ nguyên."),
        *(ui.b_tiles(tiles[k], titles[k]) for k in ("company", "industry", "capability", "core") if tiles[k]),
        *([ui.b_tiles(absent, "Gói khác của nhà cung cấp — chưa có trên bản cài này")] if absent else []),
        *([ui.b_tiles([{"title": "Ứng dụng đã kết nối", "subtitle": "Ứng dụng ngoài nối vào công ty bằng khoá riêng: quyền, webhook, thu hồi",
                        "badge": "Kết nối", "tone": "accent", "module": "connect", "open": {"query": "connect.apps", "input": {}}}],
                      "Ứng dụng kết nối từ xa")] if "connect.apps" in registry.OPS and executor.allowed(ctx.p, registry.OPS["connect.apps"]) else []),
        *(_usage_block(await _usage(ctx, 2)) if ctx.p.can("core.audit", "read") and ctx.p.has_scope("core.audit", "all") else [])],
        icon="square.stack.3d.up")


# ── Mức dùng theo gói (0163): người hoạt động + số lệnh + số lượt đọc, theo tháng — CHỈ số đếm, không nội dung ──

USAGE_MONTHS = 12   # trần số tháng trả về


def _months_back(n: int) -> list[date]:
    """``n`` tháng gần nhất (tháng hiện tại ở cuối), mỗi tháng là ngày mùng 1 (giờ công ty)."""
    t = clock.today()
    out = []
    for i in range(n - 1, -1, -1):
        idx = t.year * 12 + (t.month - 1) - i
        out.append(date(idx // 12, idx % 12 + 1, 1))
    return out


async def _usage(ctx: Ctx, months: int) -> dict[str, Any]:
    """Lệnh (``core.audit_log``, status ok, người thật) + lượt đọc (``core.usage_reads``) gộp theo (tháng, gói, kênh). Gói = gói của module trong tên lệnh
    (``registry.MODULE_PACK``); module không thuộc gói nào ⇒ nhóm "Lõi" (khoá ``""``). Kênh ``human`` = người bấm; ``agent`` = trợ lý làm thay (số riêng —
    không cộng vào người)."""
    months = max(1, min(months, USAGE_MONTHS))
    span = _months_back(months)
    mods, packs_ = list(registry.MODULE_PACK), list(registry.MODULE_PACK.values())
    rows = await ctx.all(
        """WITH mp AS (SELECT * FROM unnest(%(mods)s::text[], %(packs)s::text[]) AS t(module, pack)),
                ev AS (SELECT (date_trunc('month', a.at AT TIME ZONE core.tz()))::date AS month, coalesce(mp.pack, '') AS pack,
                              a.user_id, a.via, 1 AS commands, 0 AS reads
                       FROM core.audit_log a LEFT JOIN mp ON mp.module = split_part(a.command, '.', 1)
                       WHERE a.at >= (%(first)s::timestamp AT TIME ZONE core.tz()) AND a.status = 'ok' AND NOT a.system
                         AND a.user_id IS NOT NULL AND a.via IN ('human', 'agent')
                       UNION ALL
                       SELECT date_trunc('month', r.day)::date, r.pack, r.user_id, r.via, 0, r.queries
                       FROM core.usage_reads r WHERE r.day >= %(first)s)
           SELECT month, pack, via, count(DISTINCT user_id)::int AS users, sum(commands)::int AS commands, sum(reads)::int AS reads
           FROM ev GROUP BY month, pack, via""", {"mods": mods, "packs": packs_, "first": span[0]})
    table: dict[str, dict[str, dict[str, Any]]] = {}
    for r in rows:
        key = r["pack"] if r["pack"] in registry.PACKS else ""   # gói đã gỡ / module lạ ⇒ Lõi
        cell = table.setdefault(key, {}).setdefault(r["month"].isoformat()[:7], {"humans": 0, "commands": 0, "reads": 0, "assistant_users": 0,
                                                                                    "assistant_commands": 0, "assistant_reads": 0})
        if r["via"] == "human":
            cell["humans"] += r["users"]
            cell["commands"] += r["commands"]
            cell["reads"] += r["reads"]
        else:
            cell["assistant_users"] += r["users"]
            cell["assistant_commands"] += r["commands"]
            cell["assistant_reads"] += r["reads"]
    labels = [d.isoformat()[:7] for d in span]
    out = []
    for key in [*registry.PACKS, ""]:
        if key not in table:
            continue
        out.append({"pack": key or "core", "title": registry.pack_title(key) if key else "Lõi", "kind": registry.pack_kind(key) if key else "core",
                    "months": [{"month": mth, **table[key].get(mth, {"humans": 0, "commands": 0, "reads": 0, "assistant_users": 0,
                                                                       "assistant_commands": 0, "assistant_reads": 0})} for mth in labels]})
    return {"months": labels, "packs": out}


class UsageRange(Input):
    months: int = field("Số tháng", 6, ge=1, le=USAGE_MONTHS)


@m.query("pack_usage", resource="core.audit", min_scope="all", title="Mức dùng theo gói",
         description="Mỗi gói và mỗi tháng: số người hoạt động, số lệnh đã chạy, số lượt xem — tách người bấm và trợ lý. Chỉ số đếm của cả công ty, không nội dung.")
async def pack_usage(ctx: Ctx, inp: UsageRange) -> dict[str, Any]:
    """Quản trị xem gói nào đang được dùng thật. ``humans`` / ``commands`` / ``reads`` = người bấm; ``assistant_*`` = trợ lý làm thay (không cộng vào
    người). Người hoạt động = người có ít nhất một lệnh thành công HOẶC một lượt xem trong tháng ở gói đó. Cần quyền xem nhật ký cả công ty (RLS nhật ký theo quyền đó)."""
    return await _usage(ctx, inp.months)


def _usage_block(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Mục "Mức dùng" của Store: mỗi gói một dòng — tháng gần nhất + tháng trước; chữ do server dựng (app chỉ vẽ)."""
    cur, prev = (data["months"][-1], data["months"][-2] if len(data["months"]) > 1 else None)
    items = []
    for p in data["packs"]:
        by = {c["month"]: c for c in p["months"]}
        now, was = by[cur], by.get(prev) if prev else None
        sub = f"Tháng {cur[5:]}/{cur[:4]}: {now['humans']} người · {now['commands']} lệnh · {now['reads']} lượt xem"
        if now["assistant_commands"] or now["assistant_reads"]:
            sub += f" — trợ lý: {now['assistant_commands']} lệnh · {now['assistant_reads']} lượt xem"
        if was:
            sub += f" (tháng trước: {was['humans']} người · {was['commands']} lệnh)"
        items.append({"title": p["title"], "subtitle": sub, "badge": f"{now['humans']} người", "tone": "ok" if now["humans"] else "muted"})
    return [ui.b_list(items or [{"title": "Chưa có hoạt động nào trong các tháng gần đây", "tone": "muted"}], "Mức dùng (người bấm; trợ lý ghi riêng)")]


class CatalogRef(Input):
    pack: str = field("Gói", max_length=41)


class RequestPack(Input):
    pack: str = field("Gói", max_length=41, hidden=True)   # thẻ gói chưa cài điền sẵn — không ai gõ mã gói
    note: str = field("Ghi chú cho nhà cung cấp", "", max_length=500)


@m.command("request_pack",
           purpose="Xin nhà cung cấp mở một gói mà bản cài chưa có.", irreversible=True, effect="Gửi yêu cầu tới các quản trị và nhà cung cấp ngay; tin đã gửi không thu lại được.",
           resource="core.admin", action="manage", title="Yêu cầu mở gói", agent="deny")
async def request_pack(ctx: Ctx, inp: RequestPack) -> dict[str, Any]:
    """Quản trị xin nhà cung cấp mở một gói trong danh mục mà bản cài CHƯA có (0163): chỉ ghi yêu cầu (``core.pack_requests``, không giá, không bật gì),
    báo các quản trị khác của công ty + kênh nhà vận hành. Xin lại cùng gói ⇒ không thêm dòng. Gói đã cài thì không xin được (dùng Bật gói)."""
    c = next((e for e in pack_catalog.not_installed(set(registry.PACKS)) if e.key == inp.pack), None)
    if c is None:
        raise NotFound("Gói này không có trong danh mục chưa cài của bản cài")
    added = await ctx.exec("INSERT INTO core.pack_requests (pack, requested_by, note) VALUES (%s, core.me(), %s) ON CONFLICT DO NOTHING", (c.key, inp.note.strip()))
    if not added:
        return {"pack": c.key, "added": False, "summary": f"Đã gửi yêu cầu mở gói “{c.title}” trước đó — nhà cung cấp sẽ liên hệ"}
    admins = await members_with_grant(ctx, GrantQuery(resource="core.admin", action="manage", scope="all"))
    await ctx.notify([UUID(u) for u in admins], kind="system", title=f"Đã xin nhà cung cấp mở gói “{c.title}”",
                     body="Yêu cầu đã ghi nhận; nhà cung cấp sẽ liên hệ để thống nhất và cài gói vào bản cài.", key=f"pack_request:{c.key}")
    tenant = ctx.p.tenant_id
    ctx.after_commit(_tell_operator(tenant, c.key, c.title))
    return {"pack": c.key, "added": True, "summary": f"Đã gửi yêu cầu mở gói “{c.title}” — nhà cung cấp sẽ liên hệ"}


def _tell_operator(tenant: Any, key: str, title: str) -> Any:
    async def run() -> None:
        alerts.notice(tenant, f"pack_request:{tenant}:{key}", f"Công ty xin mở gói {key} ({title})")
    return run


@m.query("app_page", resource=None, title="Ứng dụng chưa bật", agent="deny")
async def app_page(ctx: Ctx, inp: CatalogRef) -> dict[str, Any]:
    """Trang một ứng dụng công ty CHƯA bật, cho người không quản trị: ứng dụng làm gì và nút xin bật."""
    pk = await _askable(ctx, inp.pack)
    return ui.card(pk.title, [ui.b_text(pk.description)], subtitle=pk.tagline, icon="square.grid.2x2",
                   actions=[ui.act("admin.ask_app", "Xin bật", {"pack": inp.pack}, "primary")])


async def _askable(ctx: Ctx, key: str) -> registry.Pack:
    if key not in registry.PACKS or key in await _enabled(ctx) or key in await packs.hidden(ctx.conn, ctx.p.tenant_id):
        raise NotFound("Ứng dụng này đang bật rồi, hoặc không có")
    return registry.PACKS[key]


@m.command("ask_app", resource=None, title="Xin bật ứng dụng", agent="deny", risk="low")
async def ask_app(ctx: Ctx, inp: CatalogRef) -> dict[str, Any]:
    """Nhân viên xin quản trị bật một ứng dụng: chỉ báo các quản trị, không bật gì."""
    pk = await _askable(ctx, inp.pack)
    admins = await members_with_grant(ctx, GrantQuery(resource="core.admin", action="manage", scope="all"))
    await ctx.notify([UUID(u) for u in admins], kind="system", title=f"{ctx.p.name} xin bật ứng dụng “{pk.title}”", body=pk.tagline or pk.description,
                     open={"query": "admin.pack_info", "input": {"pack": inp.pack}}, key=f"ask_app:{inp.pack}:{ctx.p.user_id}")
    return {"summary": f"Đã báo quản trị bật “{pk.title}”"}


@m.query("catalog_pack", resource="core.admin", title="Một gói chưa có trên bản cài")
async def catalog_pack(ctx: Ctx, inp: CatalogRef) -> dict[str, Any]:
    """Trang mô tả một gói trong danh mục mà bản cài CHƯA có mã (0163): chữ từ danh mục tĩnh, không nút bật / không màn / không thao tác."""
    c = next((e for e in pack_catalog.not_installed(set(registry.PACKS)) if e.key == inp.pack), None)
    if c is None:
        raise NotFound("Không có gói này trong danh mục")
    blocks: list[dict[str, Any]] = [
        ui.b_callout("warn", f"Chưa có trên bản cài · {KIND_LABEL.get(c.kind, '')}", c.description + ". Mã của gói không nằm trên máy chủ này — bật được sau khi nhà cung cấp cài vào bản cài.")]
    if c.summary:
        blocks.append(ui.b_text(c.summary, "Gói thêm gì"))
    facts = [f for f in (f"Phiên bản mới nhất: {c.version}" if c.version else "", f"Cần lõi: {c.requires_core}" if c.requires_core else "",
                         f"Cần gói: {', '.join(registry.pack_title(r) if r in registry.PACKS else r for r in c.requires)}" if c.requires else "") if f]
    if facts:
        blocks.append(ui.b_list([{"title": f} for f in facts], "Thông tin gói"))
    if c.modules:
        blocks.append(ui.b_list([{"title": t} for t in c.modules], "Phần của gói"))
    if c.roles:
        blocks.append(ui.b_list([{"title": t} for t in c.roles], "Vai đi kèm"))
    asked = await ctx.one("SELECT requested_at FROM core.pack_requests WHERE pack = %s", (c.key,))
    blocks.append(ui.b_callout("ok", "Đã gửi yêu cầu", "Nhà cung cấp đã nhận yêu cầu mở gói này và sẽ liên hệ.") if asked else
                  ui.b_callout("accent", "Liên hệ", "Bấm Yêu cầu mở gói để báo nhà cung cấp; phí và việc cài thống nhất sau."))
    return ui.card(c.title, blocks, subtitle="Chưa có trên bản cài này", icon="square.stack.3d.up",
                   actions=[] if asked else [ui.act("admin.request_pack", "Yêu cầu mở gói", {"pack": c.key}, "primary")])


class PackRef(Input):
    pack: str = field("Gói", options_query="admin.pack_options")


@m.query("pack_info", resource="core.admin", title="Một gói")
async def pack_info(ctx: Ctx, inp: PackRef) -> dict[str, Any]:
    """Xem TRƯỚC khi bật: màn hình của gói, các mục mặc định sẽ thêm (chưa từng cài), mục công ty đã gỡ (giữ nguyên), mẫu có bản mới (chỉ đề xuất)."""
    if inp.pack not in registry.PACKS or inp.pack in await packs.hidden(ctx.conn, ctx.p.tenant_id):
        raise NotFound("Không có gói này")
    from barista import presets

    label, desc = registry.pack_title(inp.pack), registry.PACKS[inp.pack].description
    on = await _enabled(ctx)
    logged = {(r["kind"], r["key"]): r["version"] for r in await ctx.all("SELECT kind, key, version FROM core.pack_installs")}
    # bật gói ⇒ bật KÈM gói nó cần mà chưa bật (0157): xem trước đúng như lúc bật — từng gói theo thứ tự, mục đã nằm ở gói trước thì không lặp ở gói sau
    extras = [p for p in registry.pack_order(inp.pack)[:-1] if p not in on]
    enabled_now, seen = set(on), set()
    per_pack: dict[str, list[presets.Item]] = {}
    plan: list[presets.Item] = []
    for p in ([*extras, inp.pack] if inp.pack not in on else [inp.pack]):
        enabled_now.add(p)
        items = await _plan(ctx, {p}, enabled_now)
        # dòng cấu hình của nhà vận hành (hạng trợ lý AI — 0193) vẫn cài, nhưng không hiện cho khách
        per_pack[p] = [i for i in items if (i.kind, i.key) not in logged and (i.kind, i.key) not in seen
                       and not (i.kind == "record" and registry.operator_command(i.data.get("command", "")))]
        seen |= {(i.kind, i.key) for i in per_pack[p]}
        if p == inp.pack:
            plan = items
    present = {("role", r["key"]) for r in await ctx.all("SELECT key FROM core.roles")} | {
        ("grant", f"{r['role']}|{r['resource']}") for r in await ctx.all("SELECT role, resource FROM core.grants")}
    todo = per_pack[inp.pack]
    removed = [i for i in plan if (i.kind, i.key) in logged and i.kind in ("role", "grant") and (i.kind, i.key) not in present]
    newer = [i for i in plan if i.kind == "flow" and logged.get((i.kind, i.key)) not in (None, i.version) and (i.kind, i.key) in logged]

    allowed = await packs.entitled(ctx.conn, ctx.p.tenant_id)
    no_right = [registry.pack_title(p) for p in extras if p not in allowed]
    fixed = inp.pack in registry.always_on()
    pk = registry.PACKS[inp.pack]
    screens = _pack_screens(inp.pack)
    home = plugins.homes(ctx).get(inp.pack) if inp.pack in on else None
    state = {"badge": "Luôn bật", "tone": "muted"} if fixed else {"badge": "Đang bật", "tone": "ok"} if inp.pack in on and not home else {}   # có nút Mở là đủ biết đang bật
    along = ", ".join(registry.pack_title(p) for p in (extras if inp.pack not in on else pk.requires))
    facts = [("Nhóm", KIND_LABEL.get(pk.kind, "")), ("Phiên bản", loader.outside_versions().get(inp.pack, CORE_VERSION)),
             ("Màn hình", str(len(screens)) if screens else ""), ("Sẽ bật kèm" if inp.pack not in on else "Dùng cùng", along)]
    blocks: list[dict[str, Any]] = [
        ui.b_tiles([{"title": label, "subtitle": pk.tagline, **state, "module": registry.pack_module(inp.pack), **pack_art.image(inp.pack),
                     **({"open": {"query": home, "input": {}}} if home else {})}], style="hero"),
        ui.b_tiles([{"title": v, "subtitle": k} for k, v in facts if v], style="facts")]
    if pictures := pack_art.shots(inp.pack):
        blocks.append(ui.b_tiles([{"title": f"Màn hình {n} của {label}", **p} for n, p in enumerate(pictures, 1)], style="shots"))
    blocks.append(ui.b_text(desc.rstrip(".") + "."))
    if screens:
        blocks.append(ui.b_tiles(screens, "Bên trong có gì", style="parts"))
    if todo:
        blocks.append(ui.b_list([_default_line(i) for i in todo], ("Khi bật sẽ thêm" if inp.pack not in on else "Mặc định mới chưa cài") + f" ({len(todo)})", folded=True))
    blocks += [ui.b_list([_default_line(i) for i in per_pack[p]], f"Bật kèm “{registry.pack_title(p)}” sẽ thêm ({len(per_pack[p])})", folded=True) for p in extras if per_pack[p]]
    if removed:
        blocks.append(ui.b_list([{**_default_line(i), "tone": "muted"} for i in removed], "Công ty đã gỡ — giữ nguyên, không cài lại", folded=True))
    if newer:
        blocks.append(ui.b_list([{**_default_line(i), "subtitle": "Có bản mới của mẫu — bấm Cập nhật để thêm phiên bản mới (hồ sơ đang mở giữ bản cũ)",
                                  "tone": "accent"} for i in newer], "Mẫu có bản mới"))
    blockers = await _blockers(ctx, inp.pack) if inp.pack in on and not fixed else []
    users = [p.title for k, p in registry.PACKS.items() if inp.pack in p.requires and k in on]
    if inp.pack in on and not fixed:
        if why := ([f"Gói đang bật cần nó: {', '.join(users)}"] if users else []) + blockers:
            blocks.append(ui.b_callout("warn", "Chưa tắt được", "Còn việc / tiền chưa xử lý — xử lý xong mới tắt được (dữ liệu không bị bỏ dở).", facts=why))
    actions = []
    if not fixed and inp.pack not in on and inp.pack not in allowed:
        blocks.insert(1, ui.b_callout("accent", "Liên hệ để mở gói", "Công ty chưa có quyền dùng gói này. Nhà cung cấp mở gói sau khi thống nhất "
                                                                     "phí — mở xong, bấm Bật ở đây."))
    elif not fixed and inp.pack not in on and no_right:
        blocks.insert(1, ui.b_callout("accent", "Liên hệ để mở gói kèm", f"Gói này cần bật kèm {', '.join(no_right)} nhưng công ty chưa có quyền dùng. "
                                                                         "Nhà cung cấp mở gói rồi bấm Bật ở đây — chưa bật gì cả."))
    elif not fixed and inp.pack not in on:
        actions.append(ui.act("admin.set_pack", "Bật", {"pack": inp.pack, "enabled": True}, "primary"))
    elif fixed and todo and inp.pack != "base":   # luôn bật: không bật / tắt, chỉ còn việc cài phần mặc định thiếu
        actions.append(ui.act("admin.set_pack", "Cài phần mặc định còn thiếu", {"pack": inp.pack, "enabled": True}, "primary"))
    elif inp.pack in on and not fixed:
        if todo:
            actions.append(ui.act("admin.set_pack", "Cài phần mặc định còn thiếu", {"pack": inp.pack, "enabled": True}, "primary"))
        if not (blockers or users):
            actions.append(ui.act("admin.set_pack", "Tắt", {"pack": inp.pack, "enabled": False}, "destructive"))
    actions += [ui.act("admin.upgrade_flow", f"Cập nhật mẫu “{i.data['name']}”", {"key": i.key}) for i in newer]
    return ui.card(label, blocks, icon="square.stack.3d.up", actions=actions)


class FlowKey(Input):
    key: str = field("Mẫu quy trình", hidden=True)


@m.command("upgrade_flow",
           purpose="Mẫu quy trình của gói có bản mới — cập nhật để hồ sơ mới chạy theo bản mới.", irreversible=True, effect="Thêm phiên bản mới của mẫu quy trình; hồ sơ đang mở giữ bản cũ, phiên bản đã thêm không gỡ được.",
           resource="core.admin", action="manage", title="Cập nhật mẫu quy trình lên bản mới của gói", agent="deny")
async def upgrade_flow(ctx: Ctx, inp: FlowKey) -> dict[str, Any]:
    """Mẫu quy trình gói vừa có bản mới ⇒ quản trị CHỌN cập nhật: thêm phiên bản mới (hồ sơ đang mở giữ bản cũ — luật phiên bản của flow)."""
    from barista import presets

    every = set(registry.PACKS)
    item = next((i for i in presets.plan(every, every, set(presets.roles())) if i.kind == "flow" and i.key == inp.key), None)
    if item is None:
        raise NotFound("Gói không có mẫu này")
    await ctx.call("flow.set_template", key=item.key, **item.data)
    await ctx.exec("""INSERT INTO core.pack_installs (kind, key, pack, version) VALUES ('flow', %s, %s, %s)
                      ON CONFLICT (tenant_id, kind, key) DO UPDATE SET version = EXCLUDED.version, installed_at = now()""",
                   (item.key, item.pack, item.version))
    return {"key": item.key, "summary": f"Đã cập nhật mẫu “{item.data['name']}” lên bản mới"}
