"""Chuỗi duyệt & luật duyệt."""

from typing import Any

from psycopg.types.json import Jsonb

from barista.api import Ctx, Input, Invalid, NoInput, NotFound, field, ui
from barista.kernel import registry
from barista.kernel.fields import has_secret
from barista.kernel.text import snake_from_name
from barista.modules.admin.base import m

# ── Chuỗi duyệt & luật duyệt ──

def parse_steps(text: str) -> list[dict[str, Any]]:
    """'team_lead > role:accountant > user:gd@cty.vn' → các bước."""
    steps: list[dict[str, Any]] = []
    for raw in text.split(">"):
        t = raw.strip()
        if t == "team_lead":
            steps.append({"kind": "team_lead"})
        elif t.startswith("role:") and t[5:].strip():
            steps.append({"kind": "role", "role": t[5:].strip()})
        elif t.startswith("user:") and "@" in t:
            steps.append({"kind": "user", "email": t[5:].strip().lower()})
        elif t == "owner":
            steps.append({"kind": "owner"})
        elif t:
            raise Invalid(f"Bước “{t}” không hiểu — dùng team_lead, role:<mã vai trò>, user:<email>, owner")
    if not steps:
        raise Invalid("Chuỗi duyệt cần ít nhất một bước")
    return steps


def format_steps(steps: list[dict[str, Any]], role_labels: dict[str, str]) -> str:
    out = []
    for s in steps:
        if s["kind"] == "team_lead":
            out.append("Trưởng nhóm của người xin")
        elif s["kind"] == "role":
            out.append(role_labels.get(s["role"], s["role"]))
        elif s["kind"] == "owner":
            out.append("Chủ tài khoản")
        else:
            out.append(s.get("email", ""))
    return " → ".join(out)


@m.query("chains", resource="core.admin", title="Chuỗi duyệt")
async def chains(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    roles = {r["key"]: r["label"] for r in await ctx.all("SELECT key, label FROM core.roles")}
    rules = await ctx.all("SELECT command, chain FROM core.approval_rules")
    rows = []
    for c in await ctx.all("SELECT key, label, steps FROM core.approval_chains ORDER BY label"):
        used = [registry.OPS[r["command"]].title for r in rules if r["chain"] == c["key"] and r["command"] in registry.OPS]
        rows.append({"id": c["key"], "key": c["key"], "label": c["label"], "steps": format_steps(c["steps"], roles),
                     "rules": ", ".join(used)})
    return ui.table(rows, [
        ui.col("label", "Chuỗi"), ui.col("steps", "Các bước", width=320),
        ui.col("rules", "Bắt buộc cho lệnh", width=240),
    ], title="Chuỗi duyệt", note="Chuỗi mặc định đi kèm các gói đang bật (gói tự dùng chuỗi của mình cho lệnh của gói). "
                                 "“Bắt buộc cho lệnh” = luật duyệt: lệnh đó luôn tạo phiếu thay vì chạy thẳng.")


class ChainStep(Input):
    who: str = field("Ai duyệt", options_query="admin.chain_step_options", example="team_lead")


class SetChain(Input):
    key: str = field("Sửa chuỗi có sẵn", "", options_query="admin.chain_options", example="deal_cancel", max_length=40, group="Thêm chi tiết",
                     placeholder="Chuỗi mới — máy đặt mã từ tên", help="Chọn chuỗi để đổi; để trống khi thêm chuỗi mới")
    label: str = field("Tên", example="Huỷ hợp đồng", max_length=80)
    approvers: list[ChainStep] = field("Các bước duyệt, theo thứ tự", [], help="Mỗi dòng một bước: người duyệt bước đầu ở trên cùng")
    steps: str = field("Viết tay các bước", "", example="team_lead > role:director", group="Thêm chi tiết",
                       help="Dùng thay bảng trên (nhập Excel, trợ lý): cách nhau bằng “>”: team_lead · role:<mã vai trò> · user:<email> · owner (chủ tài khoản)")


def _chain_text(inp: SetChain) -> str:
    """Các bước dạng chữ ``team_lead > role:x``: bảng chọn (``approvers``) nếu có, không thì ô viết tay (``steps``) — nhập Excel / trợ lý."""
    return " > ".join(a.who for a in inp.approvers) if inp.approvers else inp.steps


async def _chain_key(ctx: Ctx, inp: SetChain) -> str:
    if inp.key:
        return inp.key
    return snake_from_name(inp.label, {r["key"] for r in await ctx.all("SELECT key FROM core.approval_chains")}, limit=40, letters_only=True)   # khoá chuỗi chỉ [a-z_]


async def _chain_access(ctx: Ctx, inp: SetChain) -> str | None:
    return f"chuỗi “{inp.label}” ({await _chain_key(ctx, inp)}): {_chain_text(inp)}"


@m.command("set_chain",
           purpose="Quy định ai duyệt, theo thứ tự nào, cho các việc nhạy cảm như tiền và quyền.", reversible="Chạy lại lệnh với các bước duyệt cũ",
           resource="core.admin", action="manage", title="Thêm / sửa chuỗi duyệt", sensitive=_chain_access)
async def set_chain(ctx: Ctx, inp: SetChain) -> dict[str, Any]:
    steps = parse_steps(_chain_text(inp))
    key = await _chain_key(ctx, inp)
    for s in steps:
        if s["kind"] == "role" and not await ctx.val("SELECT 1 FROM core.roles WHERE key = %s", (s["role"],)):
            raise NotFound(f"Không có vai trò {s['role']}")
    was = await ctx.val("SELECT steps FROM core.approval_chains WHERE key = %s", (key,))
    await ctx.exec(
        """INSERT INTO core.approval_chains (key, label, steps) VALUES (%s, %s, %s)
           ON CONFLICT (tenant_id, key) DO UPDATE SET label = EXCLUDED.label, steps = EXCLUDED.steps""",
        (key, inp.label, Jsonb(steps)))
    roles = {r["key"]: r["label"] for r in await ctx.all("SELECT key, label FROM core.roles")}
    return {"key": key, "steps": steps, "subject": {"label": f"Chuỗi duyệt “{inp.label}” ({key})", "open": None},
            "changes": [{"label": "Các bước duyệt", "before": format_steps(was, roles) if was else "Chuỗi mới", "after": format_steps(steps, roles)}]}


class SetRule(Input):
    command: str = field("Lệnh", options_query="admin.command_options")
    chain: str = field("Chuỗi duyệt", "", options_query="admin.chain_options", help="Để trống = bỏ luật, lệnh chạy thẳng")


async def _rule_access(ctx: Ctx, inp: SetRule) -> str | None:
    op = registry.get(inp.command)
    title = op.title if op else inp.command
    return f"“{title}” phải qua chuỗi {inp.chain}" if inp.chain else f"BỎ luật duyệt của “{title}”"


def _ruleable(op: registry.Op | None) -> bool:
    """Lệnh đặt luật duyệt được: lệnh nghiệp vụ + lệnh quản trị (0029: đổi quyền / vai / luật qua chủ tài khoản). Lệnh lõi (duyệt phiếu, thông báo…),
    lệnh nội bộ và lệnh nhận khoá / địa chỉ bí mật (``field(secret=True)``) thì không."""
    return op is not None and op.kind == "command" and not op.internal and op.module != "core" and not has_secret(op.input)


@m.command("set_rule",
           purpose="Quyết định lệnh nào luôn phải có người duyệt trước khi chạy.", reversible="Chạy lại lệnh với chuỗi duyệt cũ (hoặc để trống chuỗi để bỏ luật)",
           resource="core.admin", action="manage", title="Đặt luật duyệt cho lệnh", sensitive=_rule_access)
async def set_rule(ctx: Ctx, inp: SetRule) -> dict[str, Any]:
    """Luật của chính lệnh này mặc định qua chủ tài khoản (0029) ⇒ bỏ bảo vệ của lệnh quản trị cũng phải duyệt."""
    was = await ctx.val("SELECT chain FROM core.approval_rules WHERE command = %s", (inp.command,))
    if not _ruleable(registry.get(inp.command)) and (inp.chain or not was):   # luật đã có từ trước thì vẫn bỏ được
        raise Invalid("Chỉ đặt luật duyệt cho lệnh nghiệp vụ / quản trị, và không cho lệnh nhận khoá bí mật")
    if inp.chain:
        await ctx.exec(
            """INSERT INTO core.approval_rules (command, chain) VALUES (%s, %s)
               ON CONFLICT (tenant_id, command) DO UPDATE SET chain = EXCLUDED.chain""", (inp.command, inp.chain))
    else:
        await ctx.exec("DELETE FROM core.approval_rules WHERE command = %s", (inp.command,))
    return {"command": inp.command, "chain": inp.chain or None, "subject": {"label": f"Luật duyệt của “{registry.OPS[inp.command].title}”", "open": None},
            "changes": [{"label": "Chuỗi duyệt", "before": was or "Chạy thẳng, không cần duyệt", "after": inp.chain or "Chạy thẳng, không cần duyệt"}]}
