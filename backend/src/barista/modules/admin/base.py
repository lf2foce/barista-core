"""Phần chung của phân hệ quản trị: khai ``m``, nhãn dùng ở nhiều màn, các bất biến (luôn còn quản trị và chủ tài khoản) và tra cứu nhỏ."""

from typing import Any, Literal
from uuid import UUID

from barista.api import Ctx, Input, Invalid, Module, NotFound
from barista.kernel import packs, registry, vocab

m = Module("admin", "Quản trị", pack="base")

SCOPE_LABEL = {"own": "Của mình", "unit": "Đội mình thuộc", "team": "Đội mình quản", "all": "Cả công ty"}
ACTION_LABEL = {"read": "xem", "write": "ghi", "approve": "duyệt", "manage": "quản lý"}
TEAM_KINDS = {"company": "Công ty", "branch": "Chi nhánh", "sales": "Sales", "marketing": "Marketing",
              "accounting": "Kế toán", "admin": "Hành chính / quản trị", "department": "Phòng ban", "leasing": "Cho thuê"}   # = CHECK của core.teams.kind


async def _ensure_admin_remains(ctx: Ctx) -> None:
    """Phải còn ít nhất một quản trị. Khoá chung theo công ty TRƯỚC khi đếm: hai quản trị cùng tự hạ quyền một lúc ⇒ người sau
    chờ người trước commit, lần đếm của người sau (READ COMMITTED, câu lệnh mới) thấy thay đổi đó ⇒ bị chặn."""
    await ctx.exec("SELECT pg_advisory_xact_lock(hashtextextended('admin-remains:' || core.tenant()::text, 0))")
    n = await ctx.val(
        """SELECT count(*) FROM core.memberships mb JOIN core.grants g ON g.tenant_id = mb.tenant_id AND g.role = mb.role
           WHERE mb.active AND g.resource = 'core.admin' AND g.scope = 'all' AND 'manage' = ANY(g.actions)""")
    if not n:
        raise Invalid("Phải còn ít nhất một người đang hoạt động có quyền quản trị hệ thống")


async def _ensure_owner_remains(ctx: Ctx) -> None:
    """Phải còn ít nhất một chủ tài khoản đang hoạt động (0029) — không còn thì không ai duyệt được thay đổi quyền. Khoá như ``_ensure_admin_remains``."""
    await ctx.exec("SELECT pg_advisory_xact_lock(hashtextextended('owner-remains:' || core.tenant()::text, 0))")
    if not await ctx.val("SELECT count(*) FROM core.memberships WHERE owner AND active"):
        raise Invalid("Phải còn ít nhất một chủ tài khoản đang hoạt động — giao chủ tài khoản cho người khác trước")


async def _first_owner(ctx: Ctx) -> list[UUID]:
    """Công ty CHƯA có chủ tài khoản đang hoạt động (công ty mới, công ty có trước 0029) ⇒ gán theo quy tắc cố định (0029): người đang hoạt
    động giữ vai gói khai ``account_owner`` (gói nền: giám đốc); không có ⇒ mọi người đang hoạt động có quyền quản trị hệ thống (core.admin ·
    cả công ty · quản lý). Đã có chủ tài khoản ⇒ không đổi gì. Trả người vừa được gán."""
    from barista import presets

    await ctx.exec("SELECT pg_advisory_xact_lock(hashtextextended('owner-remains:' || core.tenant()::text, 0))")
    if await ctx.val("SELECT 1 FROM core.memberships WHERE owner AND active LIMIT 1"):
        return []
    ids = [r["user_id"] for r in await ctx.all("SELECT user_id FROM core.memberships WHERE active AND role = ANY(%s) ORDER BY created_at",
                                               (presets.owner_roles(),))]
    if not ids:
        ids = [r["user_id"] for r in await ctx.all(
            """SELECT mb.user_id FROM core.memberships mb JOIN core.grants g ON g.tenant_id = mb.tenant_id AND g.role = mb.role
               WHERE mb.active AND g.resource = 'core.admin' AND g.scope = 'all' AND 'manage' = ANY(g.actions) ORDER BY mb.created_at""")]
    if ids:
        await ctx.exec("UPDATE core.memberships SET owner = true WHERE user_id = ANY(%s)", (ids,))
    return ids


async def _role_ref(ctx: Ctx, key: str) -> str:
    """Vai trên phiếu duyệt: nhãn LÚC XIN + MÃ vai (review 08/11) — nhãn là chữ quản trị sửa được, mã thì không; người duyệt thấy đúng vai thật."""
    label = await ctx.val("SELECT label FROM core.roles WHERE key = %s", (key,))
    return f"{label} [{key}]" if label and label != key else f"[{key}]"


async def _member_state(ctx: Ctx, email: str) -> dict[str, Any] | None:
    """Trạng thái quyền của một thành viên: vai, đang làm, chủ tài khoản, có quyền quản trị, đội chính, trưởng đội nào."""
    return await ctx.one(
        """SELECT u.id, u.name, mb.role, mb.active, mb.owner,
                  EXISTS (SELECT 1 FROM core.grants g WHERE g.role = mb.role AND g.resource = 'core.admin' AND g.scope = 'all'
                          AND 'manage' = ANY(g.actions)) AS admin,
                  EXISTS (SELECT 1 FROM core.team_members tm WHERE tm.user_id = mb.user_id AND tm.is_lead) AS leads,
                  (SELECT t.code FROM core.team_members tm JOIN core.teams t ON t.id = tm.team_id WHERE tm.user_id = mb.user_id AND tm.is_home) AS home_code,
                  coalesce((SELECT tm.is_lead FROM core.team_members tm WHERE tm.user_id = mb.user_id AND tm.is_home), false) AS home_lead
           FROM core.users u JOIN core.memberships mb ON mb.user_id = u.id AND mb.tenant_id = core.tenant() WHERE u.email = %s""",
        (email.lower(),))


async def _role_is_admin(ctx: Ctx, role: str) -> bool:
    return bool(await ctx.val("SELECT 1 FROM core.grants WHERE role = %s AND resource = 'core.admin' AND scope = 'all' AND 'manage' = ANY(actions)",
                              (role,)))


def _who(m: dict[str, Any], email: str) -> str:
    return f"{m['name'] or email}: "


async def _team_id(ctx: Ctx, code: str | None) -> Any:
    if not code:
        return None
    tid = await ctx.val("SELECT id FROM core.teams WHERE code = %s", (code,))
    if tid is None:
        raise NotFound(f"Không có đội mã {code}")
    return tid


async def _enabled(ctx: Ctx) -> set[str]:
    return {*registry.always_on(), *(r["pack"] for r in await ctx.all("SELECT pack FROM core.tenant_packs"))}


async def _company_name(ctx: Ctx) -> str:
    return str(await ctx.val("SELECT name FROM core.tenants WHERE id = core.tenant()") or "")


def _forget(tenant_id: Any) -> Any:
    async def run() -> None:
        packs.invalidate(tenant_id)
    return run


def _forget_vocab(tenant_id: Any) -> Any:
    async def run() -> None:
        vocab.invalidate(tenant_id)
    return run


# ── Ai giữ quyền gì — để module khác chọn người phụ trách theo MA TRẬN QUYỀN (dữ liệu), không viết cứng tên vai trò ──

class GrantQuery(Input):
    resource: str
    action: str
    scope: Literal["own", "unit", "team", "all"] = "all"


@m.query("members_with_grant", resource="core.admin", title="Thành viên có quyền", internal=True, agent="deny", callers=("acct",), family="follow_up",
         why="Bên nghe sự kiện chọn người phụ trách việc theo dõi theo ma trận quyền (acct.open_collection khi khoản quá hạn không có người phụ "
             "trách; acct.locked_task khi việc chạy nền không ghi được sổ vì kỳ đã khoá — 0119; gói khai consumes(\"follow_up\") khi đối tượng "
             "của gói tới mốc cần theo, vd thương vụ được ký ⇒ việc thu phí) — không người bấm, bên gọi không kiểm thêm. Đọc core.memberships × core.grants. "
             "Trả danh sách user_id (chuỗi) — không tên, không vai.")
async def members_with_grant(ctx: Ctx, inp: GrantQuery) -> list[str]:
    """Thành viên đang hoạt động có ``action`` trên ``resource`` với phạm vi ≥ ``scope`` — người vào sớm trước."""
    rank = {"own": 1, "unit": 2, "team": 3, "all": 4}
    rows = await ctx.all(
        """SELECT m.user_id FROM core.memberships m
           JOIN core.grants g ON g.tenant_id = m.tenant_id AND g.role = m.role
           WHERE m.active AND g.resource = %s AND %s = ANY(g.actions)
             AND (CASE g.scope WHEN 'all' THEN 4 WHEN 'team' THEN 3 WHEN 'unit' THEN 2 ELSE 1 END) >= %s
           ORDER BY m.created_at, m.user_id""", (inp.resource, inp.action, rank[inp.scope]))
    return [str(r["user_id"]) for r in rows]
