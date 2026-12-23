"""Trợ lý được làm gì: chính sách, thang tin cậy, mức tự chủ đặt sẵn."""

from datetime import timedelta
from typing import Any, Literal

from psycopg.types.json import Jsonb

from barista.api import Ctx, Denied, Input, Invalid, NoInput, NotFound, field, today, ui
from barista.kernel import executor, packs, registry
from barista.kernel.fields import Money
from barista.kernel.forms import field_specs
from barista.modules.admin.base import m

# ── Trợ lý (agent) được làm gì ──

AGENT_MODE_LABEL = {"allow": "Tự làm", "propose": "Soạn đề xuất — người bấm", "deny": "Không được"}


@m.query("agent_policies", resource="core.admin", title="Trợ lý được làm gì")
async def agent_policies(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Trợ lý luôn chạy bằng quyền của chính người hỏi (không bao giờ hơn). Bảng này là rào THÊM: trần khai trong code,
    công ty siết thêm được (vd không cho trợ lý soạn phiếu rút tiền), không nới quá trần."""
    pol = {r["command"]: r for r in await ctx.all("SELECT command, mode, daily_cap, money_cap_vnd, basis FROM core.agent_policies")}
    overrides = {c: r["mode"] for c, r in pol.items()}
    trust = await _trust(ctx)
    rec = await _track_record(ctx, trust["window_days"])
    rows = []
    for op in sorted(registry.OPS.values(), key=lambda o: (o.module, o.kind, o.name)):
        if op.internal:
            continue
        r, p = rec.get(op.name, _ZERO), pol.get(op.name)
        promoted = p is not None and p["basis"] is not None
        rows.append({"id": op.name, "module": registry.MODULES[op.module], "title": op.title,
                     "kind": "write" if op.kind == "command" else "read", "ceiling": op.agent,
                     "mode": executor.effective_mode(op, overrides, bool(trust["autorun_low_risk"])), "mode_set": p["mode"] if p else "",
                     "custom": "Công ty nới" if promoted else "Công ty siết" if op.name in overrides
                     else ("Siết cả nhóm" if executor.group_key(op) in overrides
                           else "Công tắc công ty" if trust["autorun_low_risk"] and op.promotable else ""),
                     "proposed": r["proposed"], "approved_pct": f"{r['approved_pct']}%" if r["proposed"] else "", "autoruns": r["autoruns"],
                     "reversed": r["reversed_7d"],
                     "daily_cap": p["daily_cap"] if p else None, "money_cap_vnd": p["money_cap_vnd"] if p else None,
                     "can_promote": "yes" if op.promotable and not promoted and r["proposed"] >= trust["min_proposals"]
                     and r["approved_pct"] >= trust["min_approved_pct"] else "",
                     "promotable": "Nới được" if op.promotable else ""})
    modes = {"allow": "green", "propose": "orange", "deny": "red"}
    ready = sum(1 for x in rows if x["can_promote"])
    return ui.table(rows, header=[await _preset_picker(ctx, overrides, bool(trust["autorun_low_risk"]))], columns=[
        ui.col("module", "Phân hệ"), ui.col("title", "Thao tác", width=240),
        ui.col("kind", "Loại", "badge", labels={"write": "Ghi", "read": "Xem"}, tones={"write": "purple", "read": "blue"}),
        ui.col("mode", "Trợ lý", "badge", labels=AGENT_MODE_LABEL, tones=modes),
        ui.col("ceiling", "Trần (code)", "badge", labels=AGENT_MODE_LABEL), ui.col("custom", ""),
        ui.col("proposed", f"Đề xuất / {trust['window_days']} ngày", "number"), ui.col("approved_pct", "Duyệt nguyên văn"),
        ui.col("autoruns", "Tự làm", "number"), ui.col("reversed", "Bị sửa / huỷ (7 ngày)", "number"), ui.col("daily_cap", "Trần / ngày", "number"), ui.col("money_cap_vnd", "Trần tiền", "money"),
        ui.col("promotable", ""),
    ], title="Trợ lý được làm gì",
        kpis=[ui.kpi("Đủ thành tích để nới", ready, tone="green" if ready else None,
                     hint=f"≥ {trust['min_proposals']} đề xuất, ≥ {trust['min_approved_pct']}% duyệt nguyên văn / {trust['window_days']} ngày"),
              ui.kpi("Đang được tự làm", sum(1 for x in rows if x["custom"] == "Công ty nới"))],
        note="Trợ lý chạy bằng quyền của người hỏi — người không làm được thì trợ lý cũng không. Duyệt phiếu luôn do người bấm. "
             "Lệnh “Nới được” đủ thành tích thì chủ tài khoản nới lên Tự làm (có trần / ngày, trần tiền; lỗi nhiều tự hạ — 0143).")


async def _preset_picker(ctx: Ctx, overrides: dict[str, str], switch: bool) -> dict[str, Any]:
    """Khối chọn mức tự chủ trên đầu màn: mức đang KHỚP dữ liệu (server suy), phiếu nới đang chờ chủ tài khoản (nếu có)."""
    current = preset_of(overrides, switch)
    waiting = await ctx.val("""SELECT input->>'preset' FROM core.approvals WHERE command = 'admin.set_agent_preset' AND status = 'pending'
                               ORDER BY created_at DESC LIMIT 1""")
    auto = f"Tự làm: {', '.join(o.title.lower() for o in _promotable())}"
    facts = {"careful": [], "balanced": [auto, f"Trần {PRESET_CAP['balanced']} lần / ngày / lệnh"],
             "full": [auto, f"Trần {PRESET_CAP['full']} lần / ngày / lệnh"]}
    items = [{"key": k, "title": t, "text": text, "facts": facts[k],
              "action": ui.act("admin.set_agent_preset", t, preset={"preset": k}, style="primary" if k == "balanced" else "default")}
             for k, (t, text) in PRESETS.items()]
    return ui.b_picker("Mức tự chủ của trợ lý", items, current=current if current in PRESETS else "",
                       custom="Chưa chọn" if current == "default" else "Tuỳ chỉnh",
                       note="Nới thêm cần chủ tài khoản duyệt. Siết lại có hiệu lực ngay.",
                       pending=f"{PRESETS[waiting][0]}: chờ chủ tài khoản duyệt" if waiting in PRESETS else "")


@m.query("agent_groups", resource="core.admin", title="Nhóm công cụ của trợ lý")
async def agent_groups(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Một trợ lý, nhiều NHÓM công cụ (mỗi phân hệ một nhóm): tắt một nhóm ⇒ trợ lý không thấy công cụ nào của phân hệ đó ở công ty này
    (vd không cho trợ lý đụng Tài chính); "Chỉ đề xuất" ⇒ mọi lệnh ghi của nhóm chỉ thành thẻ người bấm. Quyền người hỏi vẫn là trần."""
    overrides = {r["command"]: r["mode"] for r in await ctx.all("SELECT command, mode FROM core.agent_policies")}
    on = await packs.enabled(ctx.conn, ctx.p.tenant_id)
    rows = []
    for key, label in registry.MODULES.items():
        ops = [o for o in registry.OPS.values() if o.module == key and not o.internal and o.public is None]
        if not ops or registry.MODULE_PACK.get(key, "base") not in on:
            continue
        g = f"{key}.*"
        rows.append({"id": g, "group": label, "tools": len(ops), "mode": overrides.get(g, ""),
                     "state": {"deny": "off", "propose": "propose"}.get(overrides.get(g, ""), "on")})
    return ui.table(rows, [
        ui.col("group", "Nhóm công cụ"), ui.col("tools", "Số thao tác", "number"),
        ui.col("state", "Trợ lý", "badge", labels={"on": "Theo quyền người hỏi", "propose": "Chỉ đề xuất", "off": "Tắt"},
               tones={"on": "green", "propose": "orange", "off": "red"}),
    ], title="Nhóm công cụ của trợ lý", note="Một trợ lý cầm công cụ theo quyền người hỏi; công ty tắt / siết theo nhóm ở đây, từng thao tác ở "
                                            "“Trợ lý được làm gì”. Chỉ siết được, không nới quá trần khai trong code.")


class SetAgentGroup(Input):
    group: str = field("Nhóm", hidden=True)
    mode: str = field("Trợ lý", "", options={"": "Theo quyền người hỏi", "propose": "Chỉ đề xuất", "deny": "Tắt"})


@m.command("set_agent_group",
           purpose="Quyết định trợ lý được dùng cả nhóm công cụ nào: theo quyền người hỏi, chỉ đề xuất hay tắt.", reversible="Chọn lại chế độ cũ cho nhóm này",
           resource="core.admin", action="manage", title="Bật / tắt nhóm công cụ của trợ lý", agent="deny")
async def set_agent_group(ctx: Ctx, inp: SetAgentGroup) -> dict[str, Any]:
    key = inp.group.removesuffix(".*")
    if key not in registry.MODULES or not inp.group.endswith(".*"):
        raise NotFound(f"Không có nhóm {inp.group}")
    if inp.mode and inp.mode not in ("propose", "deny"):
        raise Invalid("Chế độ không hợp lệ")
    was = await ctx.val("SELECT mode FROM core.agent_policies WHERE command = %s", (inp.group,)) or ""
    if not inp.mode:
        await ctx.exec("DELETE FROM core.agent_policies WHERE command = %s", (inp.group,))
    else:
        await ctx.exec("""INSERT INTO core.agent_policies (command, mode) VALUES (%s, %s)
                          ON CONFLICT (tenant_id, command) DO UPDATE SET mode = EXCLUDED.mode""", (inp.group, inp.mode))
    mode_text = {"": "Theo quyền người hỏi", "propose": "Chỉ đề xuất", "deny": "Tắt"}
    return {"group": inp.group, "mode": inp.mode or "on", "subject": {"label": f"Nhóm công cụ {registry.MODULES[key]}", "open": None},
            "changes": [{"label": "Trợ lý", "before": mode_text.get(was, was), "after": mode_text[inp.mode]}] if was != inp.mode else [],
            "summary": f"Trợ lý — nhóm {registry.MODULES[key]}: " + {"": "theo quyền người hỏi", "propose": "chỉ đề xuất", "deny": "tắt"}[inp.mode]}


# ── Thang tin cậy (0143): nới trợ lý từ "đề xuất" lên "tự làm" theo thành tích, có trần, thu hồi được ──

TRUST_DEFAULTS = {"min_proposals": 20, "min_approved_pct": 95, "window_days": 30, "max_errors_7d": 3, "reverse_days": 7,
                  "autorun_low_risk": 0, "autorun_daily_cap": 20}
_ZERO = {"proposed": 0, "approved": 0, "edited": 0, "dismissed": 0, "approved_pct": 0, "errors_7d": 0, "reversed_7d": 0, "autoruns": 0,
         "auto_money_vnd": 0}
async def _reversals(ctx: Ctx, reverse_days: int) -> dict[str, int]:
    """Số lần trợ lý TỰ LÀM (nhật ký ``ref = autorun:<đối tượng>``) trong 7 ngày qua mà sau đó NGƯỜI chạy một lệnh "đảo" (``Op.undone_by``) trên
    cùng đối tượng trong ``reverse_days`` ngày (cửa sổ là DỮ LIỆU công ty — ``core.agent_trust.reverse_days``) — tín hiệu "làm sai nhưng hợp lệ".
    Lệnh của người lọc ngay trong SQL theo đối tượng của các lần tự làm (review 09/11: không kéo cả 14 ngày lệnh về Python). Mỗi lần tự làm tính tối đa một."""
    rules: dict[str, tuple[str, list[tuple[str, str, str]]]] = {}
    for op in registry.OPS.values():
        if op.promotable and op.target and op.undone_by:
            parsed = []
            for u in op.undone_by:
                cmd, _, cond = u.partition(":")
                k, _, v = cond.partition("=")
                parsed.append((cmd, k, v))
            rules[op.name] = (op.target, parsed)
    if not rules:
        return {}
    autos = await ctx.all("""SELECT command, substr(ref, 9) AS obj, at FROM core.audit_log WHERE via = 'agent' AND status = 'ok' AND ref LIKE 'autorun:%%'
                             AND command = ANY(%s) AND at >= now() - interval '7 days'""", (list(rules),))
    if not autos:
        return {}
    undo_cmds = sorted({c for _, us in rules.values() for c, _, _ in us})
    targets, objs = sorted({t for t, _ in rules.values()}), sorted({a["obj"] for a in autos})
    humans = await ctx.all("""SELECT command, input, at FROM core.audit_log WHERE via = 'human' AND status = 'ok' AND command = ANY(%s)
                              AND at >= now() - interval '7 days'
                              AND EXISTS (SELECT 1 FROM jsonb_each_text(input) kv WHERE kv.key = ANY(%s) AND kv.value = ANY(%s))""",
                           (undo_cmds, targets, objs))
    out: dict[str, int] = {}
    for a in autos:
        target, undos = rules[a["command"]]
        for h in humans:
            inp = h["input"] or {}
            if (a["at"] < h["at"] <= a["at"] + timedelta(days=reverse_days) and str(inp.get(target)) == a["obj"]
                    and any(h["command"] == c and (not k or str(inp.get(k)) == v) for c, k, v in undos)):
                out[a["command"]] = out.get(a["command"], 0) + 1
                break
    return out


async def _rule_required(ctx: Ctx, command: str) -> None:
    """FAIL CLOSED (review an ninh 08/11): nới tự chủ / hạ ngưỡng chỉ chạy khi công ty CÓ luật duyệt cho lệnh đó (executor đã bắt qua chủ tài khoản,
    hoặc ngoại lệ một chủ tài khoản). Công ty chưa có luật (cài trước bản này mà chưa chạy nâng cấp, hoặc ai đó đã bỏ) ⇒ từ chối, không chạy thẳng."""
    if not await ctx.val("SELECT 1 FROM core.approval_rules WHERE command = %s", (command,)):
        raise Denied(f"Công ty chưa có luật duyệt cho “{command}” — cài cấu hình mặc định (luật “Thay đổi quyền truy cập” → chủ tài khoản) trước khi "
                     "nới tự chủ cho trợ lý")


async def _trust(ctx: Ctx) -> dict[str, int]:
    """Ngưỡng tin cậy CÔNG TY đặt (core.agent_trust) — chưa đặt ⇒ mặc định."""
    row = await ctx.one("""SELECT min_proposals, min_approved_pct, window_days, max_errors_7d, reverse_days, autorun_low_risk::int AS autorun_low_risk,
                                  autorun_daily_cap FROM core.agent_trust""")
    return {k: int(row[k]) for k in TRUST_DEFAULTS} if row else dict(TRUST_DEFAULTS)


async def _track_record(ctx: Ctx, window_days: int) -> dict[str, dict[str, int]]:
    """THÀNH TÍCH đề xuất theo lệnh trong ``window_days`` ngày — đếm từ nhật ký thao tác theo cùng VẾT (trợ lý soạn → người xác nhận / sửa / bỏ — 0086),
    không model. ``approved_pct`` = duyệt NGUYÊN VĂN (input lúc bấm = lúc soạn) / đề xuất. Kèm lỗi khi trợ lý chạy thẳng 7 ngày và số lần tự làm."""
    rows = await ctx.all(
        """WITH w AS (SELECT id, command, trace, input, status, via FROM core.audit_log
                     WHERE at >= now() - make_interval(days => %(d)s) AND trace <> ''),
                p AS (SELECT DISTINCT ON (command, trace) command, trace, input FROM w WHERE via = 'agent' AND status = 'proposed'
                      ORDER BY command, trace, id DESC),
                h AS (SELECT DISTINCT ON (command, trace) command, trace, input, status FROM w WHERE via = 'human' AND status IN ('ok', 'dismissed')
                      ORDER BY command, trace, (status = 'ok') DESC, id DESC)
           SELECT p.command, count(*) AS proposed,
                  count(h.trace) FILTER (WHERE h.status = 'ok' AND h.input = p.input) AS approved,
                  count(h.trace) FILTER (WHERE h.status = 'ok' AND h.input <> p.input) AS edited,
                  count(h.trace) FILTER (WHERE h.status = 'dismissed') AS dismissed
           FROM p LEFT JOIN h ON h.command = p.command AND h.trace = p.trace GROUP BY p.command""", {"d": window_days})
    errors = {r["command"]: int(r["n"]) for r in await ctx.all(
        "SELECT command, count(*) AS n FROM core.audit_log WHERE via = 'agent' AND status = 'error' AND at >= now() - interval '7 days' GROUP BY command")}
    auto = {r["command"]: (int(r["runs"]), int(r["money"])) for r in await ctx.all(
        "SELECT command, sum(runs) AS runs, sum(money_vnd) AS money FROM core.agent_autoruns WHERE day >= core.today() - %s GROUP BY command",
        (window_days,))}
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        n, ok_ = int(r["proposed"]), int(r["approved"])
        out[r["command"]] = {**_ZERO, "proposed": n, "approved": ok_, "edited": int(r["edited"]), "dismissed": int(r["dismissed"]),
                             "approved_pct": ok_ * 100 // n if n else 0}
    reversed_ = await _reversals(ctx, (await _trust(ctx))["reverse_days"])
    for c in set(errors) | set(auto) | set(reversed_):
        out.setdefault(c, dict(_ZERO))
    for c, v in out.items():
        v["errors_7d"] = errors.get(c, 0)
        v["reversed_7d"] = reversed_.get(c, 0)
        v["autoruns"], v["auto_money_vnd"] = auto.get(c, (0, 0))
    return out


class SetAgentPolicy(Input):
    command: str = field("Thao tác", options_query="admin.op_options")
    mode: str = field("Trợ lý", "", options={"": "Theo trần (bỏ siết / bỏ nới)", **AGENT_MODE_LABEL})
    daily_cap: int | None = field("Tối đa lần tự làm / ngày", None, ge=1, le=10000, help="Bắt buộc khi nới lên Tự làm; vượt mức ⇒ thành đề xuất")
    money_cap_vnd: Money | None = field("Trần tiền mỗi lần", None, help="Bắt buộc khi nới lệnh có ô tiền; vượt ⇒ thành đề xuất")


def _is_promotion(op: registry.Op | None, inp: SetAgentPolicy) -> bool:
    return op is not None and inp.mode == "allow" and registry.AGENT_MODES.index("allow") > registry.AGENT_MODES.index(op.agent)


async def _promotion_check(ctx: Ctx, op: registry.Op, inp: SetAgentPolicy) -> dict[str, Any]:
    """Điều kiện NỚI (0143), kiểm cả lúc xin (trước khi lập phiếu — sai thì báo ngay) lẫn lúc chạy sau duyệt (thành tích có thể đã đổi): lệnh khai
    ``promotable``, có trần ngày (và tiền nếu lệnh có ô tiền), thành tích đủ ngưỡng công ty. Trả căn cứ lưu kèm chính sách."""
    if not op.promotable:
        raise Invalid(f"Trần của “{op.title}” là “{AGENT_MODE_LABEL[op.agent]}” — chỉ siết thêm được, không nới (lệnh duyệt / quyền / tiền ra "
                      "không bao giờ để trợ lý tự làm)")
    if inp.daily_cap is None:
        raise Invalid("Nới lên Tự làm cần trần số lần / ngày")
    if inp.money_cap_vnd is None and any(s.get("kind") == "money" for s in field_specs(op)):
        raise Invalid(f"“{op.title}” có ô tiền — cần trần tiền mỗi lần")
    trust = await _trust(ctx)
    rec = (await _track_record(ctx, trust["window_days"])).get(inp.command, dict(_ZERO))
    if rec["proposed"] < trust["min_proposals"] or rec["approved_pct"] < trust["min_approved_pct"]:
        raise Invalid(f"Chưa đủ thành tích để nới “{op.title}”: {rec['proposed']} đề xuất, {rec['approved_pct']}% duyệt nguyên văn trong "
                      f"{trust['window_days']} ngày — công ty yêu cầu ≥ {trust['min_proposals']} đề xuất và ≥ {trust['min_approved_pct']}%")
    return {**rec, **trust, "promoted_on": today().isoformat()}


async def _policy_access(ctx: Ctx, inp: SetAgentPolicy) -> str | None:
    """NỚI trên trần (0143) = cấp quyền cho trợ lý ⇒ qua chuỗi đổi quyền (chủ tài khoản — 0029); siết / bỏ siết thì không. Điều kiện nới kiểm ở đây
    TRƯỚC khi lập phiếu — không bắt chủ tài khoản duyệt một yêu cầu sẽ bị từ chối."""
    op = registry.get(inp.command)
    if not _is_promotion(op, inp):
        return None
    assert op is not None
    await _promotion_check(ctx, op, inp)
    cap = f"tối đa {inp.daily_cap} lần / ngày" + (f", mỗi lần ≤ {inp.money_cap_vnd:,} đ".replace(",", ".") if inp.money_cap_vnd is not None else "")
    return f"NỚI trợ lý TỰ LÀM “{op.title}” ({cap})"


@m.command("set_agent_policy",
           purpose="Siết hoặc nới quyền của trợ lý với một thao tác (đề xuất, tự làm, tắt) theo độ tin cậy công ty muốn.", reversible="Đặt lại chế độ cũ (siết bất kỳ lúc nào; nới lại cần chủ tài khoản duyệt)",
           resource="core.admin", action="manage", title="Đặt quyền cho trợ lý", agent="deny", sensitive=_policy_access)
async def set_agent_policy(ctx: Ctx, inp: SetAgentPolicy) -> dict[str, Any]:
    """Siết: bất kỳ lúc nào. NỚI lên "Tự làm" (0143): chỉ lệnh khai ``promotable``, thành tích đề xuất đủ ngưỡng công ty, bắt buộc trần số lần / ngày
    (và trần tiền nếu lệnh có ô tiền); căn cứ (thành tích lúc đặt) lưu kèm; qua chủ tài khoản duyệt."""
    op = registry.get(inp.command)
    if op is None or op.internal:
        raise NotFound(f"Không có thao tác {inp.command}")
    was = await ctx.val("SELECT mode FROM core.agent_policies WHERE command = %s", (inp.command,)) or op.agent
    subject = {"label": f"Quyền của trợ lý với “{op.title}”", "open": None}
    if not inp.mode:
        await ctx.exec("DELETE FROM core.agent_policies WHERE command = %s", (inp.command,))
        return {"command": inp.command, "mode": op.agent, "summary": f"“{op.title}”: trợ lý theo trần — {AGENT_MODE_LABEL[op.agent].lower()}", "subject": subject,
                "changes": [{"label": "Trợ lý được", "before": AGENT_MODE_LABEL[was], "after": AGENT_MODE_LABEL[op.agent]}] if was != op.agent else []}
    modes = registry.AGENT_MODES
    if inp.mode not in modes:
        raise Invalid("Chế độ không hợp lệ")
    basis: dict[str, Any] | None = None
    if modes.index(inp.mode) > modes.index(op.agent):
        if inp.mode != "allow":
            raise Invalid(f"Trần của “{op.title}” là “{AGENT_MODE_LABEL[op.agent]}” — chỉ siết thêm được, không nới")
        await _rule_required(ctx, "admin.set_agent_policy")   # không có luật ⇒ không chạy thẳng (fail closed)
        basis = await _promotion_check(ctx, op, inp)   # kiểm lại sau duyệt: thành tích lúc chạy mới là căn cứ
    await ctx.exec("""INSERT INTO core.agent_policies (command, mode, daily_cap, money_cap_vnd, basis, set_by, set_at) VALUES (%s, %s, %s, %s, %s, %s, now())
                      ON CONFLICT (tenant_id, command) DO UPDATE SET mode = EXCLUDED.mode, daily_cap = EXCLUDED.daily_cap,
                          money_cap_vnd = EXCLUDED.money_cap_vnd, basis = EXCLUDED.basis, set_by = EXCLUDED.set_by, set_at = now()""",
                   (inp.command, inp.mode, inp.daily_cap if basis else None, inp.money_cap_vnd if basis else None, Jsonb(basis) if basis else None,
                    ctx.p.user_id))
    what = "NỚI — trợ lý tự làm" if basis else f"siết — {AGENT_MODE_LABEL[inp.mode].lower()}"
    return {"command": inp.command, "mode": inp.mode, "promoted": basis is not None, "summary": f"“{op.title}”: {what}", "subject": subject,
            "changes": [{"label": "Trợ lý được", "before": AGENT_MODE_LABEL[was], "after": AGENT_MODE_LABEL[inp.mode]}] if was != inp.mode else []}


class SetAgentTrust(Input):
    min_proposals: int = field("Trợ lý phải có ít nhất bao nhiêu đề xuất đã duyệt", 20, ge=1, le=10000, help="Tính trong khoảng ngày bên dưới")
    min_approved_pct: int = field("Tỉ lệ đề xuất được duyệt nguyên văn tối thiểu (%)", 95, ge=0, le=100)
    window_days: int = field("Tính thành tích trong bao nhiêu ngày gần nhất", 30, ge=7, le=365, group="Điều chỉnh sâu hơn")
    max_errors_7d: int = field("Quá bao nhiêu lỗi trong 7 ngày thì trợ lý bị hạ về chỉ đề xuất", 3, ge=1, le=100, group="Điều chỉnh sâu hơn",
                               help="Lỗi gồm việc bị người sửa hoặc huỷ")
    reverse_days: int = field("Người sửa / huỷ trong bao nhiêu ngày sau lần trợ lý tự làm thì tính là sai", 7, ge=1, le=30, group="Điều chỉnh sâu hơn")
    autorun_low_risk: bool = field("Cho trợ lý làm ngay các việc rủi ro thấp, đảo lại được (có nút Hoàn tác)", False, group="Điều chỉnh sâu hơn",
                                   help="Tắt = trợ lý chỉ soạn đề xuất, trừ lệnh đã nới riêng")
    autorun_daily_cap: int = field("Mỗi lệnh được tự làm tối đa bao nhiêu lần mỗi ngày", 20, ge=1, le=10000, group="Điều chỉnh sâu hơn")


def _loosens(cur: dict[str, int], inp: SetAgentTrust) -> bool:
    """Dễ nới hơn: hạ số đề xuất / tỉ lệ, nâng số lỗi chịu được, hoặc ĐỔI cửa sổ (dài ra gom thêm đề xuất cũ, ngắn lại bỏ lần bị bỏ — review 08/11)."""
    return (inp.min_proposals < cur["min_proposals"] or inp.min_approved_pct < cur["min_approved_pct"] or inp.max_errors_7d > cur["max_errors_7d"]
            or inp.window_days != cur["window_days"] or inp.reverse_days < cur["reverse_days"]   # cửa sổ đảo ngắn hơn = bỏ sót đảo = nới
            or (inp.autorun_low_risk and not cur["autorun_low_risk"]) or inp.autorun_daily_cap > cur["autorun_daily_cap"])   # bật công tắc / nâng trần = nới


async def _trust_access(ctx: Ctx, inp: SetAgentTrust) -> str | None:
    """Nới ngưỡng ⇒ chủ tài khoản duyệt; siết thì không."""
    if _loosens(await _trust(ctx), inp):
        return (f"NỚI ngưỡng tin cậy trợ lý: ≥ {inp.min_proposals} đề xuất, ≥ {inp.min_approved_pct}% duyệt nguyên văn / {inp.window_days} ngày; "
                f"tự hạ khi ≥ {inp.max_errors_7d} lỗi / 7 ngày")
    return None


@m.command("set_agent_trust",
           purpose="Đặt ngưỡng thành tích để một thao tác của trợ lý được nới lên Tự làm.", reversible="Chạy lại lệnh với ngưỡng cũ",
           resource="core.admin", action="manage", title="Đặt ngưỡng tin cậy của trợ lý", agent="deny", sensitive=_trust_access)
async def set_agent_trust(ctx: Ctx, inp: SetAgentTrust) -> dict[str, Any]:
    """Ngưỡng để một lệnh được nới lên Tự làm là DỮ LIỆU công ty (0143): công ty cẩn thận giữ 95%, công ty tin trợ lý đặt 90% — code chỉ kiểm."""
    cur = await _trust(ctx)
    if _loosens(cur, inp):
        await _rule_required(ctx, "admin.set_agent_trust")   # nới ngưỡng mà không có luật duyệt ⇒ từ chối (fail closed)
    await ctx.exec("""INSERT INTO core.agent_trust (min_proposals, min_approved_pct, window_days, max_errors_7d, reverse_days, autorun_low_risk,
                                                    autorun_daily_cap, updated_by, updated_at)
                      VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
                      ON CONFLICT (tenant_id) DO UPDATE SET min_proposals = EXCLUDED.min_proposals, min_approved_pct = EXCLUDED.min_approved_pct,
                          window_days = EXCLUDED.window_days, max_errors_7d = EXCLUDED.max_errors_7d, reverse_days = EXCLUDED.reverse_days,
                          autorun_low_risk = EXCLUDED.autorun_low_risk, autorun_daily_cap = EXCLUDED.autorun_daily_cap,
                          updated_by = EXCLUDED.updated_by, updated_at = now()""",
                   (inp.min_proposals, inp.min_approved_pct, inp.window_days, inp.max_errors_7d, inp.reverse_days, inp.autorun_low_risk,
                    inp.autorun_daily_cap, ctx.p.user_id))
    changes = [{"label": lbl, "before": str(cur[k]), "after": str(getattr(inp, k))} for lbl, k in
               (("Số đề xuất tối thiểu", "min_proposals"), ("Tỉ lệ duyệt nguyên văn tối thiểu (%)", "min_approved_pct"), ("Cửa sổ tính (ngày)", "window_days"),
                ("Lỗi tối đa trong 7 ngày", "max_errors_7d"), ("Ngày tính là sửa sai", "reverse_days"), ("Tự làm tối đa mỗi ngày", "autorun_daily_cap"))
               if cur.get(k) != getattr(inp, k)]
    return {"subject": {"label": "Ngưỡng tin cậy của trợ lý", "open": None}, "changes": changes,
            "summary": f"Ngưỡng tin cậy: ≥ {inp.min_proposals} đề xuất, ≥ {inp.min_approved_pct}% duyệt nguyên văn trong {inp.window_days} ngày; "
                       f"tự hạ khi ≥ {inp.max_errors_7d} lỗi / 7 ngày; lệnh rủi ro thấp đảo được: "
                       + (f"trợ lý làm ngay (≤ {inp.autorun_daily_cap} lần / ngày / lệnh)" if inp.autorun_low_risk else "chỉ đề xuất")}


# ── Mức tự chủ đặt sẵn (0144 "preset chỉ là GIAO DIỆN"): ba gói tên gọi GHI vào dữ liệu đã có (công tắc ``core.agent_trust`` + ``core.agent_policies``),
# không máy móc mới. Mức đang áp SUY từ dữ liệu (không lưu tên preset) ⇒ ai sửa một lệnh / một nhóm là màn ghi "Tuỳ chỉnh". Áp một mức = đặt LẠI cấu
# hình tự chủ cho khớp mức đó (dòng chính sách từng lệnh bị thay; nhóm "Tắt" ở màn Nhóm công cụ giữ nguyên — đó là chuyện trợ lý có công cụ hay không).

PRESETS: dict[str, tuple[str, str]] = {
    "careful": ("Thận trọng", "Trợ lý chỉ soạn đề xuất. Mọi việc ghi chờ người bấm."),
    "balanced": ("Cân bằng", "Việc nhỏ đảo được trợ lý làm ngay, có nút Hoàn tác. Còn lại chờ người bấm."),
    "full": ("Toàn quyền", "Như Cân bằng, trần cao hơn. Tiền, duyệt phiếu, đổi quyền vẫn luôn do người."),
}
PRESET_CAP = {"careful": 20, "balanced": 20, "full": 50}   # trần lần tự làm / ngày / lệnh của mức


def _write_groups() -> list[str]:
    """Nhóm công cụ có lệnh GHI trợ lý gọi được (mỗi phân hệ một nhóm) — "Thận trọng" đặt cả nhóm "chỉ đề xuất"."""
    return sorted({executor.group_key(o) for o in registry.OPS.values() if o.kind == "command" and not o.internal and o.public is None})


def _promotable() -> list[registry.Op]:
    return sorted((o for o in registry.OPS.values() if o.promotable and not o.internal), key=lambda o: o.name)


async def _autonomy(ctx: Ctx) -> tuple[dict[str, str], bool, int]:
    """(chính sách {lệnh | nhóm: mode}, công tắc, trần công tắc) — cấu hình tự chủ hiện tại của công ty."""
    on, cap = await executor.autorun_switch(ctx.conn)
    return await executor.policy_overrides(ctx.conn), on, cap


def preset_of(overrides: dict[str, str], switch: bool) -> str:
    """Mức đặt sẵn KHỚP dữ liệu: careful / balanced / full; "default" = chưa chọn (công ty mới: tắt, không dòng nào); "" = tuỳ chỉnh."""
    per_op = {c: v for c, v in overrides.items() if not c.endswith(".*")}
    groups = {c: v for c, v in overrides.items() if c.endswith(".*")}
    soft = any(v == "propose" for v in groups.values())
    if not switch and not per_op and all(groups.get(g) in ("propose", "deny") for g in _write_groups()):
        return "careful"
    if not switch and not per_op and not soft:
        return "default"
    if switch and not soft and not per_op:
        return "balanced"
    if switch and not soft and per_op == {o.name: "allow" for o in _promotable()}:
        return "full"
    return ""


def _preset_target(preset: str, overrides: dict[str, str]) -> tuple[dict[str, str], bool]:
    """Chính sách + công tắc SAU khi áp mức: nhóm đang "Tắt" giữ nguyên, mọi dòng khác theo mức."""
    off = {g: v for g, v in overrides.items() if g.endswith(".*") and v == "deny"}
    if preset == "careful":
        return {**{g: "propose" for g in _write_groups()}, **off}, False
    if preset == "full":
        return {**off, **{o.name: "allow" for o in _promotable()}}, True
    return off, True


def _loosened(cur: dict[str, str], cur_on: bool, new: dict[str, str], new_on: bool) -> list[registry.Op]:
    """Lệnh trợ lý được làm NHIỀU hơn sau thay đổi (so bằng chính ``decide`` qua ``effective_mode`` — không tự tính)."""
    rank = registry.AGENT_MODES.index
    return [o for o in sorted(registry.OPS.values(), key=lambda o: o.name) if not o.internal and o.public is None
            and rank(executor.effective_mode(o, new, new_on)) > rank(executor.effective_mode(o, cur, cur_on))]


class SetAgentPreset(Input):
    preset: Literal["careful", "balanced", "full"] = field("Mức tự chủ", options={k: v[0] for k, v in PRESETS.items()})


async def _preset_change(ctx: Ctx, inp: SetAgentPreset) -> tuple[dict[str, str], bool, list[registry.Op], bool]:
    cur, on, cap = await _autonomy(ctx)
    new, new_on = _preset_target(inp.preset, cur)
    return new, new_on, _loosened(cur, on, new, new_on), new_on and PRESET_CAP[inp.preset] > cap


async def _preset_access(ctx: Ctx, inp: SetAgentPreset) -> str | None:
    """NỚI (thêm lệnh trợ lý tự làm, nâng trần) ⇒ chủ tài khoản duyệt cả mức một lần, phiếu nói rõ nới những gì; siết ⇒ áp ngay. Duyệt mức thay cho
    ngưỡng thành tích từng lệnh (0143) — vì vậy phiếu phải liệt kê đủ."""
    _, _, loose, cap_up = await _preset_change(ctx, inp)
    if not loose and not cap_up:
        return None
    names = ", ".join(o.title for o in loose)
    what = f"Bật {PRESETS[inp.preset][0]}: trợ lý tự làm {len(loose)} lệnh — {names}" if loose else f"Bật {PRESETS[inp.preset][0]}"
    if cap_up:
        what += f"; trần {PRESET_CAP[inp.preset]} lần / ngày / lệnh"
    return what + " (vẫn có Hoàn tác; tiền, duyệt phiếu, đổi quyền luôn do người)"


@m.command("set_agent_preset",
           purpose="Chọn mức tự chủ đặt sẵn cho trợ lý thay vì chỉnh từng lệnh.", reversible="Chọn lại mức trước (chỉnh riêng từng lệnh đã bị mức mới thay thì không tự quay lại)",
           resource="core.admin", action="manage", title="Chọn mức tự chủ của trợ lý", agent="deny", sensitive=_preset_access)
async def set_agent_preset(ctx: Ctx, inp: SetAgentPreset) -> dict[str, Any]:
    """Ghi mức đặt sẵn vào dữ liệu đã có: công tắc + trần (``core.agent_trust``) và dòng chính sách (``core.agent_policies``). "Toàn quyền" ghi dòng
    nới từng lệnh ``promotable`` có căn cứ "mức Toàn quyền, chủ tài khoản duyệt" — vòng quét tự hạ vẫn áp như lệnh nới tay."""
    cur, _, _ = await _autonomy(ctx)
    new, new_on, loose, cap_up = await _preset_change(ctx, inp)
    if loose or cap_up:
        await _rule_required(ctx, "admin.set_agent_preset")   # nới mà công ty không có luật duyệt ⇒ từ chối (fail closed)
    cap = PRESET_CAP[inp.preset]
    for command in set(cur) - set(new):
        await ctx.exec("DELETE FROM core.agent_policies WHERE command = %s", (command,))
    basis = Jsonb({"preset": inp.preset, "promoted_on": today().isoformat()})
    for command, mode in new.items():
        if cur.get(command) == mode and mode != "allow":
            continue
        await ctx.exec("""INSERT INTO core.agent_policies (command, mode, daily_cap, basis, set_by, set_at) VALUES (%s, %s, %s, %s, %s, now())
                          ON CONFLICT (tenant_id, command) DO UPDATE SET mode = EXCLUDED.mode, daily_cap = EXCLUDED.daily_cap, money_cap_vnd = NULL,
                              basis = EXCLUDED.basis, set_by = EXCLUDED.set_by, set_at = now()""",
                       (command, mode, cap if mode == "allow" else None, basis if mode == "allow" else None, ctx.p.user_id))
    t = TRUST_DEFAULTS
    await ctx.exec("""INSERT INTO core.agent_trust (min_proposals, min_approved_pct, window_days, max_errors_7d, reverse_days, autorun_low_risk,
                                                    autorun_daily_cap, updated_by, updated_at)
                      VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
                      ON CONFLICT (tenant_id) DO UPDATE SET autorun_low_risk = EXCLUDED.autorun_low_risk, autorun_daily_cap = EXCLUDED.autorun_daily_cap,
                          updated_by = EXCLUDED.updated_by, updated_at = now()""",
                   (t["min_proposals"], t["min_approved_pct"], t["window_days"], t["max_errors_7d"], t["reverse_days"], new_on, cap, ctx.p.user_id))
    title = PRESETS[inp.preset][0]
    return {"preset": inp.preset, "loosened": [o.name for o in loose],
            "summary": f"Trợ lý: {title}" + (f" — tự làm {', '.join(o.title for o in loose)}" if loose else "")}


@m.command("review_agent_policies", resource="core.admin", title="Rà lệnh trợ lý được tự làm", internal=True, agent="deny",
           always="rào an toàn của trợ lý: lệnh đã nới mà trợ lý làm lỗi / bị đảo quá ngưỡng thì tự HẠ về đề xuất — tắt là để trợ lý tiếp tục tự làm sai", sweep="SELECT DISTINCT tenant_id FROM core.agent_policies WHERE mode = 'allow' AND basis IS NOT NULL")
async def review_agent_policies(ctx: Ctx, inp: NoInput) -> dict[str, int]:
    """Vòng quét (quyền hệ thống): lệnh được nới mà trong 7 ngày trợ lý tự làm LỖI + bị người ĐẢO (sửa / huỷ — ``_reversals``) đạt ngưỡng công ty ⇒
    tự hạ về đề xuất (gỡ dòng nới), báo chủ tài khoản — nới lại phải qua duyệt như lần đầu. Lời báo mẫu, không gọi model."""
    trust = await _trust(ctx)
    rec = await _track_record(ctx, 7)
    owners = [r["user_id"] for r in await ctx.all("SELECT user_id FROM core.memberships WHERE owner AND active")]
    demoted = 0
    promoted = {r["command"] for r in await ctx.all("SELECT command FROM core.agent_policies WHERE mode = 'allow' AND basis IS NOT NULL")}
    # lệnh chạy dưới CÔNG TẮC (0144): promotable, công ty bật công tắc, chưa có dòng chính sách riêng
    overrides = set(await executor.policy_overrides(ctx.conn))
    under_switch = {o.name for o in registry.OPS.values() if o.promotable and o.name not in overrides} if trust["autorun_low_risk"] else set()
    for command in sorted(promoted | under_switch):
        rc = rec.get(command, {})
        errs, back = rc.get("errors_7d", 0), rc.get("reversed_7d", 0)
        if errs + back < trust["max_errors_7d"]:
            continue
        r = {"command": command}
        if command in promoted:
            await ctx.exec("DELETE FROM core.agent_policies WHERE command = %s", (command,))
        else:   # dưới công tắc: GHI một dòng siết "propose" cho đúng lệnh — công tắc vẫn bật cho lệnh khác, người thấy trên màn vì sao
            await ctx.exec("""INSERT INTO core.agent_policies (command, mode, set_by, set_at) VALUES (%s, 'propose', NULL, now())
                              ON CONFLICT (tenant_id, command) DO UPDATE SET mode = 'propose', basis = NULL, set_at = now()""", (command,))
        op = registry.get(r["command"])
        title = op.title if op else r["command"]
        await ctx.notify(owners, kind="agent_trust", title=f"Trợ lý bị hạ về đề xuất: {title}",
                         body=f"Trong 7 ngày: {errs} lỗi khi tự làm, {back} lần người sửa / huỷ việc trợ lý đã làm (ngưỡng {trust['max_errors_7d']}). "
                              "Rõ nguyên nhân rồi nới lại ở “Trợ lý được làm gì”.",
                         open={"query": "admin.agent_policies", "input": {}}, key=f"agent_trust:{r['command']}:{today()}")
        demoted += 1
    return {"demoted": demoted}


@m.query("op_options", resource="core.admin", title="Mọi thao tác")
async def op_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return [{"value": op.name, "label": f"{registry.MODULES[op.module]} › {op.title}"}
            for op in sorted(registry.OPS.values(), key=lambda o: o.name) if not op.internal]
