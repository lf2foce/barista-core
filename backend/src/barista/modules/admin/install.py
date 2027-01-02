"""Bật / tắt gói cho công ty và các mặc định gói cài vào."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from barista.api import Ctx, Denied, Input, Invalid, NoInput, NotFound, field, ui
from barista.kernel import approvals, background, company_settings, executor, operator_door, packs, registry, sharing, vocab
from barista.kernel.principal import system_principal
from barista.modules.admin.base import ACTION_LABEL, SCOPE_LABEL, _enabled, _first_owner, _forget, _forget_vocab, m
from barista.modules.admin.settings import _setting_label

# ── Gói nghiệp vụ (quyết định 0045) — công ty dùng gói nào; tắt ⇒ menu, nút, công cụ trợ lý của gói đó biến mất, dữ liệu vẫn giữ ──

@m.query("packs", resource="core.admin", title="Gói nghiệp vụ")
async def packs_view(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    on = await packs.enabled(ctx.conn, ctx.p.tenant_id)
    fixed = registry.always_on()
    hidden = await packs.hidden(ctx.conn, ctx.p.tenant_id)   # gói riêng của công ty khác: như không có
    rows = []
    for key, pk in registry.PACKS.items():
        if key in hidden:
            continue
        label, desc = pk.title, pk.description
        mods = [registry.MODULES[m_] for m_, pk in registry.MODULE_PACK.items() if pk == key]
        needs = ", ".join(registry.pack_title(r) for r in pk.requires)
        rows.append({"id": key, "label": label, "status": "always" if key in fixed else ("on" if key in on else "off"),
                     "kind": pk.kind, "description": desc, "modules": ", ".join(mods), "needs": needs})
    about = await ctx.val("SELECT about FROM core.tenant_profile") or ""
    return ui.table(rows, [
        ui.col("label", "Gói"), ui.col("status", "Trạng thái", "badge", labels={"always": "Luôn bật", "on": "Đang dùng", "off": "Chưa bật"},
                                       tones={"always": "gray", "on": "green", "off": "orange"}),
        ui.col("kind", "Loại", "badge", labels={"core": "Lõi", "capability": "Năng lực dùng chung", "industry": "Nghiệp vụ ngành", "company": "Riêng công ty"},
               tones={"core": "gray", "capability": "blue", "industry": "purple", "company": "orange"}),
        ui.col("description", "Gồm", width=420), ui.col("needs", "Bật kèm gói"), ui.col("modules", "Module"),
    ], title="Gói nghiệp vụ",
        note="Tắt một gói: dữ liệu vẫn giữ nguyên, chỉ ẩn màn / nút / công cụ của trợ lý và dừng việc tự động của gói đó. "
             f"Giới thiệu công ty cho trợ lý: “{about or 'chưa đặt'}”.")


@m.query("pack_options", resource="core.admin", title="Gói nghiệp vụ")
async def pack_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    """Gói bật / tắt được, nhãn người đọc. Dựng lúc hỏi (không lúc nạp module): gói ngoài nạp SAU admin nên danh sách dựng ở lúc nạp bị rỗng.
    Gói riêng công ty: bật từ thẻ gói, không lộ tên ở danh sách chọn chung."""
    hidden = await packs.hidden(ctx.conn, ctx.p.tenant_id)
    return [{"value": k, "label": v.title} for k, v in sorted(registry.PACKS.items(), key=lambda kv: kv[1].title)
            if k != "base" and v.kind != "company" and k not in hidden]


class SetPack(Input):
    pack: str = field("Gói", options_query="admin.pack_options")
    enabled: bool = field("Bật", True)


@m.command("set_pack",
           purpose="Bật hoặc tắt một gói nghiệp vụ cho công ty cho khớp phần việc công ty đang làm.", reversible="Bật / tắt lại gói (dữ liệu giữ nguyên; tắt chỉ được khi không còn việc dở dang)",
           resource="core.admin", action="manage", title="Bật / tắt gói nghiệp vụ", agent="deny")
async def set_pack(ctx: Ctx, inp: SetPack) -> dict[str, Any]:
    """Bật: bật KÈM các gói nó dựa vào mà công ty chưa bật (bắc cầu, gói được cần trước), mỗi gói cài phần mặc định còn thiếu của riêng nó, cùng một
    lần ghi; gói nào công ty chưa có quyền dùng (đích hay gói kèm) ⇒ từ chối cả đợt, không bật gì (0157). Tắt: chỉ khi không gói nào đang bật cần nó
    VÀ gói không còn việc / tiền dở dang (hợp đồng đang chạy, tiền chưa phân bổ, phiếu chờ…); dữ liệu giữ nguyên, bật lại là thấy lại. Trợ lý không
    bật / tắt thay. Gói luôn bật (``Pack(always_on=True)``): không tắt được; "bật" chỉ cài phần mặc định còn thiếu."""
    if inp.pack not in registry.PACKS or inp.pack == "base" or inp.pack in await packs.hidden(ctx.conn, ctx.p.tenant_id):
        raise Invalid("Gói không hợp lệ (gói Nền luôn bật)")   # gói riêng của công ty khác: cùng câu với gói không có — không lộ là nó tồn tại
    if inp.pack in registry.always_on():   # luôn bật (0157): không có dòng tenant_packs để thêm / xoá — bật = chỉ cài phần mặc định còn thiếu
        label = registry.pack_title(inp.pack)
        if not inp.enabled:
            raise Invalid(f"Gói “{label}” luôn bật cho mọi công ty — không tắt được")
        installed = await _install(ctx, [inp.pack])
        return {"pack": inp.pack, "enabled": True, "installed": installed, "menu": True,
                "summary": f"Gói “{label}” luôn bật" + (f" — {installed['summary']}" if installed["summary"] else "")}
    # khoá theo công ty TRƯỚC khi đọc: hai quản trị cùng lúc tắt "Bán hàng" và bật "Tài chính" ⇒ người sau thấy thay đổi của người trước
    # khoá ĐỘC QUYỀN trạng thái gói đã lấy ở cửa executor (packs.SWITCHES): chờ mọi lệnh ghi đang chạy xong, chặn lệnh mới tới khi đổi gói xong
    # ⇒ điều kiện chặn tắt (hợp đồng đang chạy…) kiểm trên dữ liệu không thể đổi giữa chừng
    on = await _enabled(ctx)   # đọc thẳng, không qua bộ nhớ đệm
    label = registry.pack_title(inp.pack)
    if inp.enabled:
        allowed = await packs.entitled(ctx.conn, ctx.p.tenant_id)
        if inp.pack not in allowed:
            raise Invalid(f"Công ty chưa có quyền dùng gói “{label}” — liên hệ nhà cung cấp để mở gói")
        order = [p for p in registry.pack_order(inp.pack) if p not in on]   # gói được cần trước, gói đích cuối; đã bật hết ⇒ rỗng (chỉ cài phần thiếu)
        if no_right := [registry.pack_title(p) for p in order if p not in allowed]:
            raise Invalid(f"Gói “{label}” cần bật kèm {', '.join(no_right)} nhưng công ty chưa có quyền dùng — liên hệ nhà cung cấp để mở gói. Chưa bật gói nào")
        done: dict[str, dict[str, Any]] = {}
        for p in order or [inp.pack]:
            await ctx.exec("INSERT INTO core.tenant_packs (pack, enabled_by) VALUES (%s, core.me()) ON CONFLICT DO NOTHING", (p,))
            # mỗi gói mang theo cấu hình mặc định (vai, quyền, đội, chuỗi duyệt, mẫu quy trình) — chỉ thêm phần còn thiếu (0059)
            done[p] = await _install(ctx, [p])
        ctx.after_commit(_forget(ctx.p.tenant_id))
        also = [p for p in done if p != inp.pack]
        extra = "; ".join(f"{registry.pack_title(p)}: {done[p]['summary']}" for p in also if done[p]["summary"])
        installed = done[inp.pack]
        return {"pack": inp.pack, "enabled": True, "installed": installed, "also_enabled": also, "menu": True,
                "summary": f"Bật gói “{label}”" + (f" (bật kèm: {', '.join(registry.pack_title(p) for p in also)})" if also else "")
                + (f" — {installed['summary']}" if installed["summary"] else "") + (f". Gói kèm — {extra}" if extra else "")}
    else:
        if users := [p.title for k, p in registry.PACKS.items() if inp.pack in p.requires and k in on]:
            raise Invalid(f"Không tắt được “{label}”: gói đang bật cần nó — {', '.join(users)}")
        if blockers := await _blockers(ctx, inp.pack):
            raise Invalid(f"Không tắt được “{label}” — còn việc / tiền chưa xử lý: {'; '.join(blockers)}")
        await ctx.exec("DELETE FROM core.tenant_packs WHERE pack = %s", (inp.pack,))
    ctx.after_commit(_forget(ctx.p.tenant_id))
    kept = [d.label for d in registry.DOCUMENTS.values() if not inp.enabled and registry.MODULE_PACK[d.module] == inp.pack]
    left = "" if not kept else ". Tài liệu cũ vẫn xem, tải và thu hồi được ở màn Tệp" if company_settings.on(ctx.p.settings, sharing.KEEP) else ". Tài liệu cũ bị khoá tới khi bật lại gói"
    # ``menu``: phân hệ / màn của gói vừa hiện ra hoặc ẩn đi ⇒ app tải lại thanh bên ngay (không bắt người dùng tải lại trang)
    return {"pack": inp.pack, "enabled": inp.enabled, "menu": True, "summary": f"{'Bật' if inp.enabled else 'Tắt'} gói “{label}”{left}"}


class InstallDefaults(Input):
    packs: list[str]


async def _install(ctx: Ctx, packs_: list[str]) -> dict[str, Any]:
    """Người bấm quyết BẬT GÓI NÀO (quyền quản trị, đã kiểm ở cửa); phần mặc định là lời khai của gói trong mã nguồn ⇒ cài bằng quyền hệ thống mang tên người
    bấm, như lúc tạo công ty (``seed.create_tenant``). Cài bằng quyền người bấm thì hụt: phiên của họ chưa có gói vừa bật, và chưa chắc họ giữ quyền
    của gói đó (vd quản trị bật Tài chính). Quyền mở rộng thẩm quyền của gói đã cài vẫn chờ chủ tài khoản (0059) — vòng cài giữ, không theo người chạy."""
    return await _as_system(ctx, "admin.install_defaults", {"packs": packs_})


async def _as_system(ctx: Ctx, command: str, inp: dict[str, Any]) -> dict[str, Any]:
    """Phần cài chạy bằng quyền hệ thống mang tên người bấm, thấy đúng danh sách gói mà lượt ghi này vừa đổi (cửa ngoài đã kiểm quyền người bấm)."""
    with packs.changing(ctx.conn, frozenset(await _enabled(ctx))):
        return dict(await executor.invoke(ctx, command, inp, as_principal=system_principal(ctx.p.tenant_id, ctx.p.user_id), allow_internal=True, trusted=True))


async def _blockers(ctx: Ctx, pack: str) -> list[str]:
    """Điều kiện chặn tắt gói (như khoá ngoại RESTRICT): gom ``<module>.pack_blockers`` của mọi module thuộc gói — còn hợp đồng đang chạy, tiền
    chưa xử lý, phiếu đang chờ… Module tự khai (``Module.pack_blockers``), lõi không biết ngành."""
    out: list[str] = []
    # lõi: phản ứng của gói với sự kiện ĐÃ xảy ra mà chưa chạy (vd lập hoá đơn phí sau khi ký) — tắt lúc này là mất nghiệp vụ
    mine = [name for name, sub in registry.SUBSCRIBERS.items() if sub.pack == pack or pack in sub.needs]
    # "dead" (hết lượt thử) = CHƯA xử lý, không phải xong ⇒ cũng chặn; chỉ hết chặn khi chạy lại thành công hoặc quản trị bỏ qua có lý do
    if mine and (r := await ctx.one(f"""SELECT count(*) AS n, count(*) FILTER (WHERE d.status = 'dead' OR d.attempts > 0) AS failing,
                                               count(*) FILTER (WHERE d.status = 'pending' AND {background.HELD_DELIVERIES_SQL}) AS held
                                        FROM core.deliveries d WHERE d.status IN ('pending', 'dead') AND d.subscriber = ANY(%s)""",
                                    (*background.held_subscribers(), mine))) and r["n"]:
        out.append(f"{r['n']} phản ứng của gói với sự kiện đã xảy ra chưa chạy xong"
                   + (f" ({r['failing']} đang lỗi / hết lượt thử — Quản trị › Sự kiện lỗi: chạy lại, hoặc bỏ qua có lý do)" if r["failing"]
                      else f" ({r['held']} đang giữ chờ vì việc tự chạy của nó đang tắt — Quản trị › Việc tự chạy: bật lại để chạy nốt)" if r["held"]
                      else " (đợi vài giây rồi thử lại)"))
    for mod, pk in registry.MODULE_PACK.items():
        if pk == pack and registry.get(f"{mod}.pack_blockers") is not None:
            # quyền hệ thống KHÔNG mang ảnh chụp gói của phiên ⇒ gói kiểm theo DB (phiên nạp trước khi bật gói vẫn không bỏ sót điều kiện)
            # gói nền gọi bằng quyền hệ thống lõi dựng (``trusted`` — chỉ lõi / gói nền, 0130): điều kiện tắt gói là hợp đồng của lõi với mọi gói
            out += await executor.invoke(ctx, f"{mod}.pack_blockers", {}, as_principal=system_principal(ctx.p.tenant_id, ctx.p.user_id),
                                         allow_internal=True, trusted=True)
    return out


async def _plan(ctx: Ctx, new: set[str] | None = None, on: set[str] | None = None) -> list[Any]:
    """Phần mặc định của các gói ``new`` (None = mọi gói đang bật); ``on`` = giả định danh sách gói bật (xem trước ở Kho ứng dụng)."""
    from barista import presets

    on = on or await _enabled(ctx)
    return presets.plan(on if new is None else new & on, on, {r["key"] for r in await ctx.all("SELECT key FROM core.roles")})


async def _flow_exists(ctx: Ctx, key: str) -> bool:
    try:
        await ctx.call("flow.template", key=key)
        return True
    except (NotFound, Denied):
        return False


@m.command("install_defaults", resource="core.admin", action="manage", title="Cài cấu hình mặc định của gói", internal=True, agent="deny")
async def install_defaults(ctx: Ctx, inp: InstallDefaults) -> dict[str, Any]:
    """Cài phần mặc định đi kèm các gói (``barista/presets.py``) theo NHẬT KÝ cài (``core.pack_installs``): mục chưa từng cài ⇒ thêm (công ty đã có
    sẵn cùng khoá ⇒ giữ của công ty) và ghi nhật ký; mục ĐÃ từng cài ⇒ bỏ qua dù công ty đã xoá / sửa — bật lại gói không khôi phục quyết định của
    công ty. Mẫu quy trình không cài được (vd công ty đổi tên đội) ⇒ bỏ qua, nói lý do, lần sau thử lại.
    Đây là đường TẠO CÔNG TY / BẬT GÓI (người bấm đồng ý cả gói): gói vào công ty lần đầu nhận đủ, trừ quyền tiền / phân quyền trên gói đã có từ trước
    (0059). Bản mới của gói đang chạy đi đường khác (``admin.fill_defaults``, ADR 0304)."""
    from barista import presets

    # mỗi công ty có ít nhất MỘT pháp nhân mặc định (0099) — tên công ty; công ty nhiều pháp nhân thêm ở Quản trị › Pháp nhân
    await ctx.exec("""INSERT INTO core.legal_entities (code, name, is_default) SELECT 'CHINH', name, true FROM core.tenants WHERE id = core.tenant()
                      AND NOT EXISTS (SELECT 1 FROM core.legal_entities WHERE is_default)""")
    # cài phần nền ("base") kéo theo mặc định của gói luôn bật (0157): công ty mới và công ty có trước (seed --upgrade) đều nhận
    wanted = set(inp.packs) | (registry.always_on() if "base" in inp.packs else set())
    fresh = registry.pack_closure(wanted) - {r["pack"] for r in await ctx.all("SELECT DISTINCT pack FROM core.pack_installs")}   # gói vào công ty lần đầu
    mine = presets.roles()

    def hold(it: Any) -> bool:
        if presets.tier(it) != presets.OWNER or it.pack in fresh:
            return False
        return mine.get(it.data["role"], ("", ""))[1] not in fresh or presets.widens_authority(it.data["resource"], it.data["actions"])

    n, skipped, held, _ = await _install_items(ctx, await _plan(ctx, wanted | fresh), hold)
    if held:
        await _tell(ctx, held=held)
    # chủ tài khoản (0029): công ty chưa có ai đang hoạt động ⇒ gán theo quy tắc cố định — công ty mới lẫn công ty có trước (seed --upgrade)
    owners = await _first_owner(ctx)
    # vai nhập môn (0029): công ty chưa có vai nào được đánh dấu (công ty có trước 043, hoặc vai đã có trước khi gói cài) ⇒ đánh dấu theo gói
    await ctx.exec("UPDATE core.roles SET entry = true WHERE key = ANY(%s) AND NOT EXISTS (SELECT 1 FROM core.roles WHERE entry)",
                   (presets.entry_roles(),))
    return {**{k + "s": v for k, v in n.items()}, "owners": [str(u) for u in owners], "skipped": skipped, "held": held,
            "summary": _install_summary(n, skipped, held, [f"{len(owners)} chủ tài khoản"] if owners else [])}


INSTALL_LABELS = {"role": "vai", "team": "đội", "grant": "quyền", "chain": "chuỗi duyệt", "rule": "luật duyệt", "flow": "mẫu quy trình", "vocab": "từ vựng",
                  "setting": "cài đặt", "record": "dòng cấu hình"}


def _install_summary(n: dict[str, int], skipped: list[str], held: list[str], extra: list[str]) -> str:
    summary = ", ".join([*(f"{v} {INSTALL_LABELS[k]}" for k, v in n.items() if v), *extra])
    return (("cài thêm " + summary if summary else "") + ("; chưa cài " + "; ".join(skipped) if skipped else "")
            + (f"; {len(held)} quyền mới CHƯA cài, chờ chủ tài khoản quyết: " + "; ".join(held) if held else ""))


def _grant_line(d: dict[str, Any]) -> str:
    return f"{d['role']} → {d['resource']} ({'/'.join(d['actions'])})"


async def _install_items(ctx: Ctx, items: list[Any], hold: Callable[[Any], bool] = lambda it: False) -> tuple[dict[str, int], list[str], list[str], list[str]]:
    """Vòng cài DUY NHẤT của phần mặc định — bật gói, tự bổ sung khi nâng cấp, nút của quản trị, phiếu của chủ tài khoản, cửa vận hành dùng chung; ai được cài
    gì là việc của bên gọi (chọn ``items`` / ``hold``). Mục chưa có nhật ký ⇒ thêm (chỉ thêm, giữ của công ty), ghi nhật ký; mục gắn một vai công ty chưa có ⇒
    chờ vai, không ghi nhật ký. Trả (số đã thêm theo loại, mục bỏ qua kèm lý do, quyền bị giữ, "loại khoá" của mục đã thêm)."""
    from barista import presets

    logged = {(r["kind"], r["key"]) for r in await ctx.all("SELECT kind, key FROM core.pack_installs")}
    have_roles = {r["key"] for r in await ctx.all("SELECT key FROM core.roles")} | {i.key for i in items if i.kind == "role" and (i.kind, i.key) not in logged}
    n: dict[str, int] = dict.fromkeys(presets.KIND_ORDER, 0)
    skipped: list[str] = []
    held: list[str] = []
    done: list[str] = []
    root = await ctx.val("SELECT id FROM core.teams WHERE parent_id IS NULL ORDER BY created_at LIMIT 1")
    for it in items:
        if (it.kind, it.key) in logged or ((role := presets.needs_role(it)) and role not in have_roles):
            continue
        d = it.data
        if hold(it):
            held.append(_grant_line(d))
            continue   # không ghi nhật ký ⇒ còn hiện ở Phần mặc định chưa cài tới khi chủ tài khoản quyết
        if it.kind == "role":
            added = await ctx.exec("INSERT INTO core.roles (key, label, entry) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                                   (it.key, d["label"], bool(d.get("entry"))))
        elif it.kind == "team":
            added = await ctx.exec("INSERT INTO core.teams (code, name, kind, parent_id) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
                                   (it.key, d["name"], d["kind"], root))
        elif it.kind == "grant":
            added = await ctx.exec("INSERT INTO core.grants (role, resource, scope, actions) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
                                   (d["role"], d["resource"], d["scope"], d["actions"]))
        elif it.kind == "chain":
            added = await ctx.exec("INSERT INTO core.approval_chains (key, label, steps) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                                   (it.key, d["label"], Jsonb(d["steps"])))
        elif it.kind == "rule":
            if not await ctx.val("SELECT 1 FROM core.approval_chains WHERE key = %s", (d["chain"],)):
                skipped.append(f"luật duyệt {it.key}: công ty không còn chuỗi {d['chain']}")
                continue
            added = await ctx.exec("INSERT INTO core.approval_rules (command, chain) VALUES (%s, %s) ON CONFLICT DO NOTHING", (it.key, d["chain"]))
        elif it.kind == "vocab":   # nhãn mặc định của ngành (0124): công ty đã đặt nhãn cho khái niệm đó thì giữ của công ty
            added = await ctx.exec("INSERT INTO core.vocabulary (term, label, updated_by) VALUES (%s, %s, core.me()) ON CONFLICT DO NOTHING", (it.key, d["label"]))
            ctx.after_commit(_forget_vocab(ctx.p.tenant_id))
        elif it.kind == "setting":   # cài đặt công ty (0128): công ty đã đặt thì giữ của công ty
            added = await ctx.exec("INSERT INTO core.settings (key, enabled, updated_by) VALUES (%s, %s, core.me()) ON CONFLICT DO NOTHING",
                                   (it.key, d["enabled"]))
        elif it.kind == "record":   # cấu hình mặc định qua lệnh của module sở hữu (0153) — lệnh tự giữ dòng công ty đã có
            try:
                # lệnh cài mặc định là hợp đồng nội bộ khai ``callers=("admin", …)`` (vd hạng trợ lý AI — chính sách của nhà vận hành, 0193) ⇒ chạy bằng
                # quyền hệ thống: dữ liệu do gói khai, quản trị công ty bật gói vẫn nhận mặc định mà không cần (và không có) quyền sửa chính sách đó
                rec = registry.get(d["command"])
                async with ctx.conn.transaction():
                    got = await (ctx.call_system(d["command"], **d["input"]) if rec is not None and rec.internal and "admin" in rec.callers
                                 else ctx.call(d["command"], **d["input"]))
            except (Invalid, Denied, NotFound) as e:
                skipped.append(f"{it.key}: {e}")
                continue                           # không ghi nhật ký ⇒ lần bật / cài sau thử lại
            added = 1 if not isinstance(got, dict) or got.get("added", True) else 0
        else:
            added = 0
            if not await _flow_exists(ctx, it.key):
                try:
                    async with ctx.conn.transaction():
                        await ctx.call("flow.set_template", key=it.key, **d)
                    added = 1
                except (Invalid, Denied, NotFound) as e:
                    skipped.append(f"mẫu “{d['name']}”: {e}")
                    continue                       # không ghi nhật ký ⇒ lần bật / cài sau thử lại
        n[it.kind] += added
        if added:
            done.append(f"{it.kind} {it.key}")
        await ctx.exec("INSERT INTO core.pack_installs (kind, key, pack, version) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
                       (it.kind, it.key, it.pack, it.version if added else None))
    return n, skipped, held, done


async def _tell(ctx: Ctx, *, held: list[str], asks: int = 0) -> None:
    """Người phải quyết thấy việc của mình, không lặng im: quyền chờ ⇒ chủ tài khoản; phần đổi cách làm ⇒ quản trị. Một thông báo mỗi bộ việc."""
    where: dict[str, Any] = {"query": "admin.defaults_drift", "input": {}}
    if held:
        owners = [r["user_id"] for r in await ctx.all("SELECT user_id FROM core.memberships WHERE owner AND active")]
        await ctx.notify(owners, kind="system", title=f"{len(held)} quyền mới chờ chủ tài khoản",
                         body="Bản mới có quyền chạm tiền, phân quyền hoặc dữ liệu nhạy cảm nên không tự cài: " + "; ".join(held)
                              + ". Chưa cấp thì việc cần quyền đó chưa ai làm được.",
                         push="Có quyền mới chờ chủ tài khoản", open=where, key="held_grants:" + ",".join(sorted(held)))
    if asks:
        admins = [r["user_id"] for r in await ctx.all("""SELECT mb.user_id FROM core.memberships mb JOIN core.grants g ON g.tenant_id = mb.tenant_id AND g.role = mb.role
                                                         WHERE mb.active AND g.resource = 'core.admin' AND g.scope = 'all' AND 'manage' = ANY(g.actions)""")]
        await ctx.notify(admins, kind="system", title=f"Bản mới có {asks} mục chờ quản trị duyệt",
                         body="Vai, luật duyệt, mẫu quy trình hoặc quyền mới. Công ty vẫn chạy như trước tới khi duyệt.",
                         push="Bản mới có mục chờ duyệt", open=where, key=f"new_defaults:{asks}")


async def _defaults_current(ctx: Ctx, items: list[Any]) -> Any:
    """Ảnh chụp cấu hình công ty cho ``presets.drift`` (chỉ đọc). Mẫu quy trình nằm ở module quy trình ⇒ hỏi qua ``flow.template`` (chỉ mẫu chưa có nhật ký)."""
    from barista import presets

    logged = {(r["kind"], r["key"]) for r in await ctx.all("SELECT kind, key FROM core.pack_installs")}
    flows = {i.key for i in items if i.kind == "flow" and (i.kind, i.key) not in logged and await _flow_exists(ctx, i.key)}
    return presets.Current(
        logged=logged,
        roles={r["key"] for r in await ctx.all("SELECT key FROM core.roles")},
        teams={r["code"] for r in await ctx.all("SELECT code FROM core.teams")},
        grants={(r["role"], r["resource"]): (r["scope"], set(r["actions"]))
                for r in await ctx.all("SELECT role, resource, scope, actions FROM core.grants")},
        chains={r["key"]: r["steps"] for r in await ctx.all("SELECT key, steps FROM core.approval_chains")},
        rules={r["command"]: r["chain"] for r in await ctx.all("SELECT command, chain FROM core.approval_rules")},
        settings=await company_settings.values(ctx.conn, ctx.p.tenant_id),
        vocab={r["term"] for r in await ctx.all("SELECT term FROM core.vocabulary")}, flows=flows)


async def _gaps(ctx: Ctx) -> tuple[list[Any], list[Any]]:
    """(kế hoạch mặc định của mọi gói đang bật, chỗ công ty khác kế hoạch) — MỘT danh sách cho màn, các nút, bước nâng cấp và cửa vận hành."""
    from barista import presets

    items = await _plan(ctx)
    return items, presets.drift(items, await _defaults_current(ctx, items))


def _pick(items: list[Any], gaps: list[Any]) -> list[Any]:
    want = {(g.kind, g.key) for g in gaps}
    return [it for it in items if (it.kind, it.key) in want]


async def _bring_required(ctx: Ctx) -> list[str]:
    """Bản mới của một gói ĐANG BẬT có thể đòi thêm gói khác (``Pack(requires=)``); thiếu gói đó thì màn của nó ẩn hết khỏi menu. Bật bù như lúc bấm bật gói:
    gói đang dùng thì có quyền dùng gói nó cần. Trả các gói vừa bật, gói được cần đứng trước."""
    on = await _enabled(ctx)
    more = list(dict.fromkeys(p for k in sorted(on) for p in registry.pack_order(k) if p not in on))
    for p in more:
        await ctx.exec("INSERT INTO core.tenant_packs (pack, enabled_by) VALUES (%s, core.me()) ON CONFLICT DO NOTHING", (p,))
    if more:
        ctx.after_commit(_forget(ctx.p.tenant_id))
    return more


@m.command("fill_defaults", resource="core.admin", action="manage", title="Bổ sung phần mặc định sau nâng cấp", internal=True, agent="deny")
async def fill_defaults(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Bước cuối của một lần nâng cấp, cho từng công ty (ADR 0304): bật bù gói mà bản mới của gói đang dùng đòi thêm, cài phần chỉ thêm lựa chọn (mức
    ``auto``), rồi báo người phải quyết phần còn lại. Không vai, quyền, luật duyệt, quy trình, kỹ năng nào vào công ty ở đây, kể cả của gói vừa bật bù."""
    from barista import presets

    more = await _bring_required(ctx)
    with packs.changing(ctx.conn, frozenset(await _enabled(ctx))):   # phần mặc định của gói vừa bật bù chạy được ngay trong lượt này
        items, gaps = await _gaps(ctx)
        n, skipped, _, done = await _install_items(ctx, _pick(items, [g for g in gaps if g.status == presets.PENDING[presets.AUTO]]))
    asks, held = [g for g in gaps if g.status == "missing"], [_grant_line(g.data) for g in gaps if g.status == "held"]
    await _tell(ctx, held=held, asks=len(asks))
    return {"installed": done, "skipped": skipped, "asks": len(asks), "held": held, "also_enabled": more,
            "summary": _install_summary(n, skipped, [], [f"gói {registry.pack_title(p)} (gói đang dùng cần)" for p in more])}


DRIFT_STATUS = {"auto": "Tự bổ sung", "missing": "Chờ quản trị duyệt", "held": "Chờ chủ tài khoản", "changed": "Công ty đổi khác"}


async def _shown_gaps(ctx: Ctx) -> list[Any]:
    """Dòng cấu hình của nhà vận hành (hạng trợ lý AI — 0193) không hiện cho khách."""
    _, gaps = await _gaps(ctx)
    return gaps if ctx.p.system else [g for g in gaps if not (g.kind == "record" and registry.operator_command(g.data.get("command", "")))]


async def waiting(ctx: Ctx) -> int:
    """Số mục bản mới thêm vào còn chờ người của công ty duyệt."""
    return sum(g.status in ("missing", "held") for g in await _shown_gaps(ctx))


@m.query("defaults_drift", resource="core.admin", title="Phần mặc định chưa cài")
async def defaults_drift(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """CHỈ ĐỌC: phần mặc định của các gói đang bật (vai, quyền, đội, chuỗi / luật duyệt, cài đặt, mẫu quy trình…) đối chiếu với cấu hình công ty. Bốn tình
    trạng (``presets.drift``): hệ thống tự bổ sung · chờ quản trị duyệt · chờ chủ tài khoản · công ty đổi khác (chỉ báo). Nút gửi đúng các mục đang hiện.
    Báo cáo sau phát hành (``barista.defaults_report``) đọc đúng truy vấn này."""
    from barista import presets

    gaps = await _shown_gaps(ctx)
    order = {"held": 0, "missing": 1, "auto": 2, "changed": 3}
    rows = [{"id": f"{g.kind}|{g.key}", "kind": g.kind, "key": g.key, "item": _default_line(g)["title"], "type": ITEM_LABEL[g.kind],
             "pack": registry.pack_title(g.pack), "pack_key": g.pack, "status": g.status, "detail": g.detail, "waiting": g.waiting}
            for g in sorted(gaps, key=lambda g: (order[g.status], presets.KIND_ORDER.index(g.kind), g.pack, g.key))]
    ids = {k: [r["id"] for r in rows if r["status"] == k] for k in order}
    head = []
    if ids["missing"]:
        head.append(ui.b_callout("warn", f"{len(ids['missing'])} mục chờ quản trị duyệt", "Bản mới thêm vai, luật duyệt, mẫu quy trình hoặc quyền thường. "
                                 "Duyệt chỉ thêm đúng các mục dưới đây, không sửa chỗ công ty đã đổi.",
                                 actions=[ui.act("admin.install_missing_defaults", "Duyệt và cài", {"items": ids["missing"]}, style="primary")]))
    if ids["held"]:
        head.append(ui.b_callout("warn", f"{len(ids['held'])} quyền chờ chủ tài khoản", "Quyền chạm tiền, phân quyền hoặc dữ liệu nhạy cảm. Một phiếu cho cả nhóm; "
                                 "muốn cấp từng quyền thì vào Vai trò & quyền.",
                                 actions=[ui.act("admin.grant_held_defaults", "Xin chủ tài khoản cấp", {"items": ids["held"]}, style="primary")]))
    return ui.table(rows, [
        ui.col("item", "Mục", width=360), ui.col("type", "Loại"), ui.col("pack", "Gói"),
        ui.col("status", "Tình trạng", "badge", labels=DRIFT_STATUS, tones={"auto": "blue", "missing": "orange", "held": "red", "changed": "gray"}),
        ui.col("detail", "Chi tiết", width=320),
    ], title="Phần mặc định chưa cài", header=head or [ui.b_callout("ok", "Không có mục nào chờ duyệt", "")],
        empty="Không có khác biệt — cấu hình công ty khớp mặc định của các gói đang bật",
        kpis=[ui.kpi("Chờ quản trị", len(ids["missing"]), tone="orange" if ids["missing"] else "green"),
              ui.kpi("Chờ chủ tài khoản", len(ids["held"]), tone="red" if ids["held"] else None), ui.kpi("Công ty đổi khác", len(ids["changed"]))],
        note="“Công ty đổi khác” chỉ để biết, không nút nào ghi đè. “Tự bổ sung” chỉ thêm lựa chọn, hệ thống cài ở lần nâng cấp.")


class PendingItems(Input):
    items: list[str] = field("Các mục đang hiện", hidden=True, max_length=2000)


async def _wanted(ctx: Ctx, inp: PendingItems, status: str) -> tuple[list[Any], list[Any]]:
    """Mục người bấm ĐÃ THẤY (nút gửi khoá) và lúc chạy vẫn đang ở đúng tình trạng đó — máy chủ không cài thêm mục nào ngoài danh sách."""
    items, gaps = await _gaps(ctx)
    seen = set(inp.items)
    gaps = [g for g in gaps if g.status == status and f"{g.kind}|{g.key}" in seen]
    return items, gaps


@m.command("install_missing_defaults",
           purpose="Duyệt phần mặc định bản mới thêm vào (vai, đội, luật duyệt, mẫu quy trình, kỹ năng, quyền thường) cho công ty.", irreversible=True,
           effect="Thêm đúng các mục đang hiện; chỗ công ty đã đổi giữ nguyên. Phần đã thêm muốn bỏ phải gỡ từng mục.",
           resource="core.admin", action="manage", title="Duyệt phần mặc định của bản mới", agent="deny")
async def install_missing_defaults(ctx: Ctx, inp: PendingItems) -> dict[str, Any]:
    """Người bấm (trợ lý không làm thay): cài đúng các mục "chờ quản trị duyệt" đang hiện. Quyền chờ chủ tài khoản và chỗ công ty đã đổi không bị đụng."""
    out = await _as_system(ctx, "admin.apply_defaults", {"items": inp.items, "status": "missing"})
    ctx.after_commit(_forget(ctx.p.tenant_id))
    return {**out, "summary": out["summary"] or "Không còn mục nào chờ duyệt — không thêm gì"}


async def _held_text(ctx: Ctx, inp: PendingItems) -> str | None:
    """Phiếu gửi chủ tài khoản liệt kê ĐỦ từng quyền sẽ cấp (nhãn và mã vai, tài nguyên, phạm vi, hành động) — như phiếu của Đặt quyền."""
    from barista.modules.admin.roles import SetGrant, _grant_access

    _, gaps = await _wanted(ctx, inp, "held")
    if not gaps:
        raise Invalid("Không còn quyền nào trong danh sách đang chờ — tải lại màn")
    return "; ".join([str(await _grant_access(ctx, SetGrant(**g.data))) for g in gaps])


@m.command("grant_held_defaults", purpose="Cấp các quyền bản mới cần (chạm tiền, phân quyền, dữ liệu nhạy cảm) để việc mới có người làm.",
           reversible="Thu từng quyền ở Quản trị › Vai trò & quyền", resource="core.admin", action="manage", title="Cấp quyền của bản mới", agent="deny",
           sensitive=_held_text, auto_default=True)
async def grant_held_defaults(ctx: Ctx, inp: PendingItems) -> dict[str, Any]:
    """Một phiếu cho cả nhóm quyền "chờ chủ tài khoản" đang hiện, đi đúng chuỗi "Thay đổi quyền truy cập" như ``admin.set_grant`` (0029). Công ty chưa có
    luật duyệt cho lệnh này ⇒ từ chối, không chạy thẳng."""
    await approvals.require_rule(ctx.conn, "admin.grant_held_defaults", "cấp quyền của bản mới")
    out = await _as_system(ctx, "admin.apply_defaults", {"items": inp.items, "status": "held"})
    ctx.after_commit(_forget(ctx.p.tenant_id))
    return {**out, "summary": out["summary"] or "Không còn quyền nào đang chờ — không cấp gì"}


class ApplyDefaults(PendingItems):
    status: str


@m.command("apply_defaults", resource="core.admin", action="manage", title="Cài các mục đã duyệt", internal=True, agent="deny")
async def apply_defaults(ctx: Ctx, inp: ApplyDefaults) -> dict[str, Any]:
    """Phần chạy của hai nút trên: cài đúng các mục đã duyệt, rồi bổ sung phần ``auto`` vừa đủ điều kiện (vd hạng trợ lý của vai vừa thêm)."""
    items, gaps = await _wanted(ctx, inp, inp.status)
    n, skipped, _, done = await _install_items(ctx, _pick(items, gaps))
    if n["role"]:
        items, gaps = await _gaps(ctx)
        more, late, _, extra = await _install_items(ctx, _pick(items, [g for g in gaps if g.status == "auto"]))
        n, skipped, done = {k: v + more[k] for k, v in n.items()}, skipped + late, done + extra
    return {"installed": done, "skipped": skipped, "summary": _install_summary(n, skipped, [], [])}


class OperatorInstallDefaults(Input):
    kinds: list[str] = field("Loại", [], help="role / team / grant / chain / rule / flow / vocab / setting / record — trống = không lọc theo loại")
    only: list[str] = field("Chỉ các mục", [], help="khoá như báo cáo phần mặc định in ra (vd <lệnh>:<khoá> của dòng cấu hình, "
                                                   "<vai>|<tài nguyên> của quyền) hoặc “loại khoá”")
    everything: bool = field("Cài mọi mục còn thiếu", False, help="như nút Cài phần còn thiếu — phải nói rõ, không mặc định")
    by: str = operator_door.by_field()
    why: str = operator_door.why_field()


@m.command("operator_install_defaults", resource=operator_door.RESOURCE, action="manage", title="Cài phần mặc định chưa cài (nhà vận hành)", internal=True,
           agent="deny", category="setup")
async def operator_install_defaults(ctx: Ctx, inp: OperatorInstallDefaults) -> dict[str, Any]:
    """Cài CÓ CHỌN LỌC phần mặc định chưa cài (cùng danh sách màn Quản trị › Phần mặc định chưa cài / ``barista.defaults_report``): chỉ mục thuộc loại
    ``kinds`` và / hoặc khoá ``only`` — không cấp gì ngoài phần được chọn; cùng vòng cài với nút Cài phần còn thiếu (``_install_items``: chỉ thêm, giữ
    chỗ công ty đã đổi, quyền mức chủ tài khoản vẫn chờ — nhà vận hành cấp những quyền đó bằng ``set-grant``). Không
    chạy phần đi kèm của ``install_defaults`` (pháp nhân, chủ tài khoản, vai nhập môn). Khoá ``only`` không có trong mặc định của các gói đang bật ⇒
    từ chối (gõ sai không được lặng im); khoá đã cài / công ty đã đổi ⇒ báo, không đụng."""
    from barista import presets

    operator_door.require_who(inp)
    if bad := sorted(set(inp.kinds) - set(presets.KIND_ORDER)):
        raise Invalid(f"Loại lạ: {', '.join(bad)} — chọn trong {', '.join(presets.KIND_ORDER)}")
    if not (inp.kinds or inp.only or inp.everything):
        raise Invalid("Chọn phần cần cài: --kind và / hoặc --only (cài hết mọi mục còn thiếu: --all)")
    items, gaps = await _gaps(ctx)

    def names(it: Any) -> set[str]:
        return {it.key, f"{it.kind}|{it.key}", f"{it.kind} {it.key}"}

    wanted = {x.strip() for x in inp.only if x.strip()}
    if unknown := sorted(wanted - {x for it in items for x in names(it)}):
        raise Invalid("Không có trong phần mặc định của các gói đang bật: " + "; ".join(unknown))
    open_ = {(g.kind, g.key) for g in gaps if g.status != "changed"}
    picked = [it for it in items if (not inp.kinds or it.kind in inp.kinds) and (not wanted or names(it) & wanted)]
    todo = [it for it in picked if (it.kind, it.key) in open_]
    not_open = [f"{it.kind} {it.key}" for it in picked if (it.kind, it.key) not in open_ and wanted and names(it) & wanted]
    n, skipped, held, done = await _install_items(ctx, todo, lambda it: presets.tier(it) == presets.OWNER)
    ctx.after_commit(_forget(ctx.p.tenant_id))
    summary = _install_summary(n, skipped, held, []) or "Không có mục nào được chọn còn thiếu — không thêm gì"
    return {"installed": done, "skipped": skipped, "held": held, "not_missing": not_open,
            "summary": summary + (f"; đã cài / công ty đã đổi (không đụng): {'; '.join(not_open)}" if not_open else "")}


@m.command("ensure_owner", resource="core.admin", action="manage", title="Gán chủ tài khoản đầu tiên", internal=True, agent="deny")
async def ensure_owner(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Công ty chưa có chủ tài khoản đang hoạt động ⇒ gán theo quy tắc của ``_first_owner`` (0029). Cho đường cấp thành viên ngoài executor
    (công ty khách do công ty dịch vụ tạo: thành viên tới SAU lần cài mặc định — ``kernel/tenancy.sync_members``)."""
    return {"owners": [str(u) for u in await _first_owner(ctx)]}


class MembersLeft(Input):
    user_ids: list[UUID] = field("Người", max_length=1000)


@m.command("members_left", resource="core.admin", action="manage", title="Báo người đã rời công ty", internal=True, agent="deny")
async def members_left(ctx: Ctx, inp: MembersLeft) -> dict[str, int]:
    """Thành viên bị gỡ / khoá NGOÀI ``update_member`` (công ty dịch vụ đổi người phụ trách — ``kernel/tenancy``) ⇒ cùng sự kiện nghỉ việc: token, link, kết nối cá
    nhân ở công ty này thu hồi như nhau."""
    for uid in inp.user_ids:
        ctx.emit("admin.member_deactivated", user_id=uid)
    return {"people": len(inp.user_ids)}
ITEM_LABEL = {"role": "Vai", "team": "Đội", "grant": "Quyền", "chain": "Chuỗi duyệt", "rule": "Luật duyệt", "flow": "Mẫu quy trình", "vocab": "Từ vựng",
              "setting": "Cài đặt", "record": "Cấu hình"}


def _default_line(i: Any) -> dict[str, Any]:
    """Một mục mặc định (``presets.Item`` / ``presets.Gap``) thành dòng đọc được: tên + loại."""
    from barista import presets

    d = i.data
    what = {"role": d.get("label"), "team": f"@{i.key} {d.get('name', '')}", "grant": f"{presets.role_label(d.get('role', ''))} — "
            f"{registry.RESOURCES.get(d.get('resource', ''), d.get('resource'))} ({', '.join(ACTION_LABEL.get(a) or a for a in d.get('actions', []))}, "
            f"{(SCOPE_LABEL.get(d.get('scope', '')) or '').lower()})",
            "chain": d.get("label"), "rule": f"{i.key} qua chuỗi {d.get('chain')}", "flow": d.get("name"),
            "vocab": f"{vocab.TERMS[i.key].meaning[:1].upper()}{vocab.TERMS[i.key].meaning[1:]} gọi là “{d.get('label')}”" if i.key in vocab.TERMS else "",
            "setting": f"{_setting_label(i.key)}: {'bật' if d.get('enabled') else 'tắt'}",
            "record": (f"Công cụ trợ lý của vai {presets.role_label(d['input']['role'])}: " + ", ".join(d["input"]["tools"])
                       if d.get("command") == presets.ROLE_TOOLS else str((d.get("input") or {}).get("label") or i.key))}[i.kind]
    return {"title": str(what), "badge": ITEM_LABEL[i.kind]}
