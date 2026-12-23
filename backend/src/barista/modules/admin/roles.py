"""Vai trò & ma trận quyền, ai thấy thông tin gì, cửa đổi quyền của nhà vận hành."""

import re
from collections.abc import Sequence
from typing import Any, Literal

from barista.api import Ctx, Input, Invalid, NoInput, NotFound, field, ui
from barista.kernel import operator_door, registry, screens, skill_specs
from barista.kernel.principal import ACTIONS
from barista.kernel.text import snake_from_name
from barista.modules.admin.base import ACTION_LABEL, SCOPE_LABEL, _enabled, _ensure_admin_remains, _role_ref, m

# ── Vai trò & quyền ──

@m.query("permissions", resource="core.admin", title="Vai trò & quyền")
async def permissions(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    roles = await ctx.all(
        """SELECT r.key, r.label, (SELECT count(*) FROM core.memberships mb WHERE mb.role = r.key AND mb.active) AS n
           FROM core.roles r ORDER BY r.label""")
    grants = await ctx.all("SELECT role, resource, scope, actions FROM core.grants")
    on = await _enabled(ctx)   # chỉ tài nguyên của gói công ty ĐANG BẬT: bản cài có nhiều gói ngành, công ty dịch vụ không cần thấy "Bảng hàng (dự án, căn)"
    shown = {res: label for res, label in registry.grantable().items()   # tài nguyên của nhà vận hành (0193) không thuộc màn của công ty
             if registry.MODULE_PACK.get(registry.RESOURCE_MODULE.get(res, ""), "base") in on}   # quyền của gói đang tắt vẫn giữ trong DB — bật lại là thấy
    # Mỗi vai một mục, vai có người lên trước, chỉ kê thứ ĐƯỢC làm (17/12: ma trận 12 vai × 25 tài nguyên phải kéo ngang trên điện thoại, ô trống
    # chiếm hết). Chạm một dòng ⇒ form Đặt quyền điền sẵn đúng vai + tài nguyên đó.
    secs = []
    for r in sorted(roles, key=lambda r: (-r["n"], r["label"])):
        mine = sorted((g for g in grants if g["role"] == r["key"] and g["resource"] in shown), key=lambda g: shown[g["resource"]])
        fields = [{**ui.field(shown[g["resource"]],
                              f"{SCOPE_LABEL[g['scope']]} · " + ", ".join(ACTION_LABEL[a] for a in ACTIONS if a in g["actions"]),
                              action=ui.act("admin.set_grant", "Đổi quyền", values={"role": r["key"], "resource": g["resource"],
                                                                                     "scope": g["scope"], "actions": list(g["actions"])})),
                   "code": g["resource"]}   # mã cho trợ lý / test — app chỉ vẽ nhãn
                  for g in mine]
        people = f"{r['n']} người" if r["n"] else "chưa ai"
        secs.append(ui.section(f"{r['label']} · {people}", fields, text=None if fields else "Chưa có quyền nào."))
    return ui.detail("Vai trò & quyền", secs,
                     subtitle="Mỗi vai kê những gì được làm; không ghi = không có quyền. Phạm vi = thấy dòng của ai; chạm một dòng để đổi.")


class UpsertRole(Input):
    key: str = field("Sửa vai có sẵn", "", options_query="admin.role_options", example="branch_manager", max_length=30, group="Thêm chi tiết",
                     placeholder="Vai mới — máy đặt mã từ tên", help="Chọn vai để đổi tên / quyền; để trống khi thêm vai mới")
    label: str = field("Tên hiển thị", example="Trưởng chi nhánh", max_length=60)
    copy_from: str = field("Sao quyền từ vai trò", "", options_query="admin.role_options", placeholder="Không sao quyền")
    entry: bool | None = field("Vai nhập môn", None, group="Thêm chi tiết", help="Mời người mới với vai này không cần chủ tài khoản duyệt")


async def _role_key(ctx: Ctx, inp: UpsertRole) -> str:
    """Mã vai: người chọn vai có sẵn thì dùng; thêm vai mới thì máy đặt từ tên (0225), không trùng vai nào."""
    if inp.key:
        return inp.key
    return snake_from_name(inp.label, {r["key"] for r in await ctx.all("SELECT key FROM core.roles")}, limit=30, letters_only=True)   # khoá vai chỉ [a-z_]


async def _role_access(ctx: Ctx, inp: UpsertRole) -> str | None:
    """Phải duyệt (0029): chép quyền sang vai (= cấp quyền); ĐỔI TÊN vai đang có (review 08/11 — nhãn là thứ người duyệt đọc trên phiếu: đổi
    "Giám đốc" thành "Nhân viên" rồi xin chuyển vai sẽ thành phiếu giả); đổi cờ vai nhập môn. Thêm vai mới chưa có quyền ⇒ chạy thẳng."""
    key = await _role_key(ctx, inp)
    cur = await ctx.one("SELECT label, entry FROM core.roles WHERE key = %s", (key,))
    out: list[str] = []
    if cur is not None and cur["label"] != inp.label:
        out.append(f"đổi tên vai [{key}] “{cur['label']}” → “{inp.label}”")
    if inp.entry is not None and inp.entry != bool(cur and cur["entry"]):
        out.append(f"vai [{key}] {'thành' if inp.entry else 'thôi là'} vai nhập môn")
    if inp.copy_from:
        rows = await ctx.all("SELECT resource, scope, actions FROM core.grants WHERE role = %s ORDER BY resource", (inp.copy_from,))
        out.append(f"vai [{key}] nhận quyền chép từ {await _role_ref(ctx, inp.copy_from)}: "
                   + (", ".join(f"{r['resource']} {r['scope']}:{'/'.join(r['actions'])}" for r in rows) or "(không có quyền nào)"))
    return "; ".join(out) or None


@m.command("upsert_role",
           purpose="Lập hoặc đổi tên vai trò để gán quyền theo đúng chức danh trong công ty.", reversible="Chạy lại lệnh với tên cũ (quyền đã chép sửa ở Đặt quyền)",
           resource="core.admin", action="manage", title="Thêm / sửa vai trò", sensitive=_role_access)
async def upsert_role(ctx: Ctx, inp: UpsertRole) -> dict[str, Any]:
    key = await _role_key(ctx, inp)
    was = await ctx.val("SELECT label FROM core.roles WHERE key = %s", (key,))
    await ctx.exec("INSERT INTO core.roles (key, label) VALUES (%s, %s) ON CONFLICT (tenant_id, key) DO UPDATE SET label = EXCLUDED.label",
                   (key, inp.label))
    if inp.entry is not None:
        await ctx.exec("UPDATE core.roles SET entry = %s WHERE key = %s", (inp.entry, key))
    if inp.copy_from:
        await ctx.exec(
            """INSERT INTO core.grants (role, resource, scope, actions)
               SELECT %s, resource, scope, actions FROM core.grants WHERE role = %s
               ON CONFLICT (tenant_id, role, resource) DO NOTHING""", (key, inp.copy_from))
    return {"role": key, "subject": {"label": f"{inp.label} [{key}]", "open": None},
            "changes": [{"label": "Tên vai trò", "before": was, "after": inp.label}] if was and was != inp.label else []}


class SetGrant(Input):
    role: str = field("Vai trò", options_query="admin.role_options")
    resource: str = field("Tài nguyên", options_query="admin.resource_options")
    scope: Literal["own", "unit", "team", "all"] = field("Phạm vi", "own", options=SCOPE_LABEL)
    actions: list[Literal["read", "write", "approve", "manage"]] = field(
        "Hành động", [], options=ACTION_LABEL, help="Bỏ chọn hết = thu hồi quyền")


async def _grant_access(ctx: Ctx, inp: SetGrant) -> str | None:
    if inp.resource not in registry.grantable():   # tài nguyên lạ / của nhà vận hành (0193): từ chối trước khi thành phiếu duyệt
        raise NotFound(f"Không có tài nguyên {inp.resource}")
    res = f"“{registry.RESOURCES.get(inp.resource, inp.resource)}” [{inp.resource}]"
    cur = await ctx.one("SELECT scope, actions FROM core.grants WHERE role = %s AND resource = %s", (inp.role, inp.resource))
    before = f"{cur['scope']}:{'/'.join(cur['actions'])}" if cur else "không có"
    if not inp.actions:
        return f"thu hồi quyền của vai {await _role_ref(ctx, inp.role)} trên {res} (đang: {before})"
    acts = [a for a in ACTIONS if a in inp.actions]
    return (f"vai {await _role_ref(ctx, inp.role)} · {res}: {SCOPE_LABEL[inp.scope]} [{inp.scope}] · "
            f"{', '.join(ACTION_LABEL[a] for a in acts)} [{'/'.join(acts)}] (đang: {before})")


async def _apply_grant(ctx: Ctx, inp: SetGrant) -> None:
    """Ghi một ô của ma trận quyền — MỘT chỗ kiểm cho lệnh của quản trị (sau duyệt) lẫn cửa nhà vận hành (0206)."""
    if inp.resource not in registry.grantable():   # tài nguyên của nhà vận hành (0193): công ty không cấp được — như không có
        raise NotFound(f"Không có tài nguyên {inp.resource}")
    if not await ctx.val("SELECT 1 FROM core.roles WHERE key = %s", (inp.role,)):
        raise NotFound(f"Không có vai trò {inp.role}")
    if inp.actions:
        await ctx.exec(
            """INSERT INTO core.grants (role, resource, scope, actions) VALUES (%s, %s, %s, %s)
               ON CONFLICT (tenant_id, role, resource) DO UPDATE SET scope = EXCLUDED.scope, actions = EXCLUDED.actions""",
            (inp.role, inp.resource, inp.scope, sorted(set(inp.actions), key=ACTIONS.index)))
    else:
        await ctx.exec("DELETE FROM core.grants WHERE role = %s AND resource = %s", (inp.role, inp.resource))
    await _ensure_admin_remains(ctx)


@m.command("set_grant",
           purpose="Cấp hoặc thu quyền của một vai trò trên một loại dữ liệu để đúng người làm đúng việc.", reversible="Chạy lại lệnh với phạm vi và hành động cũ",
           resource="core.admin", action="manage", title="Đặt quyền", sensitive=_grant_access)
async def set_grant(ctx: Ctx, inp: SetGrant) -> dict[str, Any]:
    cur = await ctx.one("SELECT scope, actions FROM core.grants WHERE role = %s AND resource = %s", (inp.role, inp.resource))
    await _apply_grant(ctx, inp)

    def show(scope: str, acts: Sequence[str]) -> str:
        return f"{SCOPE_LABEL[scope]} · " + ", ".join(ACTION_LABEL[a] for a in ACTIONS if a in acts)

    return {"role": inp.role, "resource": inp.resource,
            "subject": {"label": f"Vai {await _role_ref(ctx, inp.role)} · {registry.RESOURCES.get(inp.resource, inp.resource)}", "open": None},
            "changes": [{"label": "Quyền", "before": show(cur["scope"], cur["actions"]) if cur else "Không có",
                         "after": show(inp.scope, inp.actions) if inp.actions else "Không có"}]}


# ── Ai thấy thông tin gì (ADR 0239 phần 3): nhóm thông tin nhạy cảm gói khai (``Pack(info_groups=…)``) × vai — đọc / ghi CHÍNH ma trận quyền ──

INFO_LEVEL = {"none": "Không thấy", **SCOPE_LABEL}


def _info_group(key: str, on: set[str]) -> registry.InfoGroup:
    for _, g in registry.info_groups(on):
        if g.key == key:
            return g
    raise NotFound(f"Không có nhóm thông tin {key} (hoặc gói của nó chưa bật)")


def _screens_showing(g: registry.InfoGroup, on: set[str]) -> str:
    """Màn nào chứa nhóm thông tin này — tự sinh từ khai báo, không gõ tay (1.59): "(cả màn)" = truy vấn của màn đọc chính tài nguyên của nhóm (lớp 1:
    không có quyền ⇒ không có màn); "(khối)" = truy vấn khai ``info=`` gồm nhóm — phần khai ``needs=`` trên màn đó (ô số, cột, biểu đồ) bỏ / hiện theo
    quyền nhóm (lớp 3), cùng luật cho trợ lý và xuất Excel từ màn."""
    out: dict[str, str] = {}
    for w in screens.assemble():
        if w.pack and w.pack not in on:
            continue
        for s in w.screens:
            op = registry.OPS.get(s.query)
            if op is None or registry.MODULE_PACK.get(op.module, "base") not in on:
                continue
            how = "cả màn" if op.resource == g.resource else "khối" if {g.key, g.resource} & set(op.info) or s.query in g.shown_in else ""
            if how:
                out.setdefault(f"{w.title} › {s.title}", how)
    return "; ".join(f"{t} ({h})" for t, h in out.items())


# Hai màn CHỈ ĐỌC dưới đây dùng quyền xem Nhật ký (``core.audit``): chủ tài khoản / giám đốc DUYỆT mọi đổi quyền nên phải đọc được "ai thấy gì" và câu
# hỏi cấu hình mà không cần quyền quản trị người dùng; đổi vẫn là lệnh của quản trị (``core.admin`` manage) qua chuỗi duyệt đổi quyền.
@m.query("info_access", resource="core.audit", title="Ai thấy thông tin gì")
async def info_access(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Hàng = nhóm thông tin nhạy cảm của các gói đang bật; cột = vai của công ty; ô = phạm vi quyền ĐỌC tài nguyên của nhóm (đọc thẳng
    ``core.grants`` — không có bảng thứ hai). Cột "Áp ở đâu" nói đúng chỗ quyền đó được thực thi (rà Codex 0239 F2)."""
    on = await _enabled(ctx)
    roles = await ctx.all("SELECT r.key, r.label, (SELECT count(*) FROM core.memberships mb WHERE mb.role = r.key AND mb.active) AS n FROM core.roles r ORDER BY r.label")
    cell = {(g["role"], g["resource"]): g for g in await ctx.all("SELECT role, resource, scope, actions FROM core.grants")}
    rows = []
    for pack, g in registry.info_groups(on):
        row: dict[str, Any] = {"id": g.key, "group": g.label, "applies": g.applies, "pack": registry.pack_title(pack), "resource": g.resource,
                               "scopes": ", ".join(SCOPE_LABEL[x] for x in g.scopes), "screens": _screens_showing(g, on)}
        for r in roles:
            gr = cell.get((r["key"], g.resource))
            row[r["key"]] = SCOPE_LABEL[gr["scope"]] if gr and "read" in gr["actions"] else ""
        rows.append(row)
    # cột VAI ngay sau "Thông tin" — đó là câu trả lời của màn; phần giải thích (áp ở đâu, màn nào) xếp sau, khung hẹp không đẩy ma trận ra ngoài (rà 06/12)
    cols = [ui.col("group", "Thông tin", width=240)] + [ui.col(r["key"], f"{r['label']} ({r['n']})", width=130) for r in roles] + \
        [ui.col("applies", "Áp ở đâu", width=300), ui.col("screens", "Màn có thông tin này", width=320), ui.col("scopes", "Phạm vi nhóm này hiểu", width=200)]
    return ui.table(rows, cols, title="Ai thấy thông tin gì", limit=500, empty="Các gói đang bật chưa khai nhóm thông tin nhạy cảm nào",
                    note="Ô trống = vai đó không thấy. “Màn có thông tin này” tự sinh từ khai báo của màn: (cả màn) = không có quyền thì không có màn; (khối) = màn "
                         "vẫn mở, ô số / cột / biểu đồ của nhóm tự bỏ (kể cả số trong dòng, trợ lý, xuất Excel). Mỗi ô là quyền XEM của vai trên tài nguyên của nhóm, cùng ma trận ở “Vai trò & quyền” — đổi ở đây là "
                         "đổi ở đó, qua cùng chuỗi duyệt đổi quyền. Phạm vi áp cho mọi hành động của vai trên tài nguyên đó; quyền ghi / duyệt không đổi ở màn này.")


class SetInfoAccess(Input):
    group: str = field("Thông tin", options_query="admin.info_group_options")
    role: str = field("Vai trò", options_query="admin.role_options")
    level: Literal["none", "own", "unit", "team", "all"] = field("Vai này thấy", "none", options=INFO_LEVEL,
                                                                 help="Chỉ phạm vi nhóm thông tin này hiểu (cột cuối) — sổ cái chỉ có “Cả công ty”")


@m.query("info_group_options", resource="core.admin", title="Nhóm thông tin nhạy cảm")
async def info_group_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return [{"value": g.key, "label": g.label} for _, g in registry.info_groups(await _enabled(ctx))]


async def _info_grant(ctx: Ctx, inp: SetInfoAccess) -> SetGrant:
    """Ô "ai thấy" ⇒ đúng một lần ghi ô ma trận quyền: GIỮ hành động khác (ghi / duyệt / quản lý) của vai trên tài nguyên đó (rà Codex: màn thông tin
    chỉ chỉnh quyền xem, không ghi đè hành động khác); bỏ quyền xem khi vai còn hành động khác ⇒ từ chối (sửa ở Vai trò & quyền — tránh vai ghi mà không xem)."""
    g = _info_group(inp.group, await _enabled(ctx))
    if inp.level != "none" and inp.level not in g.scopes:
        raise Invalid(f"“{g.label}” chỉ có phạm vi: {', '.join(SCOPE_LABEL[x] for x in g.scopes)}")
    cur = await ctx.one("SELECT scope, actions FROM core.grants WHERE role = %s AND resource = %s", (inp.role, g.resource))
    others = [a for a in (cur["actions"] if cur else []) if a != "read"]
    if inp.level == "none":
        if others:
            raise Invalid(f"Vai này còn quyền {', '.join(ACTION_LABEL[a] for a in others)} trên “{g.label}” — bỏ ở “Vai trò & quyền” (không để vai ghi mà không xem)")
        return SetGrant(role=inp.role, resource=g.resource, scope=cur["scope"] if cur else "own", actions=[])
    return SetGrant(role=inp.role, resource=g.resource, scope=inp.level, actions=["read", *others])


async def _info_access_change(ctx: Ctx, inp: SetInfoAccess) -> str | None:
    return await _grant_access(ctx, await _info_grant(ctx, inp))


@m.command("set_info_access",
           purpose="Quyết định vai nào được xem nhóm thông tin nhạy cảm và ở phạm vi nào.", reversible="Chạy lại lệnh với mức xem cũ",
           resource="core.admin", action="manage", title="Đổi ai thấy thông tin", sensitive=_info_access_change, agent="deny",
           category="setup")
async def set_info_access(ctx: Ctx, inp: SetInfoAccess) -> dict[str, Any]:
    """Một ô của màn "Ai thấy thông tin gì" = một ô ma trận quyền (``_apply_grant`` — cùng kiểm, cùng chuỗi duyệt đổi quyền như ``set_grant``)."""
    grant = await _info_grant(ctx, inp)
    await _apply_grant(ctx, grant)
    g = _info_group(inp.group, await _enabled(ctx))
    return {"group": g.key, "role": inp.role, "level": inp.level,
            "summary": f"{await _role_ref(ctx, inp.role)} · {g.label}: {INFO_LEVEL[inp.level].lower()}"}


# ── Cửa nhà vận hành (0206): đổi quyền / tạo vai KHÔNG qua phiếu — chỉ ``python -m barista.operator`` (quyền hệ thống, có tên + lý do) ──

class OperatorGrant(SetGrant):
    by: str = operator_door.by_field()
    why: str = operator_door.why_field()


@m.command("operator_set_grant", resource=operator_door.RESOURCE, action="manage", title="Đặt quyền (nhà vận hành)", internal=True, agent="deny",
           category="setup")
async def operator_set_grant(ctx: Ctx, inp: OperatorGrant) -> dict[str, Any]:
    """Cùng kiểm như ``set_grant`` (tài nguyên cấp được, vai có thật, còn người quản trị), không thành phiếu duyệt: nhà vận hành thiết lập / vận hành
    công ty. Nhật ký ghi người vận hành + lý do + quyền trước / sau."""
    operator_door.require_who(inp)
    before = await _grant_access(ctx, inp)   # mô tả trước / sau như trên phiếu duyệt (kiểm tài nguyên trước khi ghi)
    await _apply_grant(ctx, inp)
    return {"role": inp.role, "resource": inp.resource, "summary": before}


class OperatorRoleTools(Input):
    by: str = operator_door.by_field()
    why: str = operator_door.why_field()


@m.command("operator_role_tools", resource=operator_door.RESOURCE, action="manage", title="Cài bộ công cụ trợ lý mặc định (nhà vận hành)", internal=True,
           agent="deny", category="setup")
async def operator_role_tools(ctx: Ctx, inp: OperatorRoleTools) -> dict[str, Any]:
    """Cài bộ công cụ trợ lý mặc định (0218 — ``Role.tools`` / ``Pack.tools`` của các gói đang bật) cho những vai CHƯA có bộ — công ty cài trước 0218
    không có dòng nào nên trợ lý chọn công cụ kiểu cũ. CHỈ phần này: không chạy lại ``install_defaults`` (sẽ thêm lại vai / quyền / đội mặc định mà
    công ty đã chỉnh). Vai đã có bộ (quản trị đã chọn) giữ nguyên — không thêm lại mục họ đã bỏ."""
    operator_door.require_who(inp)
    on = await _enabled(ctx)
    roles = {r["key"] for r in await ctx.all("SELECT key FROM core.roles")}
    have = {r["role"] for r in await ctx.all("SELECT key AS role FROM core.roles WHERE tools IS NOT NULL")}
    want: dict[str, list[str]] = {}
    for key, pk in registry.PACKS.items():
        if key not in on:
            continue
        for k, r in pk.roles.items():
            if r.tools:
                want.setdefault(k, []).extend(r.tools)
        for k, t in pk.tools.items():
            want.setdefault(k, []).extend(t)
    done: dict[str, int] = {}
    for k in sorted(want):
        if k in roles and k not in have:
            done[k] = (await ctx.call_system("core.default_role_tools", role=k, tools=list(dict.fromkeys(want[k]))))["added"]
    kept = sorted(have & set(want))
    return {"installed": done, "kept": kept,
            "summary": (f"Cài bộ công cụ cho {len(done)} vai: " + ", ".join(f"{k} ({n})" for k, n in done.items()) if done
                        else "Không vai nào cần cài") + (f"; giữ nguyên vai đã có bộ: {', '.join(kept)}" if kept else "")}


class OperatorSkills(Input):
    by: str = operator_door.by_field()
    why: str = operator_door.why_field()


@m.command("operator_skills", resource=operator_door.RESOURCE, action="manage", title="Cài kỹ năng trợ lý mặc định (nhà vận hành)", internal=True,
           agent="deny", category="setup")
async def operator_skills(ctx: Ctx, inp: OperatorSkills) -> dict[str, Any]:
    """Cài kỹ năng trợ lý mặc định (0198 — ``barista.api.skill`` trong ``Pack(records=…)`` của các gói đang bật) mà công ty CHƯA có — vd kỹ năng mới
    của gói sau khi phát hành cho công ty đã cài từ trước. CHỈ phần này: không chạy lại ``install_defaults`` (sẽ thêm lại vai / quyền / đội mặc định
    mà công ty đã chỉnh). Khoá công ty đã có — đã sửa, đang chờ duyệt hay đã NGỪNG — giữ nguyên, không ghi đè, không bật lại (``core.install_skill``)."""
    operator_door.require_who(inp)
    on = await _enabled(ctx)
    keys = [rec[1] for key, pk in sorted(registry.PACKS.items()) if key in on for rec in pk.records if rec[0] == skill_specs.INSTALL]
    added: list[str] = []
    kept: list[str] = []
    for k in keys:
        out = await ctx.call_system("core.install_skill", key=k)
        (added if out["added"] else kept).append(k)
    return {"installed": added, "kept": kept,
            "summary": (f"Cài {len(added)} kỹ năng: " + ", ".join(added) if added else "Không kỹ năng nào cần cài")
                       + (f"; giữ nguyên kỹ năng công ty đã có: {', '.join(kept)}" if kept else "")}


ROLE_KEY = re.compile(r"^[a-z_]{2,30}$")


class OperatorRole(Input):
    key: str = field("Mã vai trò", example="integration_feed", help="chữ thường không dấu, gạch dưới (2–30 ký tự)", max_length=30)
    label: str = field("Tên hiển thị", max_length=60)
    copy_from: str = field("Sao quyền từ vai trò", "", max_length=30)
    by: str = operator_door.by_field()
    why: str = operator_door.why_field()


@m.command("operator_create_role", resource=operator_door.RESOURCE, action="manage", title="Tạo vai trò (nhà vận hành)", internal=True, agent="deny",
           category="setup")
async def operator_create_role(ctx: Ctx, inp: OperatorRole) -> dict[str, Any]:
    """Vai MỚI (vai đã có ⇒ từ chối — đổi tên vai đang có là thay đổi người duyệt đọc trên phiếu, không làm ở đây). Không phải vai nhập môn. Vai tích
    hợp chỉ dùng làm khuôn cho app (``install-app --like-role``) vẫn là vai bình thường: gán cho người là đổi vai — qua chủ tài khoản như mọi lần (0029)."""
    operator_door.require_who(inp)
    key, label = inp.key.strip(), inp.label.strip()
    if not ROLE_KEY.match(key) or not label:
        raise Invalid("Mã vai: chữ thường không dấu và gạch dưới, 2–30 ký tự; cần tên hiển thị")
    if await ctx.val("SELECT 1 FROM core.roles WHERE key = %s", (key,)):
        raise Invalid(f"Đã có vai [{key}] — đặt quyền bằng set-grant")
    if inp.copy_from and not await ctx.val("SELECT 1 FROM core.roles WHERE key = %s", (inp.copy_from,)):
        raise NotFound(f"Không có vai trò {inp.copy_from}")
    await ctx.exec("INSERT INTO core.roles (key, label) VALUES (%s, %s)", (key, label))
    copied = 0
    if inp.copy_from:
        copied = await ctx.exec("""INSERT INTO core.grants (role, resource, scope, actions)
                                   SELECT %s, resource, scope, actions FROM core.grants WHERE role = %s""", (key, inp.copy_from))
    return {"role": key, "copied": copied, "summary": f"Vai [{key}] “{label}”" + (f", chép {copied} quyền từ [{inp.copy_from}]" if inp.copy_from else "")}
