"""Danh sách chọn cho các form của quản trị."""

from barista.api import Ctx, NoInput, ui
from barista.kernel import registry
from barista.modules.admin.base import m
from barista.modules.admin.rules import _ruleable

# ── Lựa chọn cho form ──

@m.query("role_options", resource=None, title="Vai trò")
async def role_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return ui.options(await ctx.all("SELECT key AS value, label FROM core.roles ORDER BY label"))


@m.query("team_options", resource=None, title="Đội", creates="admin.upsert_team")
async def team_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    # tên đội cho người đọc; mã chỉ hiện khi hai đội trùng tên (mã là khoá hệ thống, không phải thứ người dùng cần nhớ)
    return ui.options(await ctx.all(
        """SELECT code AS value, CASE WHEN count(*) OVER (PARTITION BY lower(name)) > 1 THEN name || ' (' || code || ')' ELSE name END AS label
           FROM core.teams ORDER BY name, code"""))


@m.query("member_options", resource=None, title="Người trong công ty")
async def member_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return ui.options(await ctx.all(
        """SELECT u.email AS value, u.name || ' (' || r.label || ')' AS label FROM core.memberships mb
           JOIN core.users u ON u.id = mb.user_id JOIN core.roles r ON r.tenant_id = mb.tenant_id AND r.key = mb.role
           WHERE mb.active ORDER BY u.name"""))


@m.query("resource_options", resource="core.admin", title="Tài nguyên")
async def resource_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    names = registry.grantable()
    dup = {v for v in names.values() if list(names.values()).count(v) > 1}   # khoá kỹ thuật chỉ hiện khi hai tài nguyên trùng tên
    return [{"value": k, "label": f"{v} ({k})" if v in dup else v} for k, v in sorted(names.items(), key=lambda kv: (kv[1], kv[0]))]


@m.query("chain_options", resource="core.admin", title="Chuỗi duyệt")
async def chain_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return ui.options(await ctx.all("SELECT key AS value, label FROM core.approval_chains ORDER BY label"))


@m.query("chain_step_options", resource="core.admin", title="Người duyệt của một bước")
async def chain_step_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    """Mọi kiểu bước ``parse_steps`` hiểu, bằng chữ người đọc: trưởng nhóm, chủ tài khoản, một vai, một người cụ thể."""
    roles = await ctx.all("SELECT key, label FROM core.roles ORDER BY label")
    members = await ctx.all(
        """SELECT u.email, u.name FROM core.memberships mb JOIN core.users u ON u.id = mb.user_id WHERE mb.active ORDER BY u.name""")
    return [{"value": "team_lead", "label": "Trưởng nhóm của người xin"}, {"value": "owner", "label": "Chủ tài khoản"},
            *({"value": f"role:{r['key']}", "label": f"Vai: {r['label']}"} for r in roles),
            *({"value": f"user:{u['email']}", "label": f"Người: {u['name']}"} for u in members)]


@m.query("command_options", resource="core.admin", title="Lệnh nghiệp vụ")
async def command_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return [{"value": op.name, "label": f"{registry.MODULES[op.module]} › {op.title}"}
            for op in sorted(registry.OPS.values(), key=lambda o: o.name)
            if _ruleable(op)]
