"""Người dùng, cây tổ chức, pháp nhân, nhóm chép từ nguồn ngoài."""

import re
from datetime import date
from typing import Any, Literal
from uuid import UUID

from barista.api import Ctx, Day, Event, ImportKey, Input, Invalid, NoInput, NotFound, field, today, ui
from barista.db import db
from barista.kernel import teams as team_tree
from barista.kernel.text import code_from_name
from barista.modules.admin.base import (
    TEAM_KINDS,
    _ensure_admin_remains,
    _ensure_owner_remains,
    _member_state,
    _role_is_admin,
    _role_ref,
    _team_id,
    _who,
    m,
)

# ── Người dùng ──

@m.query("users", resource="core.admin", title="Người dùng")
async def users(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    rows = await ctx.all(
        """SELECT u.id, u.email, u.name, u.phone, mb.role, r.label AS role_label, mb.owner, t.code AS team_code, t.name AS team,
                  coalesce(tm.is_lead, false) AS is_lead, mb.active, mb.created_at,
                  (SELECT string_agg(ot.name, ', ' ORDER BY ot.name) FROM core.team_members o JOIN core.teams ot ON ot.id = o.team_id
                   WHERE o.tenant_id = mb.tenant_id AND o.user_id = mb.user_id AND NOT o.is_home) AS other_teams,
                  idn.last_login_at, (idn.id IS NOT NULL) AS google_linked
           FROM core.memberships mb JOIN core.users u ON u.id = mb.user_id
           LEFT JOIN core.identities idn ON idn.user_id = u.id AND idn.provider = 'google'
           JOIN core.roles r ON r.tenant_id = mb.tenant_id AND r.key = mb.role
           LEFT JOIN core.team_members tm ON tm.tenant_id = mb.tenant_id AND tm.user_id = mb.user_id AND tm.is_home
           LEFT JOIN core.teams t ON t.id = tm.team_id
           ORDER BY mb.active DESC, t.code NULLS LAST, tm.is_lead DESC, u.name""")
    for r in rows:
        r["lead"] = "Trưởng" if r["is_lead"] else ""
        r["state"] = "active" if r["active"] else "inactive"
        r["google"] = "linked" if r.pop("google_linked") else "none"
        r["owner_badge"] = "Chủ tài khoản" if r["owner"] else ""
    header = []
    if (ctx.p.via == "human" and not ctx.p.system and not ctx.p.app_id and not ctx.p.seat_id and not ctx.p.link_ref
            and ctx.p.can("core.admin", "manage") and ctx.p.scope("core.admin") == "all"):
        missing = (await ctx.call("core.unmanaged_folders"))["folders"]
        if missing:
            header.append(ui.b_callout("warn", "Thư mục chung chưa có người quản lý",
                                       "Chọn thư mục rồi nhập email người thay. Người này được xem và chia sẻ cả nhánh.",
                                       actions=[ui.act("core.assign_folder_manager", f["name"], {"folder_id": str(f["id"])}) for f in missing]))
    active = sum(1 for r in rows if r["active"])
    owners = sum(1 for r in rows if r["active"] and r["owner"])
    return ui.table(rows, [
        ui.col("name", "Họ tên"), ui.col("email", "Email"), ui.col("role_label", "Vai trò"),
        ui.col("owner_badge", "", "badge", tones={"Chủ tài khoản": "purple"}),
        ui.col("team", "Đội chính"), ui.col("other_teams", "Đội khác"),
        ui.col("lead", "", "badge", tones={"Trưởng": "blue"}),
        ui.col("state", "Trạng thái", "badge", labels={"active": "Đang làm", "inactive": "Đã khoá"},
               tones={"active": "green", "inactive": "gray"}),
        ui.col("google", "Google", "badge", labels={"linked": "Đã liên kết", "none": "Chưa đăng nhập"}, tones={"linked": "blue", "none": "gray"}),
        ui.col("last_login_at", "Đăng nhập gần nhất", "datetime"),
    ], title="Người dùng", header=header, kpis=[ui.kpi("Đang hoạt động", active), ui.kpi("Đã khoá", len(rows) - active),
                                 ui.kpi("Chủ tài khoản", owners, tone="orange" if owners < 2 else None,
                                        hint="Chỉ có một chủ tài khoản: thay đổi quyền của người đó chạy không qua người duyệt thứ hai — "
                                             "giao thêm một người (Sửa người dùng › Chủ tài khoản)" if owners < 2 else "")],
        note="Đổi vai, quyền, luật duyệt, chủ tài khoản hoặc trưởng đội phải qua chủ tài khoản duyệt (người xin không tự duyệt)."
             + (" Công ty mới có MỘT chủ tài khoản — nên giao thêm người thứ hai." if owners < 2 else ""))


class Invite(Input):
    email: str = field("Email", kind="email", example="sale4@congty.vn", max_length=200)
    name: str = field("Họ tên", example="Trần Văn A", max_length=120)
    role: str = field("Vai trò", options_query="admin.role_options", example="sale")
    team_code: str = field("Đội", "", options_query="admin.team_options", example="KD-A")
    is_lead: bool = field("Trưởng đội", False)


async def _invite_access(ctx: Ctx, inp: Invite) -> str | None:
    """Mời người MỚI với vai NHẬP MÔN (``core.roles.entry`` — mặc định gói khai, công ty sửa), không làm trưởng ⇒ vận hành thường, chạy thẳng.
    Phải duyệt (0029) khi: vai không phải vai nhập môn hoặc có quyền quản trị (tài khoản mới với vai rộng / làm trưởng đội = thêm một người duyệt
    — review 08/11), làm trưởng đội; email ĐÃ là thành viên mà vai đổi / đang bị khoá / cờ trưởng đổi (kể cả mời lại vào đội khác làm mất cờ
    trưởng) — như sửa người dùng."""
    out: list[str] = []
    m = await _member_state(ctx, inp.email)
    if m is not None:
        if m["role"] != inp.role or not m["active"]:
            out.append(f"{'mở lại tài khoản, ' if not m['active'] else ''}vai {await _role_ref(ctx, m['role'])} → {await _role_ref(ctx, inp.role)}")
        if inp.team_code and ((inp.team_code != m["home_code"] and (m["home_lead"] or inp.is_lead))
                              or (inp.team_code == m["home_code"] and inp.is_lead != m["home_lead"])):
            out.append(f"trưởng đội {m['home_code'] or '—'}{' (bỏ)' if m['home_lead'] else ''} → đội {inp.team_code}{' (trưởng)' if inp.is_lead else ''}")
    else:
        entry = await ctx.val("SELECT entry FROM core.roles WHERE key = %s", (inp.role,))
        if not entry or await _role_is_admin(ctx, inp.role):
            out.append(f"tài khoản mới với vai {await _role_ref(ctx, inp.role)}"
                       + (" (quản trị hệ thống)" if await _role_is_admin(ctx, inp.role) else " (không phải vai nhập môn)"))
        if inp.is_lead and inp.team_code:
            out.append(f"làm trưởng đội {inp.team_code}")
    return f"{inp.name or inp.email} <{inp.email.lower()}>: " + "; ".join(out) if out else None


@m.command("invite_user",
           purpose="Cho người mới vào công ty với đúng vai trò và đội để bắt đầu làm việc.", reversible="Khoá tài khoản ở Sửa người dùng (bỏ chọn Đang làm việc)",
           resource="core.admin", action="manage", title="Thêm người dùng", importable=True, sensitive=_invite_access)
async def invite_user(ctx: Ctx, inp: Invite) -> dict[str, Any]:
    if not await ctx.val("SELECT 1 FROM core.roles WHERE key = %s", (inp.role,)):
        raise NotFound(f"Không có vai trò {inp.role}")
    uid = await ctx.val("SELECT core.ensure_user(%s, %s)", (inp.email, inp.name))
    before = await ctx.val("SELECT role FROM core.memberships WHERE user_id = %s", (uid,))
    await ctx.exec("UPDATE core.users SET name = %s WHERE id = %s AND name = ''", (inp.name, uid))
    await ctx.exec(
        """INSERT INTO core.memberships (user_id, role) VALUES (%s, %s)
           ON CONFLICT (tenant_id, user_id) DO UPDATE SET role = EXCLUDED.role, active = true""", (uid, inp.role))
    if tid := await _team_id(ctx, inp.team_code):
        await _set_home_team(ctx, uid, tid, inp.is_lead)
    return {"user_id": uid, "email": inp.email.lower(), "subject": await _person(ctx, uid, inp.email),
            "changes": [{"label": "Vai trò", "before": await _role_ref(ctx, before) if before else "Chưa có trong công ty", "after": await _role_ref(ctx, inp.role)}]}


async def _step_down(ctx: Ctx, tid: UUID, keep: UUID | None = None) -> UUID | None:
    """Một đội một trưởng tại một thời điểm (0256): trưởng đang giữ (khác ``keep``) thành thành viên thường. Trả người vừa thôi."""
    return await ctx.val("UPDATE core.team_members SET is_lead = false WHERE team_id = %s AND is_lead AND user_id IS DISTINCT FROM %s RETURNING user_id",
                         (tid, keep))


def _since(inp_from: date | None, reason: str) -> tuple[date | None, str]:
    """Ngày hiệu lực người dùng nêu ⇒ (ngày lùi hoặc None nếu là hôm nay / bỏ trống, lý do lưu). Tương lai và lùi quá hạn mức thiếu lý do ⇒ từ chối."""
    if inp_from is None or inp_from == today():
        return None, ""
    if inp_from > today():
        raise Invalid("Chưa ghi trước cho tương lai được: thay đổi cơ cấu có hiệu lực từ lúc ghi")
    why = team_tree.backdate_reason(inp_from, reason, today())
    if why is None:
        raise Invalid(f"Lùi ngày hiệu lực quá {team_tree.BACKDATE_DAYS} ngày (từ {inp_from:%d/%m/%Y}) cần ghi lý do vì thay đổi này ảnh hưởng đến lịch sử cơ cấu tổ chức.")
    return inp_from, why


async def _set_home_team(ctx: Ctx, uid: UUID, tid: UUID, lead: bool) -> None:
    """Đội chính: đơn vị mặc định của hồ sơ người đó tạo. Đổi đội chính thay dòng cũ; các đội tham gia khác giữ nguyên (0109)."""
    left = await ctx.all("DELETE FROM core.team_members WHERE user_id = %s AND is_home AND team_id <> %s RETURNING team_id", (uid, tid))
    if lead:
        await _step_down(ctx, tid, keep=uid)
    await ctx.exec(
        """INSERT INTO core.team_members (user_id, team_id, is_lead, is_home) VALUES (%s, %s, %s, true)
           ON CONFLICT (tenant_id, user_id, team_id) DO UPDATE SET is_lead = EXCLUDED.is_lead, is_home = true""",
        (uid, tid, lead))
    for t in dict.fromkeys([*(r["team_id"] for r in left), tid]):
        ctx.emit("admin.team_members_changed", team_id=t)


class TeamMemberRef(Input):
    email: str = field("Email", hidden=True)
    team_code: str = field("Đội / cơ sở", options_query="admin.team_options")


class AddTeam(TeamMemberRef):
    is_lead: bool = field("Trưởng đội này", False)


async def _person(ctx: Ctx, uid: UUID, email: str) -> dict[str, Any]:
    """Hồ sơ người cho thẻ duyệt (ADR 0253): tên + email, chưa có màn riêng để mở."""
    name = await ctx.val("SELECT name FROM core.users WHERE id = %s", (uid,))
    return {"label": f"{name} · {email.lower()}" if name else email.lower(), "open": None}


async def _member_id(ctx: Ctx, email: str) -> UUID:
    uid = await ctx.val("SELECT u.id FROM core.users u JOIN core.memberships mb ON mb.user_id = u.id AND mb.tenant_id = core.tenant() WHERE u.email = %s", (email.lower(),))
    if uid is None:
        raise NotFound(f"Không có thành viên {email}")
    return uid


async def _lead_row(ctx: Ctx, email: str, code: str) -> dict[str, Any] | None:
    return await ctx.one("""SELECT u.name, tm.is_lead FROM core.users u JOIN core.team_members tm ON tm.user_id = u.id
                            JOIN core.teams t ON t.id = tm.team_id WHERE u.email = %s AND t.code = %s""", (email.lower(), code))


async def _replaces(ctx: Ctx, code: str, newcomer: str) -> str:
    """MỘT đội MỘT trưởng (0256): đặt trưởng mới là thay người đang giữ — phiếu duyệt nói rõ ai bị thay (người duyệt quyết cả hai việc, không chỉ một).
    Dùng chung cho mọi đường đặt trưởng (ghi trưởng đội, sửa người dùng, thêm vào đội)."""
    row = await ctx.one("""SELECT u.name, u.email FROM core.team_members tm JOIN core.teams t ON t.id = tm.team_id JOIN core.users u ON u.id = tm.user_id
                           WHERE t.code = %s AND tm.is_lead""", (code,))
    if row is None or row["email"].lower() == newcomer.strip().lower():
        return ""
    return f" (thay {row['name'] or row['email']}, người này thành thành viên thường)"


async def _add_team_access(ctx: Ctx, inp: AddTeam) -> str | None:
    """Trưởng đội có phạm vi "đội mình quản" trên cả cây con và là người duyệt bước "trưởng nhóm" ⇒ đặt / bỏ trưởng là đổi quyền (0029);
    thêm thành viên thường thì không."""
    row = await _lead_row(ctx, inp.email, inp.team_code)
    if inp.is_lead == bool(row and row["is_lead"]):
        return None
    return f"{(row or {}).get('name') or inp.email}: {'làm' if inp.is_lead else 'thôi'} trưởng đội {inp.team_code}" + (
        await _replaces(ctx, inp.team_code, inp.email) if inp.is_lead else "")


async def _remove_team_access(ctx: Ctx, inp: TeamMemberRef) -> str | None:
    """Bỏ một TRƯỞNG khỏi đội ⇒ người duyệt bước "trưởng nhóm" của đội đó đổi (lên đội cha) ⇒ phải duyệt (0029); bỏ thành viên thường thì không."""
    row = await _lead_row(ctx, inp.email, inp.team_code)
    return f"{row['name'] or inp.email}: bỏ khỏi đội {inp.team_code} (đang là trưởng)" if row and row["is_lead"] else None


@m.command("add_team",
           purpose="Một người làm ở nhiều đội / cơ sở cần thấy việc chung và nhận thông báo của đội đó.", reversible="Bấm Bỏ khỏi đội / cơ sở",
           resource="core.admin", action="manage", title="Thêm vào đội / cơ sở khác", agent="propose", sensitive=_add_team_access)
async def add_team(ctx: Ctx, inp: AddTeam) -> dict[str, Any]:
    """Một người làm ở nhiều đội (vd một người làm ở hai chi nhánh, quản lý vùng): thấy việc chung và nhận thông báo của đội đó; là trưởng thì có phạm vi "team" trên đội đó.
    Hồ sơ người đó tạo vẫn mặc định thuộc đội chính. Chưa có đội nào thì đây thành đội chính."""
    uid = await _member_id(ctx, inp.email)
    tid = await _team_id(ctx, inp.team_code)
    if tid is None:
        raise Invalid("Cần chọn đội")
    home = not await ctx.val("SELECT 1 FROM core.team_members WHERE user_id = %s AND is_home", (uid,))
    if inp.is_lead:
        await _step_down(ctx, tid, keep=uid)
    await ctx.exec("""INSERT INTO core.team_members (user_id, team_id, is_lead, is_home) VALUES (%s, %s, %s, %s)
                      ON CONFLICT (tenant_id, user_id, team_id) DO UPDATE SET is_lead = EXCLUDED.is_lead""", (uid, tid, inp.is_lead, home))
    ctx.emit("admin.team_members_changed", team_id=tid)
    return {"user_id": uid, "team_id": tid, "is_home": home, "subject": await _person(ctx, uid, inp.email),
            "changes": [{"label": "Đội / cơ sở", "before": "", "after": inp.team_code + (" (trưởng)" if inp.is_lead else "")}]}


@m.command("remove_team",
           purpose="Người này không còn làm ở đội / cơ sở đó — thu hẹp việc và thông báo họ thấy.", reversible="Thêm lại bằng Thêm vào đội / cơ sở khác",
           resource="core.admin", action="manage", title="Bỏ khỏi đội / cơ sở", agent="propose", sensitive=_remove_team_access)
async def remove_team(ctx: Ctx, inp: TeamMemberRef) -> dict[str, Any]:
    uid = await _member_id(ctx, inp.email)
    tid = await _team_id(ctx, inp.team_code)
    row = await ctx.one("SELECT is_home FROM core.team_members WHERE user_id = %s AND team_id = %s", (uid, tid))
    if row is None:
        raise NotFound("Người này không ở đội đó")
    if row["is_home"] and await ctx.val("SELECT 1 FROM core.team_members WHERE user_id = %s AND NOT is_home", (uid,)):
        raise Invalid("Đây là đội chính — đổi đội chính sang đội khác trước")
    await ctx.exec("DELETE FROM core.team_members WHERE user_id = %s AND team_id = %s", (uid, tid))
    ctx.emit("admin.team_members_changed", team_id=tid)
    return {"user_id": uid, "team_id": tid, "subject": await _person(ctx, uid, inp.email),
            "changes": [{"label": "Đội / cơ sở", "before": inp.team_code, "after": "Đã bỏ"}]}


class TeamLead(Input):
    team_code: str = field("Đội", options_query="admin.team_options")
    email: str = field("Trưởng đội", "", options_query="admin.member_options", placeholder="Bỏ trống chức trưởng đội", help="Để trống = đội khuyết trưởng từ ngày này")
    valid_from: Day | None = field("Từ ngày", None, example="01/11/2026", placeholder="Hôm nay", help="Trưởng trước đó thôi từ ngày này")
    reason: str = field("Lý do lùi ngày", "", max_length=300, help=f"Bắt buộc khi lùi quá {team_tree.BACKDATE_DAYS} ngày so với hôm nay (ghi vào nhật ký)",
                        group="Thêm chi tiết")


async def _team_lead_access(ctx: Ctx, inp: TeamLead) -> str | None:
    """Đặt / bỏ trưởng đội là đổi quyền (phạm vi "đội mình quản", người duyệt bước trưởng nhóm — 0029) và đổi người hưởng theo cơ cấu (0160)."""
    return f"đội {inp.team_code}: {'trưởng mới ' + inp.email.lower() if inp.email.strip() else 'bỏ trống chức trưởng'}" + (
        f" từ {inp.valid_from:%d/%m/%Y}" if inp.valid_from else "") + (await _replaces(ctx, inp.team_code, inp.email) if inp.email.strip() else "")


@m.command("set_team_lead",
           purpose="Ghi ai đứng đầu một đội và từ ngày nào — quyền xem cả đội và người hưởng theo cơ cấu cùng đọc dòng này.",
           reversible="Chạy lại lệnh với trưởng trước đó",
           resource="core.admin", action="manage", title="Ghi trưởng đội từ ngày", agent="propose", sensitive=_team_lead_access)
async def set_team_lead(ctx: Ctx, inp: TeamLead) -> dict[str, Any]:
    """MỘT nơi ghi trưởng đội (ADR 0256): hiện tại ở ``core.team_members`` (quyền đọc), lịch sử có ngày do DB tự chép sang ``core.team_terms`` (hoa hồng
    đọc theo ngày ký). Một đội một trưởng: trưởng cũ thành thành viên thường. Người chưa ở đội được thêm vào đội (đội chính nếu chưa có đội nào)."""
    tid = await _team_id(ctx, inp.team_code)
    if tid is None:
        raise Invalid("Cần chọn đội")
    day, why = _since(inp.valid_from, inp.reason)
    current = await ctx.val("SELECT user_id FROM core.team_members WHERE team_id = %s AND is_lead", (tid,))
    if not inp.email.strip():
        if current is None:
            raise Invalid("Đội đang không có trưởng")
        await _step_down(ctx, tid)
        if day:
            await team_tree.until(ctx.conn, current, tid, day, why)
        uid = None
    else:
        uid = await _member_id(ctx, inp.email)
        if current == uid and day is None:
            raise Invalid("Người này đang là trưởng đội")
        if current != uid:
            await _step_down(ctx, tid, keep=uid)
            home = not await ctx.val("SELECT 1 FROM core.team_members WHERE user_id = %s AND is_home", (uid,))
            await ctx.exec("""INSERT INTO core.team_members (user_id, team_id, is_lead, is_home) VALUES (%s, %s, true, %s)
                              ON CONFLICT (tenant_id, user_id, team_id) DO UPDATE SET is_lead = true""", (uid, tid, home))
        if day:
            await team_tree.since(ctx.conn, uid, tid, day, why)
    ctx.emit("admin.team_members_changed", team_id=tid)
    when = f"{(inp.valid_from or today()):%d/%m/%Y}"
    return {"team_id": tid, "user_id": uid, "summary": f"{inp.team_code}: {'khuyết trưởng' if uid is None else 'trưởng mới'} từ {when}",
            "changes": [{"label": "Trưởng đội", "before": "", "after": (inp.email.lower() or "Khuyết") + f" (từ {when})"}]}


class TeamSince(TeamMemberRef):
    valid_from: Day = field("Ở đội này từ ngày", example="01/11/2026")
    reason: str = field("Lý do lùi ngày", "", max_length=300, help=f"Bắt buộc khi lùi quá {team_tree.BACKDATE_DAYS} ngày so với hôm nay (ghi vào nhật ký)")


@m.command("set_team_since",
           purpose="Sửa ngày một người bắt đầu ở đội khi ghi muộn — người hưởng theo cơ cấu tính theo ngày ký, không theo ngày nhập.",
           reversible="Chạy lại với ngày đúng (chỉ lùi được về trước)",
           resource="core.admin", action="manage", title="Sửa ngày vào đội", agent="propose")
async def set_team_since(ctx: Ctx, inp: TeamSince) -> dict[str, Any]:
    """Chỉ sửa LỊCH SỬ (``core.team_terms``): quyền hôm nay không đổi. Dòng liền trước mà dòng này thay chỗ (đội chính cũ) rút ngắn theo."""
    uid = await _member_id(ctx, inp.email)
    tid = await _team_id(ctx, inp.team_code)
    if tid is None or not await ctx.val("SELECT 1 FROM core.team_members WHERE user_id = %s AND team_id = %s", (uid, tid)):
        raise NotFound("Người này không ở đội đó")
    day, why = _since(inp.valid_from, inp.reason)
    if day:
        await team_tree.since(ctx.conn, uid, tid, day, why)
    return {"user_id": uid, "team_id": tid, "subject": await _person(ctx, uid, inp.email),
            "changes": [{"label": "Ở đội từ", "before": "", "after": f"{inp.valid_from:%d/%m/%Y}"}]}


class UpdateMember(Input):
    email: str = field("Email", hidden=True)
    role: str | None = field("Vai trò", None, options_query="admin.role_options")
    team_code: str | None = field("Đội", None, options_query="admin.team_options")
    is_lead: bool | None = field("Trưởng đội", None)
    active: bool | None = field("Đang làm việc", None, help="Bỏ chọn = khoá tài khoản (giữ lịch sử)")
    owner: bool | None = field("Chủ tài khoản", None, help="Duyệt thay đổi quyền, vai, luật duyệt của công ty — kiêm cùng vai đang có")


async def _member_access(ctx: Ctx, inp: UpdateMember) -> str | None:
    """Lần sửa nào là đổi QUYỀN (0029) ⇒ phải qua chủ tài khoản: đổi vai; giao / bỏ chủ tài khoản; đặt / bỏ trưởng đội, hoặc chuyển đội chính
    của một trưởng đội; khoá / mở lại tài khoản của chủ tài khoản, quản trị hoặc trưởng đội. Đổi đội của nhân viên thường, khoá nhân viên nghỉ việc
    ⇒ chạy thẳng (thu hẹp quyền / vận hành thường)."""
    m = await _member_state(ctx, inp.email)
    if m is None:
        return None   # handler báo "không có thành viên"
    out: list[str] = []
    if inp.role is not None and inp.role != m["role"]:
        out.append(f"vai {await _role_ref(ctx, m['role'])} → {await _role_ref(ctx, inp.role)}")
    if inp.owner is not None and inp.owner != m["owner"]:
        out.append("giao chủ tài khoản" if inp.owner else "bỏ chủ tài khoản")
    if inp.active is not None and inp.active != m["active"] and (m["owner"] or m["admin"] or m["leads"]):
        out.append(("mở lại" if inp.active else "khoá") + " tài khoản (" + ", ".join(
            x for x, on in (("chủ tài khoản", m["owner"]), ("quản trị", m["admin"]), ("trưởng đội", m["leads"])) if on) + ")")
    lead_changed = inp.is_lead is not None and inp.is_lead != m["home_lead"]
    team_changed = inp.team_code is not None and inp.team_code != m["home_code"]
    if lead_changed:
        code = inp.team_code or m["home_code"] or ""
        out.append(f"{'làm' if inp.is_lead else 'thôi'} trưởng đội {code}".rstrip() + (await _replaces(ctx, code, inp.email) if inp.is_lead and code else ""))
    elif team_changed and m["home_lead"]:
        out.append(f"trưởng đội chuyển đội chính {m['home_code'] or '—'} → {inp.team_code}")
    return _who(m, inp.email) + "; ".join(out) if out else None


@m.command("update_member",
           purpose="Đổi vai trò, đội hoặc trạng thái làm việc của một người cho khớp công việc hiện tại.", reversible="Chạy lại lệnh với vai trò, đội, trạng thái cũ",
           resource="core.admin", action="manage", title="Sửa người dùng", sensitive=_member_access)
async def update_member(ctx: Ctx, inp: UpdateMember) -> dict[str, Any]:
    uid = await ctx.val(
        "SELECT u.id FROM core.users u JOIN core.memberships mb ON mb.user_id = u.id AND mb.tenant_id = core.tenant()"
        " WHERE u.email = %s", (inp.email.lower(),))
    if uid is None:
        raise NotFound(f"Không có thành viên {inp.email}")
    was = await ctx.one("SELECT role, active, owner FROM core.memberships WHERE user_id = %s", (uid,))
    if inp.role is not None:
        if not await ctx.val("SELECT 1 FROM core.roles WHERE key = %s", (inp.role,)):
            raise NotFound(f"Không có vai trò {inp.role}")
        await ctx.exec("UPDATE core.memberships SET role = %s WHERE user_id = %s", (inp.role, uid))
    if inp.active is not None:
        await ctx.exec("UPDATE core.memberships SET active = %s WHERE user_id = %s", (inp.active, uid))
        if not inp.active:   # nghỉ việc: gói khác thu hồi phần của mình (vd công ty khách của dịch vụ kế toán — 0063)
            ctx.emit("admin.member_deactivated", user_id=uid)
        # khoá / mở lại tài khoản đổi danh sách người ĐANG LÀM của mọi đội người đó thuộc (0128: phòng của đội đồng bộ theo đó)
        for team_id in await team_tree.member_of(ctx.conn, ctx.p.tenant_id, uid):   # một định nghĩa "đội của một người" (0062)
            ctx.emit("admin.team_members_changed", team_id=team_id)
    if inp.team_code is not None or inp.is_lead is not None:
        current = await ctx.one("SELECT team_id, is_lead FROM core.team_members WHERE user_id = %s AND is_home", (uid,))
        tid = await _team_id(ctx, inp.team_code) if inp.team_code is not None else (current or {}).get("team_id")
        if tid is None:
            raise Invalid("Cần chọn đội trước khi đặt trưởng đội")
        lead = inp.is_lead if inp.is_lead is not None else bool((current or {}).get("is_lead"))
        await _set_home_team(ctx, uid, tid, lead)
    if inp.owner is not None:
        await ctx.exec("UPDATE core.memberships SET owner = %s WHERE user_id = %s", (inp.owner, uid))
    await _ensure_admin_remains(ctx)
    await _ensure_owner_remains(ctx)
    changes = []
    if was and inp.role is not None and inp.role != was["role"]:
        changes.append({"label": "Vai trò", "before": await _role_ref(ctx, was["role"]), "after": await _role_ref(ctx, inp.role)})
    if was and inp.active is not None and inp.active != was["active"]:
        changes.append({"label": "Trạng thái", "before": "Đang làm việc" if was["active"] else "Đã khoá", "after": "Đang làm việc" if inp.active else "Đã khoá"})
    if was and inp.owner is not None and inp.owner != bool(was["owner"]):
        changes.append({"label": "Chủ tài khoản", "before": "Có" if was["owner"] else "Không", "after": "Có" if inp.owner else "Không"})
    return {"user_id": uid, "subject": await _person(ctx, uid, inp.email), "changes": changes}


@m.on("admin.member_deactivated")
async def revoke_credentials(ctx: Ctx, event: Event) -> None:
    """Nghỉ việc ⇒ thu hồi phiên đăng nhập và token ứng dụng AI (MCP) mà người đó đã đồng ý cấp.

    Quyền hết hiệu lực NGAY khi ``memberships.active = false`` (mỗi request nạp lại quyền), nhưng bản ghi còn sống thì: (a) mở lại tài khoản
    là token cũ dùng lại được mà không ai duyệt lại; (b) màn "ứng dụng đã kết nối" báo sai; (c) sổ kiểm toán thấy credential trông như đang cấp.
    Thu hồi MỘT CHIỀU — dùng lại phải đồng ý lại trên web (0093). Kết nối owner vì RLS của hai bảng chỉ cho thấy credential của CHÍNH mình ⇒ RLS không
    giới hạn hộ, phạm vi công ty phải ghi RÕ trong SQL: một người có thể thuộc nhiều công ty (``core.users`` dùng chung, ``memberships`` theo công ty).
    - Token MCP gắn công ty (``tenant_id``): chỉ thu hồi token của CÔNG TY NÀY.
    - Phiên đăng nhập gắn người, không gắn công ty: chỉ thu hồi khi người đó KHÔNG còn thành viên hoạt động ở công ty khác; còn thì giữ — ``auth.load``
      đã từ chối thành viên bị khoá ở công ty này từng request, và khoá ở công ty A không được đăng xuất người đó khỏi công ty B."""
    uid, tid = event.payload["user_id"], ctx.p.tenant_id
    async with db.owner_tx() as c:
        await c.execute("UPDATE core.mcp_tokens SET revoked_at = now() WHERE user_id = %s AND tenant_id = %s AND revoked_at IS NULL", (uid, tid))
        cur = await c.execute("SELECT 1 FROM core.memberships WHERE user_id = %s AND active AND tenant_id <> %s LIMIT 1", (uid, tid))
        if await cur.fetchone() is None:
            await c.execute("UPDATE core.sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL", (uid,))


# ── Cây tổ chức ──

@m.query("teams", resource="core.admin", title="Cây tổ chức")
async def teams(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    rows = await ctx.all(
        """WITH RECURSIVE tree AS (
               SELECT t.id, t.code, t.name, t.kind, t.parent_id, 0 AS depth, t.code::text AS path FROM core.teams t
               WHERE t.parent_id IS NULL
               UNION ALL
               SELECT c.id, c.code, c.name, c.kind, c.parent_id, tree.depth + 1, tree.path || '/' || c.code
               FROM core.teams c JOIN tree ON c.parent_id = tree.id)
           SELECT tree.*, p.code AS parent_code,
                  (SELECT string_agg(u.name, ', ') FROM core.team_members tm JOIN core.users u ON u.id = tm.user_id
                   WHERE tm.team_id = tree.id AND tm.is_lead) AS leads,
                  (SELECT count(*) FROM core.team_members tm WHERE tm.team_id = tree.id) AS members
           FROM tree LEFT JOIN core.teams p ON p.id = tree.parent_id ORDER BY tree.path""")
    for r in rows:
        r["tree_name"] = "    " * r["depth"] + ("└ " if r["depth"] else "") + r["name"]
    return ui.table(rows, [
        ui.col("tree_name", "Đội"), ui.col("code", "Mã"), ui.col("kind", "Loại", "badge", labels=TEAM_KINDS),
        ui.col("leads", "Trưởng"), ui.col("members", "Số người", "number"),
    ], title="Cây tổ chức", note="Trưởng đội thấy dữ liệu phạm vi “Đội mình quản” của đội mình và mọi đội con.")


class UpsertTeam(Input):
    code: str = field("Mã đội", "", example="KD-C", max_length=30, group="Thêm chi tiết", placeholder="Máy đặt từ tên đội",
                      help="Để trống khi thêm đội mới. Sửa đội có sẵn thì mã đã điền sẵn.")
    name: str = field("Tên đội", example="Kinh doanh C", max_length=120)
    kind: Literal["company", "branch", "sales", "marketing", "accounting", "admin", "department", "leasing"] = field("Loại", "sales", options=TEAM_KINDS)
    parent_code: str = field("Thuộc đội", "", options_query="admin.team_options", example="HQ")


class UnlinkGoogle(Input):
    email: str = field("Email", hidden=True)


@m.command("unlink_google",
           purpose="Email công ty được cấp lại cho người khác hoặc nhân viên đổi tài khoản Google — gỡ liên kết cũ.", irreversible=True, effect="Gỡ liên kết Google và đăng xuất người này khỏi mọi thiết bị ngay; họ phải đăng nhập lại.",
           resource="core.admin", action="manage", title="Gỡ liên kết Google & đăng xuất mọi thiết bị", agent="deny")
async def unlink_google(ctx: Ctx, inp: UnlinkGoogle) -> dict[str, Any]:
    """Dùng khi email công ty được cấp lại cho người mới, hoặc nhân viên đổi tài khoản Google: gỡ liên kết cũ (lần đăng nhập Google tới
    gắn lại theo email đã mời) và thu hồi mọi phiên đang mở. RLS: chỉ thành viên công ty mình."""
    uid = await ctx.val(
        "SELECT u.id FROM core.users u JOIN core.memberships mb ON mb.user_id = u.id AND mb.tenant_id = core.tenant() WHERE u.email = %s",
        (inp.email.lower(),))
    if uid is None:
        raise NotFound(f"Không có thành viên {inp.email}")
    removed = await ctx.exec("DELETE FROM core.identities WHERE user_id = %s AND provider = 'google'", (uid,))
    revoked = await ctx.exec("UPDATE core.sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL", (uid,))
    return {"unlinked": removed, "sessions_revoked": revoked}


async def _team_access(ctx: Ctx, inp: UpsertTeam) -> str | None:
    """Chuyển một đội ĐANG CÓ sang đội cha khác ⇒ trưởng đội cha mới có phạm vi "đội mình quản" trên cả nhánh và thành người duyệt bước
    "trưởng nhóm" của nhánh đó (review 08/11) ⇒ phải duyệt. Tạo đội mới (chưa ai), đổi tên / loại ⇒ chạy thẳng."""
    row = await ctx.one("""SELECT t.parent_id, p.code AS parent_code FROM core.teams t LEFT JOIN core.teams p ON p.id = t.parent_id
                           WHERE t.code = %s""", (inp.code,))
    if row is None or (row["parent_code"] or "") == inp.parent_code:
        return None
    return f"đội {inp.code}: chuyển từ dưới {row['parent_code'] or '(gốc)'} sang dưới {inp.parent_code or '(gốc)'}"


async def _teams_existing(ctx: Ctx, keys: list[tuple[str, ...]]) -> dict[tuple[str, ...], dict[str, Any]]:
    """Nhập Excel nhận ra đội đã có theo mã (0226): tên / loại / đội cha hiện tại — để dòng file chỉ điền ô đang trống, không ghi đè mặc định."""
    rows = await ctx.all("""SELECT t.code, t.name, t.kind, coalesce(p.code, '') AS parent_code FROM core.teams t LEFT JOIN core.teams p ON p.id = t.parent_id
                            WHERE lower(t.code) = ANY(%s)""", ([k[0] for k in keys],))
    return {(r["code"].lower(),): r for r in rows}


@m.command("upsert_team",
           purpose="Lập hoặc sửa đội / cơ sở để phân việc và phạm vi dữ liệu theo đúng cơ cấu công ty.", reversible="Chạy lại lệnh với tên, loại, đội cha cũ",
           resource="core.admin", action="manage", title="Thêm / sửa đội", importable=True, sensitive=_team_access,
           import_key=ImportKey(("code",), _teams_existing, update="self"))
async def upsert_team(ctx: Ctx, inp: UpsertTeam) -> dict[str, Any]:
    parent = await _team_id(ctx, inp.parent_code)
    code = inp.code.strip()
    if not code:   # 0225: không bắt người dùng nghĩ ra mã — máy đặt theo tên, không trùng đội có sẵn
        code = code_from_name(inp.name, {r["code"] for r in await ctx.all("SELECT code FROM core.teams")})
    before = await ctx.one("SELECT id, name FROM core.teams WHERE code = %s", (code,))
    tid = await ctx.val(
        """INSERT INTO core.teams (code, name, kind, parent_id) VALUES (%s, %s, %s, %s)
           ON CONFLICT (tenant_id, code) DO UPDATE SET name = EXCLUDED.name, kind = EXCLUDED.kind, parent_id = EXCLUDED.parent_id
           RETURNING id""", (code, inp.name, inp.kind, parent))
    cyclic = await ctx.val(
        """WITH RECURSIVE up AS (SELECT parent_id FROM core.teams WHERE id = %(t)s
                                 UNION SELECT t.parent_id FROM core.teams t JOIN up ON t.id = up.parent_id)
           SELECT EXISTS (SELECT 1 FROM up WHERE parent_id = %(t)s)""", {"t": tid})
    if cyclic:
        raise Invalid("Không thể đặt đội làm con của chính nó / đội con của nó")
    # 0128: gói khác phản ứng theo cài đặt của công ty (kệ tài liệu của đội, phòng của đội) — quản trị không biết gói nào nghe
    ctx.emit("admin.team_saved", team_id=tid, code=code, name=inp.name, created=before is None,
             previous_name=before["name"] if before else None)
    return {"team_id": tid, "code": code, "subject": {"label": f"{inp.name} ({code})", "open": None},
            "changes": [{"label": "Tên đội", "before": before["name"], "after": inp.name}] if before and before["name"] != inp.name else []}


# ── Pháp nhân (0099): chiều trên bút toán và chứng từ tiền — không phải công ty riêng ──

@m.query("entity_options", resource=None, title="Pháp nhân")
async def entity_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return ui.options(await ctx.all("""SELECT code AS value, code || ' — ' || name || CASE WHEN is_default THEN ' (mặc định)' ELSE '' END AS label
                                       FROM core.legal_entities WHERE active ORDER BY is_default DESC, code"""))


@m.query("legal_entities", resource="core.admin", title="Pháp nhân")
async def legal_entities(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Các pháp nhân của công ty (mã số thuế, địa chỉ) — mỗi bút toán / chứng từ tiền thuộc đúng một pháp nhân; báo cáo lọc hoặc gộp."""
    rows = await ctx.all("""SELECT id, code, name, tax_code, address, CASE WHEN is_default THEN 'Mặc định' ELSE '' END AS is_default,
                                   CASE WHEN active THEN 'Đang dùng' ELSE 'Ngừng' END AS active
                            FROM core.legal_entities ORDER BY is_default DESC, code""")
    return ui.table(rows, [ui.col("code", "Mã"), ui.col("name", "Tên pháp nhân", width=260), ui.col("tax_code", "Mã số thuế"),
                           ui.col("address", "Địa chỉ", width=240), ui.col("is_default", "", "badge", tones={"Mặc định": "blue"}),
                           ui.col("active", "Trạng thái", "badge", tones={"Đang dùng": "green", "Ngừng": "gray"})],
                    title="Pháp nhân", note="Mục ghi doanh thu chọn pháp nhân ghi sổ; dòng sao kê chọn pháp nhân nhận tiền. Chứng từ không "
                                            "chọn ⇒ pháp nhân mặc định.")


class UpsertEntity(Input):
    code: str = field("Mã in trên chứng từ", "", example="RBS", max_length=20, aliases=("Mã", "Mã pháp nhân"), group="Thêm chi tiết", placeholder="Máy đặt từ tên",
                      help="Chữ in hoa / số. Để trống khi thêm pháp nhân mới; sửa pháp nhân có sẵn thì mã đã điền sẵn")
    name: str = field("Tên pháp nhân", example="Công ty CP Mẫu Một", max_length=200)
    # None phân biệt trường không gửi kể cả khi phiếu duyệt được lưu rồi chạy lại. Chuỗi rỗng là xoá rõ ràng.
    tax_code: str | None = field("Mã số thuế", None, max_length=20, aliases=("MST",))
    address: str | None = field("Địa chỉ", None, max_length=300)
    is_default: bool = field("Pháp nhân mặc định", False, group="Thêm chi tiết",
                             help="Chứng từ không chọn pháp nhân ⇒ ghi vào pháp nhân này (chỉ một)")
    active: bool = field("Đang dùng", True, group="Thêm chi tiết", help="Ngừng ⇒ không nhận chứng từ mới; sổ cũ giữ nguyên")


@m.command("upsert_entity",
           purpose="Khai pháp nhân (tên, mã số thuế, địa chỉ) để chứng từ và bút toán tiền ghi đúng đơn vị.", reversible="Chạy lại lệnh với thông tin cũ (pháp nhân đã ghi sổ chỉ ngừng dùng, không xoá)",
           resource="core.admin", action="manage", title="Thêm / sửa pháp nhân", importable=True, category="setup")
async def upsert_entity(ctx: Ctx, inp: UpsertEntity) -> dict[str, Any]:
    code = inp.code.strip().upper()
    if not code:   # 0225: không bắt người dùng nghĩ ra mã — máy đặt theo tên, không trùng pháp nhân có sẵn
        code = code_from_name(inp.name, {r["code"] for r in await ctx.all("SELECT code FROM core.legal_entities")}, limit=20)
    if not re.fullmatch(r"[A-Z0-9_-]{1,20}", code):
        raise Invalid("Mã pháp nhân: chữ in hoa / số / gạch, tối đa 20 ký tự")
    if inp.is_default and not inp.active:
        raise Invalid("Pháp nhân mặc định phải đang dùng")
    was = await ctx.one("SELECT name, tax_code, address FROM core.legal_entities WHERE code = %s", (code,))
    if inp.is_default:   # chỉ một mặc định — đổi mặc định là quyết định có nhật ký (lệnh này), không phải sửa tay
        await ctx.exec("UPDATE core.legal_entities SET is_default = false WHERE is_default AND code <> %s", (code,))
    tax = inp.tax_code.strip() if inp.tax_code is not None else None
    address = inp.address.strip() if inp.address is not None else None
    saved = await ctx.one(
        """INSERT INTO core.legal_entities AS e (code, name, tax_code, address, is_default, active)
           VALUES (%s, %s, coalesce(%s, ''), coalesce(%s, ''), %s, %s)
           ON CONFLICT (tenant_id, code) DO UPDATE SET name = EXCLUDED.name,
               tax_code = coalesce(%s, e.tax_code), address = coalesce(%s, e.address),
               is_default = EXCLUDED.is_default, active = EXCLUDED.active RETURNING id, tax_code, address""",
        (code, inp.name.strip(), tax, address, inp.is_default, inp.active, tax, address))
    assert saved is not None
    eid = saved["id"]
    if not await ctx.val("SELECT 1 FROM core.legal_entities WHERE is_default"):
        raise Invalid("Công ty phải có một pháp nhân mặc định")
    changes = [{"label": label, "before": was[key], "after": now} for label, key, now in
               (("Tên pháp nhân", "name", inp.name.strip()), ("Mã số thuế", "tax_code", saved["tax_code"]), ("Địa chỉ", "address", saved["address"]))
               if was and was[key] != now]
    return {"entity_id": eid, "summary": f"Pháp nhân {code} — {inp.name.strip()}", "subject": {"label": f"{inp.name.strip()} ({code})", "open": None}, "changes": changes}


# ── Danh tính nguồn ngoài (Google Groups…) — bộ kết nối chép thành viên nhóm; kho tài liệu chỉ ĐỌC để so quyền ──

class SyncGroups(Input):
    groups: dict[str, list[str]]  # email nhóm → email thành viên (ghi đè từng nhóm)


@m.command("sync_groups", resource="core.admin", title="Đồng bộ thành viên nhóm nguồn ngoài", internal=True, agent="deny", family="external_docs",
           why="Gói nối kho tệp ngoài (consumes \"external_docs\") chép thành viên các nhóm được chia sẻ tệp ở nguồn — không người bấm. Ghi core.identity_groups, "
               "chỉ dùng để so quyền đọc tài liệu từ nguồn ngoài (kb.documents); không thêm người vào công ty, không đổi vai hay quyền")
async def sync_groups(ctx: Ctx, inp: SyncGroups) -> dict[str, Any]:
    for group, members in inp.groups.items():
        g = group.lower()
        await ctx.exec("DELETE FROM core.identity_groups WHERE group_email = %s", (g,))
        if members:
            async with ctx.conn.cursor() as cur:
                await cur.executemany("INSERT INTO core.identity_groups (group_email, user_email) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                                      [(g, u.lower()) for u in members])
    return {"groups": len(inp.groups)}
