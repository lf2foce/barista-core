"""DỰ ÁN & MỤC TIÊU (0073 / 0074 B) — lập dự án nhiều phòng, tiến độ / rủi ro, mục tiêu đo bằng chỉ số, nhắc, nghiệm thu, gợi ý buổi sáng. Module ``flow`` (0088: package — ``m`` khai ở ``__init__``)."""

from collections import Counter
from datetime import date, timedelta
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb

from barista.api import (
    Ctx,
    Day,
    Denied,
    Input,
    Invalid,
    Line,
    NoInput,
    NotFound,
    field,
    kpi,
    line,
    links,
    num,
    record_files,
    today,
    ui,
    zone,
)
from barista.kernel import packs, registry
from barista.kernel.teams import led as led_teams
from barista.modules.flow import (
    PLAN_SUBJECT,
    PROJECT,
    REQUESTS_OPEN,
    _plan_open,
    _task_item,
    _team_id,
    _team_leads,
    m,
    milestones,
    moves,
    project_on,
)
from barista.modules.flow.plan_health import RISK, RISK_TONE, TONE, standing
from barista.modules.flow.requests import _file_request
from barista.modules.flow.schedule_rules import check_schedule, find_cycle, fit_start
from barista.modules.flow.tasks import (
    _calendar_note,
    _candidates,
    _check_subject,
    _done_when,
    _due,
    _lock_plan,
    _ranked,
    _task_for_change,
)
from barista.modules.flow.timeline import plan_timeline, portfolio_timeline

m.record_files(PLAN_SUBJECT, labels=("Hợp đồng", "Biên bản nghiệm thu", "Tài liệu"))   # tệp của dự án (ADR 0249)

# ── Dự án & giao việc (0073) ──
# Trợ lý LẬP dự án từ một câu (một thẻ đề xuất: dự án + nhiều việc), GIAO theo danh sách ứng viên CODE xếp hạng (không đoán ai rảnh), THEO
# DÕI bằng tín hiệu tiến độ CODE tính. Việc vẫn là flow.tasks (một bảng việc); dự án chỉ gom + đo. Mức tự chủ = core.agent_policies (mặc định
# đề xuất; công ty đặt "làm thẳng" cho flow.propose_plan ⇒ trợ lý tự giao).

PLAN_STATUS = {"open": "Đang chạy", "done": "Xong", "cancelled": "Đã huỷ"}
MAX_PLAN_TASKS = 40
MAX_LISTED = 15               # thẻ dự án: quá số này thì danh sách chỉ hiện việc còn mở tới hạn sớm nhất


class PlanTask(Input):
    title: str = field("Việc", max_length=300, example="Chốt key visual dự án")
    notes: str = field("Ghi chú", "", kind="textarea", max_length=2000)
    assignee_email: str = field("Giao cho", "", options_query="flow.assignee_options", help="Xếp theo khối lượng việc — người ít việc lên đầu")
    due_on: Day | None = field("Hạn", None)
    start_on: Day | None = field("Bắt đầu", None, placeholder="Ngày tạo", help="Dòng thời gian vẽ thanh từ ngày này tới hạn")
    phase: str = field("Giai đoạn", "", max_length=60, help="Nhãn nhóm trên dòng thời gian (vd “Chuẩn bị”, “Chạy”) — trống = nhóm theo người làm")
    milestone: bool = field("Là mốc nghiệm thu", False, help="Cần hạn; chỉ xong khi ghi người ký và ngày ký")
    side: str = field("Bên thực hiện", "", max_length=60, help="Dự án làm cùng đối tác: tên bên làm việc này. Trống = việc nội bộ")
    after: str = field("Chờ việc", "", max_length=600, help="Tên các việc KHÁC của dự án này phải xong trước, cách nhau bằng dấu chấm phẩy (;)")
    request_team: str = field("Nhờ phòng", "", options_query="admin.team_options",
                              help="Người ngoài phạm vi giao việc của bạn ⇒ nhờ PHÒNG đó (trưởng phòng nhận, tự chia người) — để trống “Giao cho”")
    subject_kind: str = field("Loại đối tượng", "", hidden=True, help="Việc VỀ một khách / hồ sơ / kỳ sổ… — loại (vd crm.lead)")
    subject_id: UUID | None = field("Đối tượng", None, hidden=True)
    done_check: str = field("Xong khi", "", hidden=True, help="Bộ kiểm (flow.checker_options) đọc đối tượng của việc — việc tự đóng khi đạt", agent=False)
    done_args: str = field("Tham số bộ kiểm", "", hidden=True, max_length=200, agent=False)


class ProposePlan(Input):
    title: str = field("Dự án", max_length=200, example="Chuẩn bị ra mắt [[offering|l]] mới")
    goal: str = field("Mục tiêu", "", kind="textarea", max_length=2000)
    due_on: Day | None = field("Hạn dự án", None, help="Vd ngày mở bán — việc không được hạn trễ hơn")
    team_code: str = field("Phòng chủ trì", "", options_query="admin.team_options", placeholder="Đội chung của những người nhận việc", group="Thêm chi tiết")
    owner_email: str = field("Phụ trách", "", options_query="flow.assignee_options", placeholder="Trưởng đội của dự án (không có ⇒ người lập)", group="Thêm chi tiết")
    goal_metric: str = field("Chỉ số mục tiêu", "", options_query="flow.metric_options", placeholder="Dự án chỉ là danh sách việc", group="Mục tiêu đo được")
    goal_target: int | None = field("Đích", None, ge=1, help="Vd 50 (khách) — cần khi chọn chỉ số", group="Mục tiêu đo được")
    goal_context: str = field("Phạm vi", "", max_length=40, placeholder="Cả công ty",
                              help="Lọc chỉ số theo phạm vi (vd một dự án, một gian hàng)", group="Mục tiêu đo được")
    tasks: list[PlanTask] = field("Các việc")


# Form theo ý định (ADR 0250): người chỉ nêu việc gì · mốc nào · ai chịu trách nhiệm (+ một câu mô tả / file biên bản); "Soạn giúp" chia việc, gợi ý người làm, lùi
# hạn từ mốc, đặt việc chờ — người xem chip rồi gửi. Form đủ ô vẫn còn ("Điền tay toàn bộ").
@m.command("propose_plan", needs=PROJECT, resource="flow", title="Lập dự án & giao việc", shows=("flow.plan", "plan_id"), intent=("title", "due_on", "owner_email"))
async def propose_plan(ctx: Ctx, inp: ProposePlan) -> dict[str, Any]:
    """Tạo MỘT dự án + mọi việc của nó trong cùng một lần ghi (một thẻ đề xuất, bấm một lần). Người nhận phải thuộc danh sách giao được của người
    lập; hạn không trễ hơn mốc dự án; hạn rơi ngày nghỉ ⇒ lùi về ngày làm việc liền trước. Mỗi người nhận một thông báo gộp.
    Soạn dự án: chia thành các việc cụ thể (thường 3–12), mỗi việc một người nhận trong danh sách giao được — chọn theo phòng / vai hợp với việc, cùng
    điều kiện thì người ít việc mở hơn; hạn lùi từ mốc theo thứ tự làm (việc cuối sát mốc, việc đầu sớm hơn); "Chờ việc" ghi tên việc phải xong trước;
    "Giai đoạn" khi việc chia rõ thành các chặng. Không rõ người làm thì để trống ô đó."""
    if not 1 <= len(inp.tasks) <= MAX_PLAN_TASKS:
        raise Invalid(f"Dự án cần 1–{MAX_PLAN_TASKS} việc")
    titles = [t.title.strip() for t in inp.tasks]
    if any(not t for t in titles) or len(set(titles)) != len(titles):
        raise Invalid("Mỗi việc cần tên riêng, không trùng")
    if inp.team_code and await _team_id(ctx, inp.team_code) is None:
        raise NotFound(f"Không có đội {inp.team_code}")
    asks = [t for t in inp.tasks if t.request_team.strip()]      # nhờ phòng khác (0074 C)
    direct = [t for t in inp.tasks if not t.request_team.strip()]
    if any(not t.assignee_email.strip() for t in direct):
        raise Invalid("Mỗi việc cần người nhận — hoặc “Nhờ phòng” khi người làm ngoài phạm vi giao việc của bạn")
    # Phòng chủ trì chỉ quyết dự án THUỘC ai; ai nhận việc theo phạm vi giao việc của người lập (dự án nhiều phòng)
    allowed = {r["email"]: r for r in await _candidates(ctx, "")}
    by_id = {str(r["id"]): r["email"] for r in allowed.values()}   # bảng "Ai nên nhận việc" có cả mã người — trợ lý lấy mã cũng nhận

    def email(x: str) -> str:
        return by_id.get(x.strip(), x).strip().lower()
    emails = [email(t.assignee_email) for t in direct]
    owner_email = email(inp.owner_email)
    outside = sorted((set(emails) | ({owner_email} if owner_email else set())) - set(allowed))
    if outside:
        raise Invalid(f"Không giao được cho {', '.join(outside)} — ngoài phạm vi giao việc của bạn hoặc không còn hoạt động. "
                      f"Chọn trong “Ai nên nhận việc” (flow.assignees)")
    if inp.due_on and inp.due_on < today():
        raise Invalid(f"Hạn dự án {inp.due_on:%d/%m/%Y} đã qua")
    metric = inp.goal_metric.strip()
    if metric and metric not in registry.METRICS:
        raise Invalid(f"Không có chỉ số {metric} — chọn trong “Chỉ số mục tiêu” (flow.metrics)")
    if metric and not _metric_on(ctx, metric):
        raise Denied(f"“{registry.METRICS[metric].label}” là số toàn công ty — cần quyền xem cả công ty để gắn vào mục tiêu")
    if bool(metric) != (inp.goal_target is not None):
        raise Invalid("Mục tiêu cần cả chỉ số lẫn đích (vd chỉ số “Khách đặt lịch hẹn”, đích 50)")
    if metric and not inp.due_on:
        raise Invalid("Mục tiêu cần hạn dự án (đạt bao nhiêu trước ngày nào)")
    checks = []
    for t in direct:   # đối tượng nghiệp vụ + điều kiện xong của từng việc: người lập phải thấy đối tượng (0117)
        await _check_subject(ctx, t.subject_kind, t.subject_id)
        checks.append(await _done_when(ctx, t.done_check, t.done_args, t.subject_kind, t.subject_id))
    if any(t.subject_kind or t.done_check for t in asks):
        raise Invalid("Việc nhờ phòng khác chưa gắn được đối tượng — trưởng phòng được nhờ gắn khi nhận")
    if any(t.milestone and (not t.due_on or t.done_check) for t in inp.tasks) or any(t.milestone for t in asks):
        raise Invalid("Mốc nghiệm thu cần hạn và người theo dõi trong phạm vi giao việc của bạn; mốc xong khi có người ký")
    if any(t.start_on or t.phase.strip() or t.after.strip() for t in asks):
        raise Invalid("Việc nhờ phòng khác chưa đặt được ngày bắt đầu / giai đoạn / phụ thuộc — trưởng phòng được nhờ nhận rồi mới xếp lịch")
    # phụ thuộc theo TÊN việc (tên không trùng trong dự án): phải trỏ việc khác cùng dự án, không vòng
    after: dict[str, list[str]] = {}
    for t in direct:
        names = [x.strip() for x in t.after.split(";") if x.strip()]
        after[t.title.strip()] = list(dict.fromkeys(names))
    known = {t.title.strip() for t in direct}
    for name, deps in after.items():
        if missing := [d for d in deps if d not in known]:
            raise Invalid(f"“{name}” chờ việc không có trong dự án: {', '.join(missing)} — tên phải trùng một việc khác của dự án")
        if name in deps:
            raise Invalid(f"“{name}” không chờ chính nó")
    if find_cycle(after):
        raise Invalid("Các việc chờ nhau thành vòng (A chờ B, B lại chờ A) — bỏ bớt một phụ thuộc")
    people = [allowed[e]["id"] for e in emails]
    homes = {who: await ctx.home_team(who) for who in set(people)}
    shifted = 0
    warnings: list[str] = []
    dues: list[date | None] = []
    starts: list[date | None] = []
    for t, who in zip(direct, people, strict=True):
        d, moved, notices = await _due(ctx, t.due_on, homes[who], inp.due_on, f"“{t.title}”: ")
        warnings.extend(w for w in notices if w not in warnings)
        shifted += moved
        dues.append(d)
        starts.append(d if t.milestone else fit_start(t.start_on, t.due_on, d))
        check_schedule(starts[-1], d, f"“{t.title}”: ")
    # Dự án thuộc ĐỘI làm việc (không phải đội người lập): giám đốc giao cho phòng marketing ⇒ trưởng phòng thấy và chịu trách nhiệm theo dõi
    # Phòng chủ trì trống ⇒ phòng nhận NHIỀU việc nhất (hoà ⇒ đội người lập)
    counts = Counter(homes[w] for w in people if homes[w])
    top = counts.most_common(2)
    most = top[0][0] if top and (len(top) == 1 or top[0][1] > top[1][1]) else None
    team = await _team_id(ctx, inp.team_code) or most or await ctx.home_team(ctx.p.user_id)
    ids = {r["id"] for r in allowed.values()}
    lead = await ctx.val("""SELECT tm.user_id FROM core.team_members tm JOIN core.memberships mb ON mb.tenant_id = tm.tenant_id AND mb.user_id = tm.user_id
                            WHERE tm.team_id = %s AND tm.is_lead AND mb.active ORDER BY tm.user_id LIMIT 1""", (team,)) if team else None
    owner = allowed[owner_email]["id"] if owner_email else (lead if lead in ids else ctx.p.user_id)
    pid = await ctx.val("""INSERT INTO flow.plans (title, goal, owner_id, team_id, due_on, created_by, goal_metric, goal_target, goal_context)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                        (inp.title.strip(), inp.goal.strip(), owner, team, inp.due_on, ctx.p.user_id, metric or None, inp.goal_target,
                         inp.goal_context.strip().upper()))
    origin = "assistant" if ctx.p.via == "agent" else "manual"
    per_person: dict[UUID, int] = {}
    checked: list[UUID] = []
    made: dict[str, UUID] = {}
    for t, d, s, who, (check, args) in zip(direct, dues, starts, people, checks, strict=True):
        tid = await ctx.val("""INSERT INTO flow.tasks (title, notes, assignee_id, team_id, due_on, plan_id, origin, created_by, subject_kind, subject_id,
                                                       done_check, done_args, start_on, phase, milestone, side)
                               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                            (t.title.strip(), t.notes, who, homes[who], d, pid, origin, ctx.p.user_id, t.subject_kind or None, t.subject_id,
                             check, Jsonb(args), s, t.phase.strip(), t.milestone, t.side.strip()))
        made[t.title.strip()] = tid
        if check:
            checked.append(tid)
        per_person[who] = per_person.get(who, 0) + 1
    for name, deps in after.items():   # phụ thuộc: sau khi mọi việc đã có mã (cùng giao dịch; chu trình đã chặn ở trên)
        if deps:
            await ctx.exec("UPDATE flow.tasks SET depends_on = %s WHERE id = %s", ([made[d] for d in deps], made[name]))
    for tid in checked:   # dữ kiện đạt sẵn ⇒ đóng bằng bằng chứng ngay (cùng giao dịch)
        await ctx.call_system("flow.check_task", task_id=tid)
    for t in asks:
        await _file_request(ctx, title=t.title.strip(), notes=t.notes, team_code=t.request_team, due_on=t.due_on, plan_id=pid, milestone=inp.due_on)
    see = {"query": "flow.plan", "input": {"plan_id": str(pid)}}
    for who, n in per_person.items():
        await ctx.notify([who], kind="task", title=f"Dự án “{inp.title.strip()}”: {n} việc giao cho anh/chị"
                         + (" — anh/chị phụ trách dự án" if who == owner and owner != ctx.p.user_id else ""),
                         body=f"{ctx.p.name} giao", push=f"Anh/chị có {n} việc mới", open=see)
    if owner != ctx.p.user_id and owner not in per_person:
        await ctx.notify([owner], kind="task", title=f"Anh/chị phụ trách dự án “{inp.title.strip()}”", body=f"{ctx.p.name} giao · {len(inp.tasks)} việc",
                         push="Anh/chị phụ trách một dự án mới", open=see)
    ctx.emit("flow.plan_created", plan_id=pid, tasks=len(inp.tasks))
    return {"plan_id": pid, "tasks": len(inp.tasks), "people": len(per_person), "calendar_warnings": warnings,
            "summary": f"{inp.title.strip()}: {len(inp.tasks)} việc · {len(per_person)} người"
                       + (f" · {len(set(homes.values()))} phòng" if len(set(homes.values())) > 1 else "")
                       + (f" · nhờ phòng khác {len(asks)} việc" if asks else "")
                       + (f", hạn {inp.due_on:%d/%m/%Y}" if inp.due_on else "") + (f"; {shifted} hạn dời khỏi ngày nghỉ" if shifted else "")
                       + _calendar_note(warnings)}


class PlanRemind(Input):
    plan_id: UUID = field("Dự án", hidden=True)
    note: str = field("Lời nhắn", "", kind="textarea", max_length=500)


@m.command("remind_plan", needs=PROJECT, subject=("flow.plan", "plan_id"), resource="flow", title="Nhắc người đang chậm",
           description="Mỗi người nhận một thông báo về việc của chính họ đang quá hạn hoặc tới hạn trong 3 ngày.")
async def remind_plan(ctx: Ctx, inp: PlanRemind) -> dict[str, Any]:
    """Một thông báo / người cho các việc QUÁ HẠN hoặc tới hạn trong 3 ngày của dự án. Người phụ trách / quản lý dự án nhắc được MỌI việc
    của dự án (cả việc phòng khác họ không xem được — nhắc chỉ là thông báo cho chính người nhận); người khác chỉ nhắc việc mình thấy (RLS)."""
    plan = await ctx.one("SELECT title, core.can_see('flow', owner_id, team_id) AS runs FROM flow.plans WHERE id = %s", (inp.plan_id,))
    if plan is None:
        raise NotFound("Không thấy dự án")
    if plan["runs"]:   # cả việc phòng khác — tên việc / người nhận ở lại trong hợp đồng, bên gọi chỉ nhận số đếm
        n = await ctx.call_system("flow.remind_plan_tasks", plan_id=inp.plan_id, sender=ctx.p.name, note=inp.note)
    else:
        n = await _remind(ctx, inp.plan_id, plan["title"], ctx.p.name, inp.note,
                          await ctx.all("SELECT assignee_id, title, status, due_on FROM flow.tasks WHERE plan_id = %s", (inp.plan_id,)))
    # LỊCH SỬ NHẮC ở "Trao đổi" của dự án (cả nhóm thấy đã nhắc lúc nào, ai nhắc) — CHỈ con số: người xem dự án không thấy hết việc phòng khác
    # (thẻ dự án thay tên việc phòng khác bằng "việc của <phòng>") ⇒ không ghi tên việc / người bị nhắc. Gói Trao đổi tắt / không dùng được ⇒ bỏ qua.
    note = inp.note.strip()
    try:
        await ctx.call_optional("talk.post", subject_kind=PLAN_SUBJECT, subject_id=inp.plan_id,
                                body=f"Đã nhắc {n['people']} người đang chậm ({n['tasks']} việc)" + (f" — {note}" if note else ""))
    except (Denied, NotFound, Invalid):
        pass
    return {**n, "summary": f"Nhắc {n['people']} người đang chậm ({n['tasks']} việc) — dự án “{plan['title']}”"}


async def _remind(ctx: Ctx, plan_id: UUID, plan_title: str, sender: str, note: str, tasks: list[dict[str, Any]]) -> dict[str, int]:
    """Một thông báo / người cho việc quá hạn hoặc tới hạn trong 3 ngày — người nhận đọc tên việc CỦA CHÍNH MÌNH."""
    soon = today() + timedelta(days=3)
    rows = sorted((t for t in tasks if t["assignee_id"] and t["status"] in ("todo", "doing", "blocked") and t["due_on"] and t["due_on"] <= soon),
                  key=lambda t: t["due_on"])
    if not rows:
        raise Invalid("Không có việc nào quá hạn hay tới hạn trong 3 ngày để nhắc")
    by: dict[UUID, list[dict[str, Any]]] = {}
    for r in rows:
        by.setdefault(r["assignee_id"], []).append(r)
    t0 = today()
    for who, ts in by.items():
        lines = "; ".join(f"{t['title']} ({'quá hạn' if t['due_on'] < t0 else 'hạn'} {t['due_on']:%d/%m})" for t in ts)
        await ctx.notify([who], kind="task", title=f"Nhắc: {len(ts)} việc của dự án “{plan_title}” cần xong",
                         body=sender + (f": {note.strip()}" if note.strip() else "") + f" — {lines}",
                         push=f"Nhắc việc: {len(ts)} việc sắp / đã quá hạn", open=_plan_open(plan_id))
    return {"people": len(by), "tasks": len(rows)}


class PlanRemindAll(Input):
    plan_id: UUID = field("Dự án", hidden=True)
    sender: str = field("Người nhắc", "", max_length=200)
    note: str = field("Lời nhắn", "", max_length=500)


@m.command("remind_plan_tasks", resource=None, title="Nhắc mọi việc chậm của dự án", internal=True, agent="deny", callers=("flow",),
           why="remind_plan, sau khi kiểm người gọi phụ trách / quản lý dự án (core.can_see): nhắc TỪNG người làm việc chậm, kể cả phòng khác "
               "— mỗi người chỉ nhận tên việc của mình. Trả số người / số việc; tên việc và người nhận không về bên gọi.")
async def remind_plan_tasks(ctx: Ctx, inp: PlanRemindAll) -> dict[str, int]:
    title = await ctx.val("SELECT title FROM flow.plans WHERE id = %s", (inp.plan_id,))
    return await _remind(ctx, inp.plan_id, title or "", inp.sender, inp.note,
                         await ctx.all("SELECT assignee_id, title, status, due_on FROM flow.tasks WHERE plan_id = %s", (inp.plan_id,)))


class PlanNotifyIn(Input):
    plan_id: UUID = field("Dự án", hidden=True)
    title: str = field("Tiêu đề", max_length=300)
    body: str = field("Nội dung", "", max_length=1000)
    skip: UUID | None = field("Trừ người", None, hidden=True)


@m.command("notify_plan", resource=None, title="Báo người làm của dự án", internal=True, agent="deny", callers=("flow",),
           why="set_plan, sau khi kiểm người gọi có quyền GHI dự án (khoá dòng qua RLS): báo mọi người đang có việc trong dự án (cả phòng "
               "khác) rằng dự án đã đóng / mở lại. Trả số người được báo — danh sách người không về bên gọi.")
async def notify_plan(ctx: Ctx, inp: PlanNotifyIn) -> int:
    people = [r["assignee_id"] for r in await ctx.all(
        """SELECT DISTINCT assignee_id FROM flow.tasks WHERE plan_id = %s AND assignee_id IS NOT NULL AND assignee_id IS DISTINCT FROM %s
           ORDER BY assignee_id""", (inp.plan_id, inp.skip))]
    if people:
        await ctx.notify(people, kind="task", title=inp.title, body=inp.body, open=_plan_open(inp.plan_id))
    return len(people)


class SetPlan(Input):
    plan_id: UUID = field("Dự án", hidden=True)
    status: Literal["done", "cancelled", "open"] = field("Đổi thành", "done", options={"done": "Nghiệm thu — dự án xong", "cancelled": "Huỷ dự án",
                                                                                  "open": "Mở lại"})
    note: str = field("Ghi chú", "", kind="textarea", max_length=500)


@m.command("set_plan", needs=PROJECT, subject=("flow.plan", "plan_id"), resource="flow", title="Nghiệm thu / huỷ / mở lại dự án")
async def set_plan(ctx: Ctx, inp: SetPlan) -> dict[str, Any]:
    """Dự án CHỈ đóng khi người phụ trách (hoặc quản lý có quyền ghi) quyết — hết việc là "Chờ nghiệm thu", không tự đóng. Nghiệm thu khi
    mọi việc đã xong / huỷ (tính trên CẢ dự án); huỷ ⇒ huỷ luôn các việc chưa xong và báo người nhận; mở lại giữ nguyên trạng thái từng việc."""
    await _lock_plan(ctx, inp.plan_id)
    p = await ctx.one("SELECT * FROM flow.plans WHERE id = %s FOR UPDATE", (inp.plan_id,))
    if p is None:   # thấy dự án qua việc của mình (0073, mig 168) không đủ để đóng / mở — cần quyền ghi dự án (phụ trách / quản lý)
        raise Denied("Chỉ người phụ trách hoặc quản lý dự án mới nghiệm thu, huỷ hay mở lại")
    if p["status"] == inp.status:
        raise Invalid(f"Dự án đã ở trạng thái {PLAN_STATUS[inp.status]}")
    tasks = await ctx.call_system("flow.plan_tasks", plan_ids=[p["id"]])
    left = [t for t in tasks if t["status"] in ("todo", "doing", "blocked")]
    if inp.status == "done" and left:
        raise Invalid(f"Còn {len(left)} việc chưa xong — xong hoặc huỷ từng việc trước, hay huỷ cả dự án")
    asked = await ctx.call_system("flow.plan_requests", plan_ids=[p["id"]])
    if inp.status == "done" and asked:
        raise Invalid(f"Còn {len(asked)} việc đang nhờ phòng khác, chưa ai nhận — chờ nhận / bị từ chối, hay huỷ cả dự án")
    if inp.status == "done" and (goal := await _goal(ctx, p)) and goal["status"] != "met":
        raise Invalid(f"Chưa đạt mục tiêu: {goal['value']}/{goal['target']} {goal['unit']} — huỷ dự án nếu dừng, không nghiệm thu khi chưa đạt")
    if inp.status == "cancelled" and asked:   # việc nhờ còn treo theo dự án đã huỷ ⇒ đóng, báo phòng được nhờ
        await ctx.call_system("flow.close_plan_requests", plan_id=p["id"], note="Dự án đã huỷ")
    cancelled: list[UUID] = await ctx.call_system("flow.cancel_plan_tasks", plan_id=p["id"]) if inp.status == "cancelled" else []
    await ctx.exec("UPDATE flow.plans SET status = %s, closed_at = CASE WHEN %s = 'open' THEN NULL ELSE now() END, closed_note = %s WHERE id = %s",
                   (inp.status, inp.status, inp.note.strip(), p["id"]))
    if inp.status == "cancelled":
        await links.revoke(ctx, milestones.LINK, p["id"])
    word = {"done": "đã nghiệm thu", "cancelled": "đã huỷ", "open": "được mở lại"}[inp.status]
    await ctx.call_system("flow.notify_plan", plan_id=p["id"], skip=ctx.p.user_id, title=f"Dự án “{p['title']}” {word}",
                          body=ctx.p.name + (f": {inp.note.strip()}" if inp.note.strip() else "") + (f" — {len(cancelled)} việc chưa xong đã huỷ" if cancelled else ""))
    ctx.emit("flow.plan_closed" if inp.status != "open" else "flow.plan_reopened", plan_id=p["id"], status=inp.status)
    return {"plan_id": p["id"], "status": inp.status,
            "summary": f"Dự án “{p['title']}” → {PLAN_STATUS[inp.status]}" + (f" (huỷ {len(cancelled)} việc chưa xong)" if cancelled else "")}


class PlanCancelIn(Input):
    plan_id: UUID = field("Dự án", hidden=True)


@m.command("cancel_plan_tasks", resource=None, title="Huỷ việc chưa xong của dự án", internal=True, agent="deny", callers=("flow",),
           why="set_plan huỷ dự án, sau khi kiểm người gọi có quyền GHI dự án (khoá dòng qua RLS): huỷ việc chưa xong của đúng dự án đó, "
               "kể cả việc phòng khác. Trả id việc đã huỷ.")
async def cancel_plan_tasks(ctx: Ctx, inp: PlanCancelIn) -> list[UUID]:
    """Hợp đồng hẹp cho ``set_plan``: người huỷ dự án có thể không thấy việc của phòng khác (RLS) nhưng việc thuộc dự án phải huỷ theo."""
    rows = await ctx.all("""UPDATE flow.tasks SET status = 'cancelled', updated_at = now()
                            WHERE plan_id = %s AND status IN ('todo', 'doing', 'blocked') RETURNING id""", (inp.plan_id,))
    return [r["id"] for r in rows]


GOAL_BEHIND = 0.8   # đo được < 80% đường cần đạt tới hôm nay ⇒ "có nguy cơ"


async def _goal(ctx: Ctx, plan: dict[str, Any]) -> dict[str, Any] | None:
    """Đo mục tiêu (0074 B) bằng chỉ số module công bố — MỘT con số trong bộ lọc, đếm từ ngày lập dự án. So với đường thẳng từ 0 lúc lập tới
    đích lúc mốc: chậm hơn 80% ⇒ có nguy cơ; qua mốc chưa đạt ⇒ trễ; đạt ⇒ đạt. Code tính, trợ lý chỉ đọc."""
    if not plan.get("goal_metric"):
        return None
    m = registry.METRICS.get(plan["goal_metric"])
    if m is None:
        return None
    start = plan["created_at"].astimezone(zone()).date()
    out = await ctx.call_system(m.key, since=start.isoformat(), context_code=plan.get("goal_context") or "")
    value, target, due, t0 = int(out["value"]), int(plan["goal_target"]), plan["due_on"], today()
    span = max(1, (due - start).days) if due else 1
    expected = round(target * min(1.0, max(0, (t0 - start).days) / span))
    where = f" ({plan['goal_context']})" if plan.get("goal_context") else ""
    if value >= target:
        status, why = "met", f"Đã đạt {value}/{target} {m.unit}"
    elif due and t0 > due:
        status, why = "late", f"Qua hạn {due:%d/%m}: mới {value}/{target} {m.unit}"
    elif (t0 - start).days >= 2 and value < expected * GOAL_BEHIND:
        status, why = "risk", f"{m.label}{where}: {value}/{target} — tới hôm nay cần khoảng {expected}, thiếu {expected - value} {m.unit}"
    else:
        status, why = "ok", f"{m.label}{where}: {value}/{target} {m.unit}, đúng đường (cần khoảng {expected} tới hôm nay)"
    return {"value": value, "target": target, "expected": expected, "label": m.label, "unit": m.unit, "status": status, "why": why}


class PlanRef(Input):
    plan_id: UUID = field("Dự án", hidden=True)


@m.subject(PLAN_SUBJECT, "Dự án", view="flow.plan")   # lệnh có shows=("flow.plan", …) tự mang khoá hồ sơ (ADR 0270)
async def subject_plan(ctx: Ctx, inp: registry.SubjectRef) -> dict[str, Any]:
    """Dự án như một ĐỐI TƯỢNG (0117): trao đổi của dự án là luồng trên chính nó — thấy dự án (phạm vi, hoặc có một việc trong đó) mới
    đọc được, không phải "phòng dự án" có danh sách thành viên tự quản. Gọi bằng quyền người hỏi ⇒ không thấy thì NotFound."""
    p = await ctx.one("SELECT id, title, owner_id, team_id, status FROM flow.plans WHERE id = %s", (inp.subject_id,))
    if p is None:
        raise NotFound("Không thấy dự án")
    return {"title": p["title"], "owner_id": p["owner_id"], "team_id": p["team_id"],
            "state": {"done": "done", "cancelled": "cancelled"}.get(p["status"], "active"), "open": _plan_open(p["id"])}


class PlanCloseRequestsIn(Input):
    plan_id: UUID = field("Dự án", hidden=True)
    note: str = field("Ghi chú", "", max_length=500)


class PlanIds(Input):
    plan_ids: list[UUID] = field("Dự án", hidden=True)


@m.query("plan_requests", resource=None, title="Việc dự án đang nhờ phòng khác", internal=True, agent="deny", callers=("flow",),
         why="Người đã THẤY dự án (RLS) cần biết dự án còn chờ phòng nào — yêu cầu chỉ người gửi / phòng được nhờ thấy. Trả tên việc nhờ, "
             "hạn, tên phòng của yêu cầu ĐANG MỞ — không người gửi, không ghi chú.")
async def plan_requests(ctx: Ctx, inp: PlanIds) -> list[dict[str, Any]]:
    """Việc nhờ phòng khác CHƯA được nhận của các dự án — người xem dự án thấy dự án còn chờ ai, dù yêu cầu do người khác gửi."""
    return await ctx.all("""SELECT r.plan_id, r.title, r.due_on, t.name AS team FROM flow.requests r JOIN core.teams t ON t.id = r.to_team
                            WHERE r.plan_id = ANY(%s) AND r.kind = 'team' AND r.status = 'open' ORDER BY r.created_at""", (inp.plan_ids,))


@m.command("close_plan_requests", resource=None, title="Đóng việc nhờ của dự án đã huỷ", internal=True, agent="deny", callers=("flow",),
           why="set_plan huỷ dự án, sau khi kiểm quyền GHI dự án: đóng yêu cầu còn mở của đúng dự án đó và báo trưởng phòng được nhờ. "
               "Trả số yêu cầu đã đóng.")
async def close_plan_requests(ctx: Ctx, inp: PlanCloseRequestsIn) -> int:
    """Hợp đồng hẹp cho ``set_plan``: người huỷ dự án không thấy yêu cầu do người khác gửi (RLS) nhưng yêu cầu của dự án phải đóng theo."""
    rows = await ctx.all("""UPDATE flow.requests SET status = 'declined', decided_at = now(), decision_note = %s
                            WHERE plan_id = %s AND status = 'open' RETURNING to_team, title""", (inp.note, inp.plan_id))
    for r in rows:
        if r["to_team"]:
            await ctx.notify(await _team_leads(ctx, r["to_team"]), kind="task", title=f"Không cần làm nữa: {r['title']}", body=inp.note,
                             open=REQUESTS_OPEN)
    return len(rows)


@m.query("plan_state", resource=None, title="Trạng thái + mốc dự án", internal=True, agent="deny", callers=("flow",),
         why="accept_request, sau khi kiểm người gọi được nhận yêu cầu (trưởng phòng được nhờ): dự án còn mở không, mốc ngày nào — người "
             "nhận chưa thấy dự án. Trả status + due_on.")
async def plan_state(ctx: Ctx, inp: PlanRef) -> dict[str, Any] | None:
    """Cho đường nhận việc phòng khác nhờ: trưởng phòng được nhờ CHƯA thấy dự án (chưa có việc nào của mình) mà phải kiểm dự án còn mở
    và mốc của nó."""
    return await ctx.one("SELECT status, due_on FROM flow.plans WHERE id = %s", (inp.plan_id,))


@m.query("plan_tasks", resource=None, title="Trạng thái việc của dự án (để tính tiến độ)", internal=True, agent="deny", callers=("flow",),
         why="Người đã THẤY dự án (RLS) có thể chỉ thấy một phần việc; tiến độ / rủi ro / nghiệm thu phải tính trên CẢ dự án, nếu không "
             "phòng chủ trì thấy \"đúng tiến độ\" khi phòng khác đã trễ. Trả trạng thái, hạn, ngày xong, cách đóng (bằng chứng / tự báo / ngoại lệ, "
             "mất căn cứ), ngày bắt đầu / ngày tạo (dựng dòng thời gian), việc trước, giai đoạn, bên thực hiện, tên phòng, tên MỐC nghiệm thu (mốc là chuyện chung "
             "của dự án) — KHÔNG tên việc, KHÔNG người làm.")
async def plan_tasks(ctx: Ctx, inp: PlanIds) -> list[dict[str, Any]]:
    return await ctx.all("""SELECT t.id, t.plan_id, t.status, t.due_on, t.start_on, t.created_at, t.done_at, t.done_by, t.done_check IS NOT NULL AS checked, tm.name AS team,
                                   t.milestone, CASE WHEN t.milestone THEN t.title END AS mark, t.depends_on, t.phase, t.side, t.signed_by, t.signed_on
                            FROM flow.tasks t
                            LEFT JOIN core.teams tm ON tm.id = t.team_id WHERE t.plan_id = ANY(%s)""", (inp.plan_ids,))


async def _plan_view(ctx: Ctx, plan_ids: list[UUID]) -> list[dict[str, Any]]:
    """Mọi việc của các dự án cho người đang xem: việc người đó thấy (RLS) giữ tên + người làm; việc phòng khác chỉ còn trạng thái / hạn,
    tên thay bằng "việc của <phòng>"."""
    if not plan_ids:
        return []
    seen = {r["id"]: r for r in await ctx.all("""SELECT t.id, t.title, t.assignee_id, t.plan_ref, u.name AS who FROM flow.tasks t
                                                 LEFT JOIN core.users u ON u.id = t.assignee_id WHERE t.plan_id = ANY(%s)""", (plan_ids,))}
    return [{**t, **seen[t["id"]], "seen": True} if t["id"] in seen
            else {**t, "title": t["mark"] or f"việc của {t['team'] or 'phòng khác'}", "assignee_id": None, "who": None, "plan_ref": None, "seen": False}
            for t in await ctx.call_system("flow.plan_tasks", plan_ids=plan_ids)]


def _lagging(tasks: list[dict[str, Any]], soon: date) -> list[dict[str, Any]]:
    """Việc nhắc được: còn mở, có người làm (hoặc của phòng khác — không biết tên), quá hạn hay tới hạn trước ``soon``. Cùng luật với ``_remind``."""
    return [t for t in tasks if t["status"] in moves.OPEN and t["due_on"] and t["due_on"] <= soon and (t["assignee_id"] or not t["seen"])]


REMIND_NOTE = "Việc này còn vướng gì không? Nhờ bạn cập nhật tiến độ, hoặc hẹn lại ngày xong giúp mình."


def _remind_whom(names: list[str], hidden: int) -> str:
    """Chữ trên nút nhắc: nêu TÊN người sẽ nhận, để người bấm biết đang nhắn cho ai. Việc phòng khác không nêu tên."""
    shown = names if len(names) <= 2 else [*names[:2], f"{len(names) - 2} người khác"]
    if hidden:
        shown = [*shown, "người của phòng khác"]
    return "Nhắc " + (shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " và " + shown[-1])


@m.query("plan", needs=PROJECT, resource="flow", title="Dự án")
async def plan(ctx: Ctx, inp: PlanRef) -> dict[str, Any]:
    """Một dự án: đang vướng việc nào và ai giữ, các mốc, việc sắp tới hạn (code tính) + từng việc theo người. Trợ lý đề xuất nhắc / dời hạn / giao lại dựa trên
    thẻ này, không tự suy số."""
    p = await ctx.one("""SELECT pl.*, u.name AS owner, core.can_see('flow', pl.owner_id, pl.team_id) AS runs FROM flow.plans pl
                         LEFT JOIN core.users u ON u.id = pl.owner_id WHERE pl.id = %s""", (inp.plan_id,))
    if p is None:
        raise NotFound("Không thấy dự án (hoặc bạn không có quyền xem)")
    rows = await ctx.all("""SELECT t.*, u.name AS who, tm.name AS team FROM flow.tasks t LEFT JOIN core.users u ON u.id = t.assignee_id
                            LEFT JOIN core.teams tm ON tm.id = t.team_id WHERE t.plan_id = %s ORDER BY t.due_on NULLS LAST, t.created_at""",
                         (inp.plan_id,))
    full = await _plan_view(ctx, [p["id"]])
    goal = await _goal(ctx, p)
    pending = await ctx.call_system("flow.plan_requests", plan_ids=[p["id"]])
    data = await ctx.call_system("flow.plan_status_rows", plan_id=p["id"])
    first = moves.first_dues(data["moves"])
    g = standing(p, full, today(), goal, pending, first)
    # Dự án nhiều phòng: tiến độ TỪNG PHÒNG — phòng nào kéo chậm thấy ngay (trưởng phòng đó cũng thấy dự án qua việc của phòng mình)
    teams: dict[str, list[dict[str, Any]]] = {}
    for r in full:
        teams.setdefault(r["team"] or "Chưa thuộc đội", []).append(r)
    by_team = []
    for name, ts in teams.items():
        live = [t for t in ts if t["status"] != "cancelled"]
        n_done = sum(t["status"] == "done" for t in live)
        late = sum(t["status"] != "done" and t["due_on"] is not None and t["due_on"] < today() for t in live)
        by_team.append({"title": name, "subtitle": f"{n_done}/{len(live)} xong" + (f" · {late} quá hạn" if late else ""),
                        "badge": "Xong" if live and n_done == len(live) else ("Trễ" if late else "Đang làm"),
                        "tone": "ok" if live and n_done == len(live) else ("bad" if late else "accent")})
    listed = [r for r in rows if not r["milestone"]]   # mốc đã có khối riêng
    title = "Các việc" if len(rows) == len(full) else f"Các việc bạn được xem ({len(rows)}/{len(full)} — còn lại của phòng khác)"
    if len(listed) > MAX_LISTED:   # dự án dài: danh sách chỉ giữ việc còn mở tới hạn sớm nhất, đủ mọi việc ở dòng thời gian ngay trên
        going = [r for r in listed if r["status"] in ("todo", "doing", "blocked")]
        listed = going[:MAX_LISTED]
        title = f"Việc tới hạn sớm nhất ({len(listed)}/{len(going)} việc còn mở)"
    items = [_task_item(r) for r in listed]
    if len(by_team) > 1:
        for it, r in zip(items, listed, strict=True):
            it["subtitle"] = " · ".join(x for x in (it["subtitle"], r["team"]) if x)
    # Nút xử lý do CODE chọn từ tín hiệu: có việc chậm ⇒ MỘT nút nhắc cả loạt. Giao lại / dời hạn TỪNG việc nằm ở thẻ của việc đó (bấm việc trong danh sách) —
    # không rải một nút / việc trễ lên đầu thẻ (27/11: càng trễ thẻ càng dài, ba giây đầu không thấy câu cần biết). Trợ lý vẫn đề xuất adjust_task như cũ.
    fixes: list[dict[str, Any]] = []
    remind_note = ""   # nút nhắc phải nói rõ: nhắc AI, tin đi ĐÂU
    if g["risk"] in ("risk", "late") and ctx.p.can("flow", "write"):
        # người phụ trách / quản lý dự án nhắc được cả việc phòng khác (remind_plan); người khác chỉ việc mình thấy
        slow = _lagging(full if p["runs"] else [t for t in full if t["seen"]], today() + timedelta(days=3))
        names = Counter(r["who"] for r in slow if r["who"])
        hidden = sum(1 for r in slow if not r["seen"])   # việc phòng khác: không nêu tên người
        if names or hidden:
            fixes.append(ui.act("flow.remind_plan", _remind_whom(list(names), hidden), {"plan_id": str(p["id"])}, "primary", values={"note": REMIND_NOTE}))
            who = ", ".join(f"{n} ({c} việc)" for n, c in names.items())
            if hidden:
                who += (" và " if who else "") + f"người làm {hidden} việc của phòng khác"
            remind_note = f"Bấm nhắc sẽ gửi thông báo cho {who}; họ thấy ở Tin nhắn › Thông báo, lần nhắc được ghi ở Trao đổi của dự án."
    if g["risk"] == "review" and ctx.p.can("flow", "write"):
        fixes.append(ui.act("flow.set_plan", "Nghiệm thu dự án", {"plan_id": str(p["id"]), "status": "done"}, "primary"))
    # trao đổi của dự án = luồng trên chính dự án (0117) — gói Trao đổi tắt / không có quyền ⇒ thẻ vẫn mở, không có khối
    talk = await ctx.call_as_optional("talk.block", ctx.p, subject_kind=PLAN_SUBJECT, subject_id=p["id"])
    tl = await plan_timeline(ctx, p, full, first)
    kept = await record_files.block(ctx, PLAN_SUBJECT, p["id"])   # tệp của dự án (ADR 0249): hợp đồng, biên bản ký
    marks = [{"title": x["title"], "badge": x["label"], "tone": x["tone"], **({"open": x["open"]} if x.get("open") else {}), "subtitle": " · ".join(y for y in (
        f"{x['due_on']:%d/%m/%Y}" if x["due_on"] else "", f"hạn gốc {x['first_on']:%d/%m}" if x["first_on"] else "", x["why"]) if y)} for x in g["milestones"]]
    partner = any(t["side"] for t in full)   # dự án làm cùng đối tác: việc có ghi bên thực hiện
    ref = {"plan_id": str(p["id"])}
    write = ctx.p.can("flow", "write")
    if write and p["runs"] and p["status"] == "open" and (marks or partner) and not p["baseline_at"]:
        fixes.append(ui.act("flow.baseline_plan", "Chốt hạn gốc", ref))
    # Khối ``project`` = trang dự án (web tự bố cục: tổng quan · việc · dòng thời gian · trao đổi & tệp). App chưa biết khối này và trợ lý đọc các khối thường ngay sau:
    # câu cần biết + nút → số → mốc → dòng thời gian → việc → phòng → trao đổi → tệp.
    metric = {k: goal[k] for k in ("label", "unit", "value", "target", "expected", "status")} if goal else None
    return ui.card(p["title"], [
        {"type": "project", "plan_id": str(p["id"]), "status": p["status"], "tone": TONE[g["risk"]], "title": g["headline"], "text": g["text"], "goal": p["goal"], "metric": metric,
         "note": remind_note, "actions": fixes, **{k: g[k] for k in ("milestones", "stuck", "next_title", "next", "next_more", "done", "total")},
         # nút thêm + chạm vòng tròn là xong: chỉ việc đóng được bằng một chạm (việc có bộ kiểm và mốc phải mở thẻ để làm đúng cách)
         **({"add": ui.act("flow.create_task", "Thêm việc", ref),
             "tick": {"command": "flow.set_task", "id_key": "task_id", "column_key": "status", "value": "done",
                      "ids": [str(r["id"]) for r in rows if r["status"] in moves.OPEN and not r["milestone"] and not r["done_check"]]}}
            if write and p["status"] == "open" else {})},
        ui.b_callout(TONE[g["risk"]], g["headline"], " ".join(x for x in (g["text"], remind_note) if x), actions=fixes),
        ui.b_kpis([*([ui.kpi("Mục tiêu", f"{goal['value']}/{goal['target']} {goal['unit']}", "text",
                             tone="green" if goal["status"] == "met" else ("red" if goal["status"] in ("risk", "late") else None),
                             hint=f"{goal['label']} · cần khoảng {goal['expected']} tới hôm nay")] if goal else []),
                   ui.kpi("Tiến độ", f"{g['done']}/{g['total']} việc", "text", hint=g["proof"]),
                   ui.kpi("Quá hạn", g["overdue"], tone="red" if g["overdue"] else None),
                   ui.kpi("Hạn dự án", f"{p['due_on']:%d/%m/%Y}" if p["due_on"] else "—", "text")]),
        *([ui.b_list(marks, "Các mốc")] if marks else []),
        *([tl] if tl else []),
        *([ui.b_text(p["goal"], "Mục tiêu")] if p["goal"] else []),
        *([ui.b_list([{"title": r["title"], "subtitle": f"Nhờ {r['team']}" + (f" · hạn {r['due_on']:%d/%m}" if r["due_on"] else ""),
                       "badge": "Chờ nhận", "tone": "warn"} for r in pending], "Đang nhờ phòng khác")] if pending else []),
        ui.b_list(items or [{"title": "Chưa có việc", "subtitle": ""}], title),
        *([ui.b_tiles(by_team, "Theo phòng", style="rows")] if len(by_team) > 1 else []),   # hàng gọn, sau danh sách việc
        *([talk] if talk else []),
        *([kept] if kept else []),
    ], subtitle=f"{PLAN_STATUS[p['status']]} · phụ trách {p['owner'] or '—'}" + (f" · hạn gốc chốt {p['baseline_at'].astimezone(zone()):%d/%m/%Y}" if p["baseline_at"] else ""),
        icon="flag.fill",
        actions=([ui.act("flow.create_task", "Thêm việc", {"plan_id": str(p["id"])}),
                  *([ui.act("flow.edit_plan", "Sửa dự án", ref)] if p["runs"] else []),
                  ui.act("flow.import_plan", "Nhập / cập nhật từ Excel", {"plan_id": str(p["id"])}, import_only=True),
                  ui.act("flow.set_plan", "Huỷ dự án", {"plan_id": str(p["id"]), "status": "cancelled"}, "destructive")] if p["status"] == "open"
                 else [ui.act("flow.set_plan", "Mở lại dự án", {"plan_id": str(p["id"]), "status": "open"})]) if write else [],
        open=[{"title": "Gửi đối tác", "query": "flow.plan_report", "input": {"once_link": str(p["id"])}}] if p["runs"] and (marks or partner) else [],
        ask={"title": "Hỏi trợ lý về dự án này", "prompt": f"Dự án “{p['title']}”: "})


@m.query("plan_options", needs=PROJECT, resource="flow", title="Dự án đang chạy")
async def plan_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return [{"value": str(r["id"]), "label": r["title"] + (f" · hạn {r['due_on']:%d/%m}" if r["due_on"] else "")}
            for r in await ctx.all("SELECT id, title, due_on FROM flow.plans WHERE status = 'open' ORDER BY due_on NULLS LAST, created_at DESC LIMIT 200")]


class AddToPlan(Input):
    task_id: UUID = field("Việc", hidden=True)
    plan_id: UUID = field("Dự án", options_query="flow.plan_options")


@m.command("add_to_plan", needs=PROJECT, subject=("flow.task", "task_id"), resource="flow", title="Đưa vào dự án", risk="low")
async def add_to_plan(ctx: Ctx, inp: AddToPlan) -> dict[str, Any]:
    """Đưa một việc lẻ đang mở vào một dự án đang chạy: vẫn là việc đó, giữ người làm, hạn, trao đổi và tệp."""
    await _lock_plan(ctx, inp.plan_id)   # khoá dự án trước khoá dòng việc, như mọi đường ghi khác
    p = await ctx.one("SELECT title, due_on FROM flow.plans WHERE id = %s AND status = 'open'", (inp.plan_id,))
    if p is None:
        raise NotFound("Không thấy dự án đang chạy")
    t = await _task_for_change(ctx, inp.task_id)
    if t["plan_id"]:
        raise Invalid("Việc này đã nằm trong một dự án")
    if t["case_id"]:
        raise Invalid("Việc này thuộc một hồ sơ theo quy trình, đi theo hồ sơ đó")
    if t["status"] not in moves.OPEN:
        raise Invalid("Việc đã xong / đã huỷ")
    if t["due_on"] and p["due_on"] and t["due_on"] > p["due_on"]:
        raise Invalid(f"Việc hạn {t['due_on']:%d/%m/%Y}, trễ hơn hạn dự án {p['due_on']:%d/%m/%Y}: dời hạn việc trước")
    await ctx.exec("UPDATE flow.tasks SET plan_id = %s, updated_at = now() WHERE id = %s", (inp.plan_id, inp.task_id))
    return {"task_id": inp.task_id, "plan_id": inp.plan_id, "summary": f"“{t['title']}” đã vào dự án “{p['title']}”"}


@m.query("plans", needs=PROJECT, resource="flow", title="Dự án")
async def plans(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Các dự án đang chạy trong phạm vi xem: câu tình hình, việc đã xong, hạn — dự án đang vướng lên đầu."""
    ps = await ctx.all("""SELECT pl.*, u.name AS owner, core.can_see('flow', pl.owner_id, pl.team_id) AS runs FROM flow.plans pl
                          LEFT JOIN core.users u ON u.id = pl.owner_id
                          WHERE pl.status = 'open' ORDER BY pl.due_on NULLS LAST, pl.created_at DESC LIMIT 200""")
    tasks = await _plan_view(ctx, [p["id"] for p in ps])
    asked = await ctx.call_system("flow.plan_requests", plan_ids=[p["id"] for p in ps]) if ps else []
    rows = []
    for p in ps:
        ts = [t for t in tasks if t["plan_id"] == p["id"]]
        g = standing(p, ts, today(), await _goal(ctx, p), [r for r in asked if r["plan_id"] == p["id"]])
        rows.append({"id": p["id"], "title": p["title"], "owner": p["owner"], "due_on": p["due_on"], "progress": f"{g['done']}/{g['total']}", "risk": g["risk"],
                     "why": f"{g['headline']}. {g['text']}", "brief": g["brief"], "close": "yes" if p["runs"] else ""})
    rows.sort(key=lambda r: ({"late": 0, "risk": 1, "review": 2}.get(r["risk"], 3), r["due_on"] or today() + timedelta(days=3650)))
    bad = sum(1 for r in rows if r["risk"] in ("late", "risk"))
    review = sum(1 for r in rows if r["risk"] == "review")
    order = {r["id"]: i for i, r in enumerate(rows)}
    summary = {r["id"]: {"line": f"{r['owner'] or '—'} · {r['progress']} xong · {RISK[r['risk']]}"} for r in rows}
    timeline = await portfolio_timeline(ctx, sorted(ps, key=lambda p: order[p["id"]]), tasks, summary) if rows else None
    return ui.table(rows, [
        ui.col("risk", "", "badge", labels=RISK, tones=RISK_TONE), ui.col("title", "Dự án"), ui.col("owner", "Phụ trách"),
        ui.col("progress", "Xong"), ui.col("due_on", "Hạn", "date"), ui.col("why", "Tình hình", width=420),
    ], kpis=[ui.kpi("Đang chạy", len(rows) - review), ui.kpi("Đang vướng", bad, tone="red" if bad else None),   # câu nhắc ở Trợ lý / Việc đọc "Đang vướng"
             ui.kpi("Chờ nghiệm thu", review)],
        empty="Chưa có dự án nào. Bấm Lập dự án, nhập từ Excel, hoặc nói với trợ lý: “Lên kế hoạch … giao cho đội …”", limit=200,
        views=ui.views(rows=ui.rows_view("title", note="brief", group="risk", who="owner", progress="progress", when="due_on"), timeline=timeline))


@m.query("metrics", needs=PROJECT, resource="flow", title="Chỉ số đặt mục tiêu được")
async def metrics(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Các chỉ số module công bố để giao MỤC TIÊU (0074 B): khoá, ý nghĩa, đơn vị. Lập dự án có mục tiêu ⇒ chọn đúng khoá ở đây (goal_metric),
    không tự đặt công thức. Chỉ số của gói công ty chưa bật không có ở đây."""
    rows = [{"id": k, "key": k, "label": m.label, "unit": m.unit} for k, m in registry.METRICS.items() if _metric_on(ctx, k)]
    return ui.table(rows, [ui.col("key", "Khoá"), ui.col("label", "Chỉ số"), ui.col("unit", "Đơn vị")], empty="Chưa có chỉ số nào")


def _metric_on(ctx: Ctx, key: str) -> bool:
    """Chỉ số người này được gắn vào mục tiêu: gói đang bật VÀ có phạm vi cả công ty trên tài nguyên chỉ số đếm — số tổng là quyền được cấp rõ,
    không tự có vì lập được dự án. Người được giao dự án thấy con số vì người CÓ quyền đã gắn nó vào (chia sẻ có chủ đích)."""
    op, m = registry.get(key), registry.METRICS.get(key)
    return (op is not None and m is not None and ctx.p.has_scope(m.resource, "all")
            and (ctx.p.packs is None or packs.missing(ctx.p.packs, op) is None))


@m.query("metric_options", needs=PROJECT, resource=None, title="Chỉ số mục tiêu")
async def metric_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return [{"value": k, "label": f"{m.label} ({m.unit})"} for k, m in registry.METRICS.items() if _metric_on(ctx, k)]


# đo mục tiêu mỗi giờ cho dự án đang chạy; chậm ⇒ báo NGƯỜI GIAO mục tiêu (không phải người phụ trách — người đó thấy trên thẻ / buổi sáng),
# tối đa 3 ngày một lần
@m.command("check_goals", needs=PROJECT, resource="flow", title="Đo mục tiêu dự án", internal=True, agent="deny",
           background="flow.reminders", sweep="""SELECT DISTINCT tenant_id FROM flow.plans WHERE status = 'open' AND goal_metric IS NOT NULL
                    AND (goal_measured_at IS NULL OR goal_measured_at < now() - interval '1 hour')""")
async def check_goals(ctx: Ctx, inp: NoInput) -> dict[str, int]:
    ps = await ctx.all("""SELECT * FROM flow.plans WHERE status = 'open' AND goal_metric IS NOT NULL
                          AND (goal_measured_at IS NULL OR goal_measured_at < now() - interval '1 hour')""")
    alerted = 0
    for p in ps:
        goal = await _goal(ctx, p)
        if goal is None:
            continue
        late = goal["status"] in ("risk", "late")
        alert = late and p["created_by"] and p["created_by"] != p["owner_id"] and (p["goal_alerted_on"] is None
                                                                                    or p["goal_alerted_on"] <= today() - timedelta(days=3))
        await ctx.exec("UPDATE flow.plans SET goal_value = %s, goal_measured_at = now(), goal_alerted_on = CASE WHEN %s THEN core.today() "
                       "ELSE goal_alerted_on END WHERE id = %s", (goal["value"], bool(alert), p["id"]))
        if alert:
            await ctx.notify([p["created_by"]], kind="task", title=f"Mục tiêu “{p['title']}” đang chậm", body=goal["why"],
                             push="Một mục tiêu anh/chị giao đang chậm", open=_plan_open(p["id"]))
            alerted += 1
    return {"measured": len(ps), "alerted": alerted}


@m.query("suggestions", resource="flow", title="Gợi ý buổi sáng (việc & dự án)", agent="deny")
async def suggestions(ctx: Ctx, inp: NoInput) -> list[dict[str, Any]]:
    """Nguồn gợi ý buổi sáng (0074 A), code chọn: dự án MÌNH PHỤ TRÁCH có việc chậm ⇒ nhắc; đã xong mọi việc ⇒ nghiệm thu; việc chung của
    đội mình quản lý chưa ai nhận quá 1 ngày ⇒ giao cho người đang ít việc nhất."""
    out: list[dict[str, Any]] = []
    ps = await ctx.all("SELECT * FROM flow.plans WHERE status = 'open' AND owner_id = core.me() ORDER BY due_on NULLS LAST LIMIT 20") if project_on(ctx) else []
    tasks = await _plan_view(ctx, [p["id"] for p in ps])   # lý do trên thẻ không lộ tên việc phòng khác
    waiting = await ctx.call_system("flow.plan_requests", plan_ids=[p["id"] for p in ps]) if ps else []
    soon = today() + timedelta(days=3)
    for p in ps:
        ts = [t for t in tasks if t["plan_id"] == p["id"]]
        lag = _lagging(ts, soon)
        goal = await _goal(ctx, p)
        g = standing(p, ts, today(), goal, [r for r in waiting if r["plan_id"] == p["id"]])
        if goal and goal["status"] in ("risk", "late") and not lag and p["due_on"] and p["due_on"] >= today():
            # mục tiêu chậm mà việc vẫn đúng hạn ⇒ việc chưa đủ để đạt đích: thêm một việc bù cho người ít việc nhất của đội dự án
            team_code = await ctx.val("SELECT code FROM core.teams WHERE id = %s", (p["team_id"],)) or ""
            best = next((r for r in await _ranked(ctx, team_code)), None)
            gap = max(1, goal["expected"] - goal["value"])
            if best:
                out.append({"command": "flow.create_task", "key": f"goal:{p['id']}", "rank": 60,
                            "input": {"title": f"Bù mục tiêu “{p['title']}”: thêm {gap} {goal['unit']} trong 3 ngày", "assignee_email": best["email"],
                                      "plan_id": str(p["id"]), "due_on": min(p["due_on"], today() + timedelta(days=3)).isoformat(),
                                      "notes": goal["why"]},
                            "reason": f"{goal['why']} — việc hiện có vẫn đúng hạn nhưng chưa đủ; {best['name']} đang ít việc nhất"})
            continue
        if lag and g["risk"] in ("risk", "late"):
            out.append({"command": "flow.remind_plan", "input": {"plan_id": str(p["id"])}, "key": f"remind:{p['id']}", "rank": 50 if g["risk"] == "late" else 120,
                        "reason": f"Dự án “{p['title']}” {RISK[g['risk']].lower()}: {g['headline'].lower()}. {g['text']}"})
        elif g["risk"] == "review":
            out.append({"command": "flow.set_plan", "input": {"plan_id": str(p["id"]), "status": "done"}, "key": f"review:{p['id']}", "rank": 200,
                        "reason": f"Dự án “{p['title']}” đã xong mọi việc — nghiệm thu để đóng"})
    # việc chung chỉ gợi ý cho TRƯỞNG TRỰC TIẾP của đội (không phải mọi người có phạm vi rộng — giám đốc không nhận trùng thẻ của trưởng nhóm)
    led = list(await led_teams(ctx.conn, ctx.p.tenant_id, ctx.p.user_id))
    if led:
        free = await ctx.all("""SELECT t.id, t.title, t.created_at, tm.code, tm.name AS team FROM flow.tasks t JOIN core.teams tm ON tm.id = t.team_id
                                WHERE t.assignee_id IS NULL AND t.status = 'todo' AND t.team_id = ANY(%s) AND t.created_at < now() - interval '1 day'
                                ORDER BY t.due_on NULLS LAST, t.created_at LIMIT 2""", (led,))
        asked = await ctx.all("""SELECT r.id, r.title, r.created_at, t.code, t.name AS team, u.name AS who FROM flow.requests r
                                 JOIN core.teams t ON t.id = r.to_team JOIN core.users u ON u.id = r.requested_by
                                 WHERE r.kind = 'team' AND r.status = 'open' AND r.to_team = ANY(%s) ORDER BY r.created_at LIMIT 2""", (led,))
        for r in asked:
            best = next((x for x in await _ranked(ctx, r["code"]) if x["id"] != ctx.p.user_id), None)
            if best:
                out.append({"command": "flow.accept_request", "input": {"request_id": str(r["id"]), "assignee_email": best["email"]},
                            "key": f"accept:{r['id']}", "rank": 70,
                            "reason": f"{r['who']} nhờ {r['team']} từ {r['created_at'].astimezone(zone()):%d/%m} — {best['name']} đang ít việc nhất ({best['reason']})"})
        for t in free:
            best = next((r for r in await _ranked(ctx, t["code"]) if r["id"] != ctx.p.user_id), None)
            if best:
                out.append({"command": "flow.adjust_task", "input": {"task_id": str(t["id"]), "assignee_email": best["email"]},
                            "key": f"assign:{t['id']}", "rank": 150,
                            "reason": f"Việc chung của {t['team']} chưa ai nhận từ {t['created_at'].astimezone(zone()):%d/%m} — {best['name']} đang ít việc nhất ({best['reason']})"})
    return out


m.suggests("flow.suggestions", rank=10)


def _attn_plans(o: Any) -> Line | None:
    return (line("warn", f"{num(kpi(o, 'Đang vướng'))} dự án đang vướng", "Xem việc nào kéo chậm, đề xuất nhắc / dời / giao lại", "Dự án nào đang vướng, nên làm gì?") if kpi(o, "Đang vướng") else None)
