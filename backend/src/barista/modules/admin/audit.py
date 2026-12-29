"""Nhật ký, sự kiện lỗi và sức khoẻ của việc gửi đi."""

from typing import Any
from uuid import UUID

from barista.api import Ctx, Event, Input, Invalid, NoInput, NotFound, field, today, ui, zone
from barista.kernel import registry
from barista.modules.admin.base import GrantQuery, m, members_with_grant

# ── Nhật ký & sự kiện ──

AUDIT_STATUS = {"ok": "Thành công", "pending_approval": "Chờ duyệt", "denied": "Bị chặn quyền", "invalid": "Dữ liệu sai",
                "not_found": "Không thấy", "conflict": "Trùng", "error": "Lỗi hệ thống"}
AUDIT_TONES = {"ok": "green", "pending_approval": "orange", "denied": "red", "invalid": "orange", "not_found": "gray",
               "conflict": "orange", "error": "red"}


class AuditFilter(Input):
    status: str = field("Trạng thái", "", options={"": "Tất cả", **AUDIT_STATUS}, primary=True)
    limit: int = field("Số dòng", 300, ge=1, le=2000, group="Thêm điều kiện")


def _operator_commands() -> list[str]:
    """Lệnh của nhà vận hành (chính sách trợ lý AI — 0193): nhật ký có ghi (người vận hành + lý do), nhưng không hiện ở Nhật ký thao tác của khách."""
    return [k for k in registry.OPS if registry.operator_command(k)]


@m.query("audit", resource="core.audit", title="Nhật ký thao tác")
async def audit(ctx: Ctx, inp: AuditFilter) -> dict[str, Any]:
    rows = await ctx.all(
        """SELECT a.id, a.at, coalesce(u.name, CASE WHEN a.system THEN 'Hệ thống' END) AS who, a.command, a.status, a.error,
                  cardinality(a.approved_by) > 0 AS approved
           FROM core.audit_log a LEFT JOIN core.users u ON u.id = a.user_id
           WHERE (%(s)s = '' OR a.status = %(s)s) AND NOT a.command = ANY(%(op)s) ORDER BY a.at DESC LIMIT %(n)s""",
        {"s": inp.status, "n": inp.limit, "op": _operator_commands()})
    for r in rows:
        op = registry.OPS.get(r["command"])
        r["title"] = (op.title if op else r["command"]) + (" (sau duyệt)" if r["approved"] else "")
    denied = sum(1 for r in rows if r["status"] == "denied")
    broken = await ctx.val("SELECT count(*) FROM core.audit_log WHERE status = 'error' AND at > now() - interval '7 days'")
    return ui.table(rows, [
        ui.col("at", "Lúc", "datetime"), ui.col("who", "Người"), ui.col("title", "Thao tác"),
        ui.col("status", "Kết quả", "badge", labels=AUDIT_STATUS, tones=AUDIT_TONES), ui.col("error", "Chi tiết", width=320),
    ], title="Nhật ký thao tác", limit=inp.limit, kpis=[ui.kpi("Bị chặn quyền", denied, tone="red" if denied else None),
                                                        ui.kpi("Lỗi hệ thống 7 ngày", broken, tone="red" if broken else None,
                                                               hint="Lọc “Lỗi hệ thống” để xem chi tiết kỹ thuật")])


TRACE_SOURCE = {"chat": "Trò chuyện", "morning": "Đề xuất buổi sáng", "work": "Việc theo dõi", "auto": "Luật tự động", "mcp": "Ứng dụng AI (MCP)"}


def _step(r: dict[str, Any]) -> str:
    if r["via"] == "agent":
        return "Trợ lý soạn đề xuất" if r["status"] == "proposed" else "Trợ lý làm"
    return "Người xác nhận" if r["trace"] else "Người làm"


class TrailIn(Input):
    days: int = field("Số ngày", 7, ge=1, le=90)


@m.query("agent_actions", resource="core.audit", title="Hành động của trợ lý")
async def agent_actions(ctx: Ctx, inp: TrailIn) -> dict[str, Any]:
    """MỌI thao tác dính tới trợ lý (migration 001): trợ lý soạn / làm, và lần NGƯỜI xác nhận đề xuất đó — cùng mã vết với lượt / đề xuất /
    việc đã sinh ra nó. Bấm một dòng ⇒ cả chuỗi của vết đó. Trong phạm vi người xem được Nhật ký (RLS ``core.audit``)."""
    rows = await ctx.all(
        """SELECT a.id, a.at, a.trace, a.via, a.command, a.status, a.error, coalesce(u.name, 'Hệ thống') AS who
           FROM core.audit_log a LEFT JOIN core.users u ON u.id = a.user_id
           WHERE (a.via = 'agent' OR a.trace <> '') AND a.at > now() - make_interval(days => %s)
           ORDER BY a.at DESC LIMIT 500""", (inp.days,))
    for r in rows:
        op = registry.OPS.get(r["command"])
        r["title"] = op.title if op else r["command"]
        r["source"] = TRACE_SOURCE.get(r["trace"].split(":")[0], "Khác") if r["trace"] else "—"
        r["step"] = _step(r)
    confirmed = sum(1 for r in rows if r["step"] == "Người xác nhận" and r["status"] == "ok")
    return ui.table(rows, [
        ui.col("at", "Lúc", "datetime"), ui.col("source", "Nguồn"), ui.col("step", "Bước"), ui.col("who", "Người"),
        ui.col("title", "Thao tác", width=240), ui.col("status", "Kết quả", "badge", labels={**AUDIT_STATUS, "proposed": "Đề xuất"},
                                                     tones={**AUDIT_TONES, "proposed": "blue"}),
    ], title="Hành động của trợ lý", limit=500, kpis=[
        ui.kpi("Trợ lý soạn đề xuất", sum(1 for r in rows if r["step"] == "Trợ lý soạn đề xuất")),
        ui.kpi("Người xác nhận", confirmed), ui.kpi("Trợ lý tự làm", sum(1 for r in rows if r["step"] == "Trợ lý làm")),
    ], note="Trợ lý chạy bằng quyền người dùng; lệnh ghi phần lớn chỉ thành đề xuất — người xác nhận mới ghi. Bấm một dòng để xem cả chuỗi.",
        empty="Chưa có hành động nào của trợ lý trong kỳ.")


class TraceRef(Input):
    audit_id: int = field("Dòng nhật ký", hidden=True)


@m.query("trace", resource="core.audit", title="Chuỗi hành động")
async def trace(ctx: Ctx, inp: TraceRef) -> dict[str, Any]:
    """Cả chuỗi của một vết: lượt / đề xuất / việc ⇒ từng bước trợ lý soạn / làm ⇒ ai xác nhận, kết quả."""
    t = await ctx.val("SELECT trace FROM core.audit_log WHERE id = %s", (inp.audit_id,))
    if t is None:
        raise NotFound("Không thấy dòng nhật ký (hoặc ngoài phạm vi bạn xem)")
    rows = await ctx.all(
        """SELECT a.id, a.at, a.trace, a.via, a.command, a.status, a.error, a.input, coalesce(u.name, 'Hệ thống') AS who
           FROM core.audit_log a LEFT JOIN core.users u ON u.id = a.user_id
           WHERE a.trace = %s AND (%s <> '' OR a.id = %s) ORDER BY a.at, a.id LIMIT 200""", (t, t, inp.audit_id))
    items = []
    for r in rows:
        op = registry.OPS.get(r["command"])
        items.append({"title": f"{_step(r)}: {op.title if op else r['command']}",
                      "subtitle": " · ".join(x for x in (r["who"], AUDIT_STATUS.get(r["status"], "Đề xuất" if r["status"] == "proposed" else r["status"]),
                                                          r["error"] or "") if x),
                      "badge": r["at"].astimezone(zone()).strftime("%d/%m %H:%M"),
                      "tone": "bad" if r["status"] in ("error", "denied", "conflict") else ("accent" if r["via"] == "agent" else "ok")})
    return ui.card("Chuỗi hành động", [ui.b_list(items, f"{TRACE_SOURCE.get(t.split(':')[0], 'Thao tác') if t else 'Thao tác'} — {len(items)} bước")],
                   subtitle="Trợ lý soạn / làm bằng quyền người dùng; người xác nhận mới ghi", icon="point.3.connected.trianglepath.dotted")


@m.query("deliveries", resource="core.admin", title="Sự kiện lỗi")
async def deliveries(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    rows = await ctx.all(
        """SELECT d.id, e.type, d.subscriber, d.status, d.attempts, d.last_error, d.next_at, e.created_at
           FROM core.deliveries d JOIN core.events e ON e.id = d.event_id
           WHERE d.status = 'dead' OR (d.status = 'pending' AND d.attempts > 0) ORDER BY e.created_at DESC LIMIT 200""")
    return ui.table(rows, [
        ui.col("created_at", "Lúc", "datetime"), ui.col("type", "Sự kiện"), ui.col("subscriber", "Bên xử lý"),
        ui.col("status", "Trạng thái", "badge", labels={"dead": "Dừng thử", "pending": "Đang thử lại"},
               tones={"dead": "red", "pending": "orange"}),
        ui.col("attempts", "Số lần", "number"), ui.col("last_error", "Lỗi", width=320),
    ], title="Sự kiện lỗi", empty="Không có sự kiện nào lỗi")


class Retry(Input):
    delivery_id: int = field("Mã", hidden=True)


@m.command("retry_delivery",
           purpose="Một phản ứng tự động của hệ thống bị lỗi — chạy lại để nghiệp vụ đi tiếp.", irreversible=True, effect="Chạy lại phản ứng tự động ngay. Nếu phản ứng gửi tin hoặc ghi sổ thì kết quả đó không thu lại được.",
           resource="core.admin", action="manage", title="Chạy lại sự kiện")
async def retry_delivery(ctx: Ctx, inp: Retry) -> dict[str, Any]:
    n = await ctx.exec("UPDATE core.deliveries SET status = 'pending', next_at = now() WHERE id = %s AND status <> 'done'",
                       (inp.delivery_id,))
    if not n:
        raise NotFound("Không thấy sự kiện cần chạy lại")
    return {"delivery_id": inp.delivery_id}


class Dismiss(Input):
    delivery_id: int = field("Mã", hidden=True)
    reason: str = field("Lý do bỏ qua", kind="textarea", max_length=500, example="Đã lập hoá đơn tay ngày 02/11; phản ứng tự động không cần nữa")


@m.command("dismiss_delivery",
           purpose="Phản ứng lỗi mà nghiệp vụ đã xử lý cách khác — bỏ qua có lý do để không chặn việc tắt gói.", reversible="Bấm Chạy lại sự kiện (sự kiện bỏ qua vẫn chạy lại được)",
           resource="core.admin", action="manage", title="Bỏ qua sự kiện lỗi (có lý do)", agent="deny")
async def dismiss_delivery(ctx: Ctx, inp: Dismiss) -> dict[str, Any]:
    """Phản ứng hết lượt thử / đang lỗi mà nghiệp vụ đã xử lý cách khác ⇒ quản trị BỎ QUA có lý do (ghi ai, lúc nào). Không phải "đã xong": trạng
    thái riêng để truy lại; từ đây nó không còn chặn tắt gói."""
    if not inp.reason.strip():
        raise Invalid("Cần lý do bỏ qua")
    n = await ctx.exec("""UPDATE core.deliveries SET status = 'dismissed', dismissed_by = core.me(), dismiss_reason = %s, done_at = now()
                          WHERE id = %s AND status IN ('dead', 'pending')""", (inp.reason.strip(), inp.delivery_id))
    if not n:
        raise NotFound("Không thấy sự kiện lỗi cần bỏ qua")
    return {"delivery_id": inp.delivery_id, "summary": "Đã bỏ qua sự kiện lỗi (có lý do)"}


# ── Lỗi hệ thống của công ty (ROADMAP A4): lõi phát core.system_error, module quản trị báo người xem được Nhật ký cả công ty ──

@m.on("core.system_error")
async def tell_admins_about_errors(ctx: Ctx, event: Event) -> None:
    """Một thông báo / người / ngày (khoá theo ngày) cho người có quyền đọc Nhật ký thao tác phạm vi cả công ty — theo ma trận quyền, không
    viết cứng vai. Bấm ⇒ Nhật ký lọc sẵn "Lỗi hệ thống" (chi tiết kỹ thuật ở đó)."""
    people = await members_with_grant(ctx, GrantQuery(resource="core.audit", action="read", scope="all"))
    await ctx.notify([UUID(x) for x in people], kind="system", title="Có lỗi hệ thống hôm nay",
                     body=f"Thao tác “{_title(event.payload.get('command', ''))}” gặp lỗi. Xem Nhật ký thao tác, lọc “Lỗi hệ thống”.",
                     open={"query": "admin.audit", "input": {"status": "error"}}, key=f"system_error:{today().isoformat()}")


def _title(command: str) -> str:
    op = registry.OPS.get(command)
    return op.title if op else command


# ── Sức khoẻ dữ liệu (module health gom) ──

@m.query("delivery_health", resource="core.admin", title="Sự kiện lỗi (đếm)", internal=True, agent="deny", callers=("health",),
         why="health.overview (khai min_scope=\"all\") gom sức khoẻ dữ liệu: đếm core.deliveries của cả công ty, mọi module. Trả CHỈ "
             "{dead, retrying, oldest} + errors (số lỗi hệ thống 7 ngày trong nhật ký thao tác) — chỉ số đếm, không nội dung sự kiện, "
             "không nội dung lỗi.")
async def delivery_health(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Phản ứng tự động (lập khoản phải thu, việc theo dõi, thông báo…) đã dừng thử / đang thử lại — số trên màn khác có thể thiếu vì đây."""
    r = await ctx.one(
        """SELECT count(*) FILTER (WHERE d.status = 'dead') AS dead, count(*) FILTER (WHERE d.status = 'pending' AND d.attempts > 0) AS retrying,
                  min(e.created_at) FILTER (WHERE d.status = 'dead') AS oldest
           FROM core.deliveries d JOIN core.events e ON e.id = d.event_id""")
    assert r is not None
    errors = await ctx.val("SELECT count(*) FROM core.audit_log WHERE status = 'error' AND at > now() - interval '7 days'")
    return {**r, "errors": int(errors)}


@m.query("records_on_file", resource="core.audit", internal=True, agent="deny", callers=("onboard",), title="Công ty đã có hồ sơ gì",
         why="Màn đưa công ty vào dùng cảnh báo khi công ty đã có dữ liệu trước lúc bấm bắt đầu. Chỉ trả số hồ sơ theo loại, không trả nội dung.")
async def records_on_file(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Đếm hồ sơ của các gói nghiệp vụ từ nhật ký lệnh đã chạy. Phần nền và trao đổi không tính: công ty mới nào cũng có."""
    rows = await ctx.all("""SELECT subject_kind AS kind, count(DISTINCT subject_id) AS n FROM core.audit_log
                            WHERE status='ok' AND subject_kind IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1""")
    return {"rows": [{"kind": r["kind"], "label": registry.SUBJECTS[r["kind"]][0].lower(), "n": r["n"]} for r in rows
                     if r["kind"] in registry.SUBJECTS and registry.MODULE_PACK.get(r["kind"].split(".")[0], "base") not in ("base", "talk")]}
