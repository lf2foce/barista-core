"""KẾ HOẠCH LÀM CÙNG ĐỐI TÁC (ADR 0296): mốc nghiệm thu, chốt hạn gốc, dời cả chuỗi, trang tình hình gửi bên kia.

* **Mốc nghiệm thu** là một việc có ``milestone`` (tệp biên bản, trao đổi, việc trước dùng lại của việc). Nó chỉ xong khi ghi người ký + ngày ký, và máy tự nói mốc
  đang đúng hẹn, có nguy cơ hay đủ điều kiện ký, từ các việc nó chờ.
* **Bên thực hiện** (``side``) là tên một bên, trống = việc nội bộ. Trang gửi đối tác CHỈ có mốc và việc có ghi bên: thẻ xem trước trong Barista và trang đối tác mở
  dựng từ một hàm (``plan_status``), nên thấy ở thẻ thế nào thì bên kia thấy đúng thế.
* **Dời cả chuỗi** đụng tới việc của phòng khác ⇒ chỉ người phụ trách / quản lý kế hoạch, ghi qua hợp đồng nội bộ ``push_dates``.
"""

from datetime import date, timedelta
from typing import Any, LiteralString
from uuid import UUID

from barista.api import Ctx, Day, Denied, Input, Invalid, NoInput, NotFound, business_calendar, field, links, today, ui, zone
from barista.config import settings
from barista.modules.flow import PLAN_SUBJECT, TASK_SUBJECT, _plan_open, _task_open, m, moves
from barista.modules.flow.moves import OPEN, Node, push
from barista.modules.flow.plan_logic import WorkDays
from barista.modules.flow.tasks import TaskRef, _calendar_of, _candidates, _lock_plan, _task_for_change

LINK = "flow.plan"
LINK_DAYS = 60   # bên kia còn mở thì link còn sống; bỏ quên 60 ngày thì tự chết
STATE = {"signed": "Đã nghiệm thu", "ready": "Chờ ký", "ok": "Đúng hẹn", "risk": "Có nguy cơ", "late": "Trễ"}
STATE_TONE = {"signed": "ok", "ready": "accent", "ok": "muted", "risk": "warn", "late": "bad"}


async def _work(ctx: Ctx, days: list[date]) -> WorkDays:
    """Lịch ngày làm việc của công ty, phủ rộng hơn khoảng ngày cần tính."""
    lo, hi = min([*days, today()]) - timedelta(days=30), max([*days, today()]) + timedelta(days=400)
    try:
        off = {d for d, _ in business_calendar.non_working(await _calendar_of(ctx, None), lo, hi)}
    except ValueError:
        off = set()
    return WorkDays(lambda d: d in off if lo <= d <= hi else d.weekday() >= 5)


async def _run_plan(ctx: Ctx, plan_id: UUID, *, still_open: bool = True) -> dict[str, Any]:
    """Khoá kế hoạch rồi kiểm người gọi có quyền GHI kế hoạch (phụ trách / quản lý). Thấy kế hoạch qua một việc của mình thì chưa đủ."""
    await _lock_plan(ctx, plan_id)
    p = await ctx.one("SELECT * FROM flow.plans WHERE id = %s FOR UPDATE", (plan_id,))
    if p is None:
        raise Denied("Chỉ người phụ trách hoặc quản lý kế hoạch làm được việc này")
    if still_open and p["status"] != "open":
        raise Invalid("Kế hoạch đã đóng / huỷ: mở lại trước")
    return p


# ── trạng thái của mốc: hàm thuần ──

def blockers(ms: dict[str, Any], by: dict[Any, dict[str, Any]], after: dict[Any, list[Any]]) -> list[dict[str, Any]]:
    """Việc CÒN MỞ mà mốc này chờ, lần ngược hết chuỗi. Mốc không khai việc trước ⇒ các việc cùng giai đoạn có hạn không muộn hơn mốc."""
    if not after.get(ms["id"]):
        return [t for t in by.values() if t["id"] != ms["id"] and not t["milestone"] and t["status"] in OPEN and t["phase"] and t["phase"] == ms["phase"]
                and t["due_on"] and ms["due_on"] and t["due_on"] <= ms["due_on"]]
    out: list[dict[str, Any]] = []
    seen: set[Any] = {ms["id"]}
    todo = list(after[ms["id"]])
    while todo:
        k = todo.pop()
        if k in seen or k not in by:
            continue
        seen.add(k)
        if by[k]["status"] in OPEN:
            out.append(by[k])
        todo += after.get(k, [])
    return sorted(out, key=lambda t: (t["due_on"] or date.max, t["title"]))


def state(ms: dict[str, Any], waits: list[dict[str, Any]], t0: date, claimed: frozenset[Any] = frozenset()) -> tuple[str, str, dict[str, Any] | None]:
    """(trạng thái, vì sao, việc làm mốc lung lay) của một mốc. ``claimed``: việc đã nằm sau lưng một mốc SỚM hơn còn mở — trễ thì mốc đó báo, mốc xa không báo lại
    (một việc trễ tuần này không làm mốc sáu tháng sau thành "có nguy cơ")."""
    if ms["status"] == "done":
        return "signed", " · ".join(x for x in (f"{ms['signed_on']:%d/%m/%Y}" if ms["signed_on"] else "", ms["signed_by"]) if x), None
    due = ms["due_on"]
    left = f"còn {len(waits)} việc" if waits else ""
    if due and due < t0:
        return "late", f"Quá hẹn {(t0 - due).days} ngày" + (f", {left}" if left else ", chờ ký"), None
    if not waits:
        return "ready", "Đủ điều kiện, chờ ký", None
    bad = [t for t in waits if t["due_on"] and ((t["due_on"] < t0 and t["id"] not in claimed) or (due and t["due_on"] > due))]
    if bad:
        t = bad[0]
        who = f" ({t['side']})" if t["side"] else ""
        what = "quá hạn" if t["due_on"] < t0 else "xếp hạn sau mốc,"
        return "risk", f"“{t['title']}”{who} {what} {t['due_on']:%d/%m}" + (f" và {len(bad) - 1} việc khác" if len(bad) > 1 else ""), t
    return "ok", left[:1].upper() + left[1:], None


def marks_of(tasks: list[dict[str, Any]], t0: date) -> list[tuple[dict[str, Any], str, str, dict[str, Any] | None]]:
    """Mọi mốc của kế hoạch theo ngày: (mốc, trạng thái, vì sao, việc làm mốc lung lay). ``tasks`` = cả kế hoạch."""
    by = {t["id"]: t for t in tasks}
    after = {t["id"]: list(t["depends_on"]) for t in tasks}
    claimed: set[Any] = set()
    out = []
    for ms in sorted((t for t in tasks if t["milestone"]), key=lambda t: (t["due_on"] or date.max, t["title"])):
        waits = blockers(ms, by, after)
        out.append((ms, *state(ms, waits, t0, frozenset(claimed))))
        claimed |= {w["id"] for w in waits}
    return out


def milestone_items(data: dict[str, Any], view: list[dict[str, Any]], first: dict[Any, date], t0: date) -> list[dict[str, Any]]:
    """Các mốc trên thẻ kế hoạch (hàm thuần). ``data`` = ``plan_status_rows`` (cả kế hoạch, để tính đúng); ``view`` = ``_plan_view`` (việc phòng khác đã che tên):
    câu "vì sao" chỉ dùng tên trong ``view``."""
    seen = {t["id"]: t for t in view}
    rows = [{**t, "title": seen[t["id"]]["title"], "seen": seen[t["id"]]["seen"]} for t in data["tasks"] if t["id"] in seen]
    items = []
    for ms, key, why, _ in marks_of(rows, t0):
        moved = first.get(ms["id"])
        sub = " · ".join(x for x in (f"{ms['due_on']:%d/%m/%Y}" if ms["due_on"] else "", f"hạn gốc {moved:%d/%m}" if moved and moved != ms["due_on"] else "", why) if x)
        items.append({"title": ms["title"], "subtitle": sub, "badge": STATE[key], "tone": STATE_TONE[key], **({"open": _task_open(ms["id"])} if ms["seen"] else {})})
    return items


# ── nghiệm thu mốc ──

class SignMilestone(Input):
    task_id: UUID = field("Mốc", hidden=True)
    signed_by: str = field("Người ký", max_length=200, example="Trần Văn A, Giám đốc, Bên A")
    signed_on: date | None = field("Ngày ký", None, placeholder="Hôm nay")
    note: str = field("Ghi chú", "", kind="textarea", max_length=1000, help="Việc còn tồn, số biên bản. Biên bản đã ký thì đính vào Tệp của mốc")


@m.command("sign_milestone", subject=("flow.task", "task_id"), resource="flow", title="Nghiệm thu mốc", agent="deny",
           purpose="Ghi ai ký, ký ngày nào. Mốc xong và kế hoạch tính tiếp từ đó.", reversible="Mở lại mốc ở thẻ của mốc")
async def sign_milestone(ctx: Ctx, inp: SignMilestone) -> dict[str, Any]:
    """Chỉ người phụ trách / quản lý kế hoạch. Còn việc chưa xong thì phải ghi việc tồn: nghiệm thu có điều kiện vẫn là chuyện thật, nhưng không được im lặng."""
    t = await _task_for_change(ctx, inp.task_id)
    if not t["milestone"]:
        raise Invalid("Đây là việc thường, không phải mốc nghiệm thu")
    if t["status"] in ("done", "cancelled"):
        raise Invalid("Mốc đã nghiệm thu hoặc đã huỷ")
    await _run_plan(ctx, t["plan_id"])
    who, on = inp.signed_by.strip(), inp.signed_on or today()
    if not who:
        raise Invalid("Ghi tên người ký")
    if on > today():
        raise Invalid("Ngày ký chưa tới")
    data = await ctx.call_system("flow.plan_status_rows", plan_id=t["plan_id"])
    by = {x["id"]: x for x in data["tasks"]}
    waits = blockers(by[t["id"]], by, {x["id"]: x["depends_on"] for x in data["tasks"]})
    note = inp.note.strip()
    if waits and not note:
        raise Invalid(f"Còn {len(waits)} việc trước mốc này chưa xong. Vẫn nghiệm thu thì ghi việc còn tồn vào Ghi chú")
    await ctx.exec("""UPDATE flow.tasks SET status = 'done', done_at = now(), blocked_reason = '', signed_by = %s, signed_on = %s, updated_at = now(),
                             notes = notes || CASE WHEN %s = '' THEN '' WHEN notes = '' THEN %s ELSE E'\\n\\n' || %s END WHERE id = %s""",
                   (who, on, note, note, note, t["id"]))
    ctx.emit("flow.task_done", task_id=t["id"], plan_id=t["plan_id"], done_by="self")
    return {"task_id": t["id"], "summary": f"“{t['title']}” đã nghiệm thu {on:%d/%m/%Y}, người ký {who}"}


# ── chốt hạn gốc · sửa kế hoạch ──

class BaselineIn(Input):
    plan_id: UUID = field("Kế hoạch", hidden=True)


@m.command("baseline_plan", subject=(PLAN_SUBJECT, "plan_id"), resource="flow", title="Chốt hạn gốc",
           effect="Hạn đang có của mọi việc thành hạn gốc. Từ giờ dời hạn phải ghi lý do.",
           purpose="Làm khi hai bên vừa ký kế hoạch, hoặc vừa ký lại ngày mốc.")
async def baseline_plan(ctx: Ctx, inp: BaselineIn) -> dict[str, Any]:
    """Chốt lần nữa được (ký phụ lục mới): hạn gốc tính lại từ lúc đó, các lần dời cũ vẫn còn trong lịch sử."""
    p = await _run_plan(ctx, inp.plan_id)
    await ctx.exec("UPDATE flow.plans SET baseline_at = clock_timestamp() WHERE id = %s", (p["id"],))
    return {"plan_id": p["id"], "summary": f"Đã chốt hạn gốc của kế hoạch “{p['title']}”" + (" (chốt lại)" if p["baseline_at"] else "")}


class EditPlan(Input):
    plan_id: UUID = field("Kế hoạch", hidden=True)
    title: str = field("Tên kế hoạch", "", max_length=200, placeholder="Giữ tên cũ")
    goal: str | None = field("Mục tiêu", None, kind="textarea", max_length=2000, placeholder="Giữ như cũ")
    due_on: Day | None = field("Ngày xong cả kế hoạch", None, placeholder="Giữ ngày cũ", help="Không sớm hơn việc còn mở có hạn muộn nhất")
    owner_email: str = field("Phụ trách", "", options_query="flow.assignee_options", placeholder="Giữ người đang phụ trách")


@m.command("edit_plan", subject=(PLAN_SUBJECT, "plan_id"), resource="flow", title="Sửa kế hoạch")
async def edit_plan(ctx: Ctx, inp: EditPlan) -> dict[str, Any]:
    """Đổi tên, mục tiêu, ngày xong, người phụ trách. Ô trống thì giữ nguyên."""
    p = await _run_plan(ctx, inp.plan_id)
    title, owner, due = inp.title.strip() or p["title"], p["owner_id"], inp.due_on or p["due_on"]
    if inp.owner_email.strip():
        allowed = {r["email"].lower(): r["id"] for r in await _candidates(ctx, "")}
        owner = allowed.get(inp.owner_email.strip().lower())
        if owner is None:
            raise Invalid("Người này ngoài phạm vi giao việc của bạn")
    if inp.due_on:
        late = [t["due_on"] for t in (await ctx.call_system("flow.plan_status_rows", plan_id=p["id"]))["tasks"] if t["status"] in OPEN and t["due_on"]]
        if late and max(late) > inp.due_on:
            raise Invalid(f"Còn việc hạn {max(late):%d/%m/%Y}: dời việc đó trước, hoặc chọn ngày muộn hơn")
    goal = p["goal"] if inp.goal is None else inp.goal.strip()
    await ctx.exec("UPDATE flow.plans SET title = %s, goal = %s, due_on = %s, owner_id = %s WHERE id = %s", (title, goal, due, owner, p["id"]))
    if owner != p["owner_id"] and owner != ctx.p.user_id:
        await ctx.notify([owner], kind="task", title=f"Anh/chị phụ trách kế hoạch “{title}”", body=f"{ctx.p.name} giao", open=_plan_open(p["id"]))
    return {"plan_id": p["id"], "summary": f"Đã sửa kế hoạch “{title}”"}


# ── dời cả chuỗi ──

class MoveTask(Input):
    task_id: UUID = field("Việc", hidden=True)
    due_on: Day = field("Hạn mới")
    reason: str = field("Lý do", kind="textarea", max_length=500)
    side: str = field("Bên làm phát sinh", "", options_query="flow.side_options", options_with=("task_id",), placeholder="Không ghi")


@m.command("move_task", subject=("flow.task", "task_id"), resource="flow", title="Dời cả các việc phía sau",
           effect="Các việc và mốc đang chờ việc này lùi theo số ngày làm việc bị đụng. Mỗi người nhận một thông báo.",
           purpose="Một việc chậm kéo theo việc khác: dời một lần, ghi một lý do.")
async def move_task(ctx: Ctx, inp: MoveTask) -> dict[str, Any]:
    """Dời hạn một việc và đẩy mọi việc phía sau bị đụng. Việc còn khoảng trống thì không đẩy; việc đã xong thì giữ nguyên. Chỉ người phụ trách / quản lý kế hoạch,
    vì chuỗi có thể đi qua việc của phòng khác. Trả số việc đã lùi và ngày mới của từng mốc."""
    t = await _task_for_change(ctx, inp.task_id)
    if not t["plan_id"] or t["due_on"] is None:
        raise Invalid("Chỉ dời được cả chuỗi với việc có hạn trong một kế hoạch")
    if t["status"] not in OPEN:
        raise Invalid("Việc đã xong / đã huỷ")
    if not inp.reason.strip():
        raise Invalid("Ghi lý do dời hạn")
    if inp.due_on < today():
        raise Invalid(f"Hạn {inp.due_on:%d/%m/%Y} đã qua")
    plan = await _run_plan(ctx, t["plan_id"])
    got = await ctx.call_system("flow.push_dates", task_id=t["id"], due_on=inp.due_on, reason=inp.reason.strip(), side=inp.side.strip(), sender=ctx.p.name, by=ctx.p.user_id)
    bits = [f"“{t['title']}” sang {got['due']:%d/%m/%Y}"]
    if got["pushed"]:
        bits.append(f"{got['pushed']} việc phía sau lùi theo")
    bits += [f"{x['title']}: {x['old']:%d/%m} → {x['new']:%d/%m}" for x in got["milestones"]]
    if got["plan_due"] and got["plan_due"] != plan["due_on"]:
        bits.append(f"cả kế hoạch xong {got['plan_due']:%d/%m/%Y}")
    return {"task_id": t["id"], "pushed": got["pushed"], "summary": " · ".join(bits)}


class PushDates(Input):
    task_id: UUID
    due_on: date
    reason: str = field("Lý do", "", max_length=500)
    side: str = field("Bên", "", max_length=60)
    sender: str = field("Người dời", "", max_length=200)
    by: UUID | None = None


@m.command("push_dates", resource=None, title="Lùi hạn các việc phía sau", internal=True, agent="deny", callers=("flow",),
           why="move_task, sau khi kiểm người gọi có quyền GHI kế hoạch (khoá dòng qua RLS): lùi hạn việc nêu tên và mọi việc phía sau bị đụng, kể cả việc phòng "
               "khác. Trả số việc, tên + ngày của MỐC (ai thấy kế hoạch cũng thấy mốc); không trả tên việc hay người làm của phòng khác.")
async def push_dates(ctx: Ctx, inp: PushDates) -> dict[str, Any]:
    root = await ctx.one("SELECT plan_id FROM flow.tasks WHERE id = %s", (inp.task_id,))
    if root is None:
        raise NotFound("Không thấy việc")
    rows = {r["id"]: r for r in await ctx.all("""SELECT id, plan_id, title, status, start_on, due_on, depends_on, milestone, assignee_id FROM flow.tasks
                                                 WHERE plan_id = %s AND status <> 'cancelled' FOR UPDATE""", (root["plan_id"],))}
    me = rows[inp.task_id]
    work = await _work(ctx, [inp.due_on, *(r["due_on"] for r in rows.values() if r["due_on"])])
    due = work.back(inp.due_on)
    if due < today():
        due = inp.due_on
    changed: dict[Any, tuple[date | None, date]] = {me["id"]: (min(me["start_on"], due) if me["start_on"] else None, due)}
    if due > me["due_on"]:
        nodes = [Node(r["id"], r["start_on"], r["due_on"], tuple(r["depends_on"]), r["status"] in OPEN, r["milestone"]) for r in rows.values()]
        changed |= push(nodes, me["id"], due, work)
    people: dict[UUID, list[str]] = {}
    marks = []
    for k, (start, new) in changed.items():
        r = rows[k]
        if r["milestone"]:
            start = new
            marks.append({"title": r["title"], "old": r["due_on"], "new": new})
        if new == r["due_on"]:
            continue
        await ctx.exec("UPDATE flow.tasks SET start_on = %s, due_on = %s, updated_at = now() WHERE id = %s", (start, new, k))
        await ctx.exec("""INSERT INTO flow.due_moves (plan_id, task_id, old_due, new_due, reason, side, root_id, moved_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                       (r["plan_id"], k, r["due_on"], new, inp.reason, inp.side, None if k == me["id"] else me["id"], inp.by))
        await ctx.track(TASK_SUBJECT, k, "due_on", r["due_on"], new)
        if r["assignee_id"] and r["assignee_id"] != inp.by:
            people.setdefault(r["assignee_id"], []).append(f"{r['title']} ({r['due_on']:%d/%m} → {new:%d/%m})")
    plan_due = await ctx.val("""UPDATE flow.plans SET due_on = greatest(due_on, %s) WHERE id = %s AND due_on IS NOT NULL RETURNING due_on""",
                             (max(new for _, new in changed.values()), root["plan_id"]))
    for who, lines in people.items():
        await ctx.notify([who], kind="task", title=f"{len(lines)} việc của anh/chị dời hạn", body=f"{inp.sender}: {inp.reason} — " + "; ".join(lines),
                         push=f"{len(lines)} việc dời hạn", open=_plan_open(root["plan_id"]))
    return {"due": due, "pushed": len(changed) - 1, "milestones": sorted(marks, key=lambda x: x["new"]), "plan_due": plan_due}


@m.query("side_options", resource="flow", title="Các bên của kế hoạch")
async def side_options(ctx: Ctx, inp: TaskRef) -> list[dict[str, str]]:
    """Tên các bên đã ghi trên việc của kế hoạch chứa việc này."""
    return [{"value": r["side"], "label": r["side"]} for r in await ctx.all(
        """SELECT DISTINCT o.side FROM flow.tasks t JOIN flow.tasks o ON o.plan_id = t.plan_id WHERE t.id = %s AND o.side <> '' ORDER BY o.side""", (inp.task_id,))]


# ── trang tình hình ──

class PlanIdIn(Input):
    plan_id: UUID = field("Kế hoạch", hidden=True)


ROWS: LiteralString = """SELECT id, title, status, phase, side, start_on, due_on, done_at, depends_on, milestone, signed_by, signed_on FROM flow.tasks
                         WHERE plan_id = %s AND status <> 'cancelled' ORDER BY due_on NULLS LAST, plan_ref, created_at"""


@m.query("plan_status_rows", resource=None, title="Việc và lần dời hạn của cả kế hoạch", internal=True, agent="deny", callers=("flow",),
         why="Trạng thái mốc và hạn gốc phải tính trên CẢ kế hoạch. Bên gọi: thẻ kế hoạch (sau khi người xem đã thấy kế hoạch qua RLS; tên việc phòng khác bị che trước khi "
             "trả ra), sign_milestone / edit_plan / trang tình hình (sau khi kiểm quyền ghi kế hoạch hoặc cầm link của ĐÚNG kế hoạch). Trả tên việc, bên, ngày, trạng thái, "
             "người ký, các lần dời; không người làm, không ghi chú, không trao đổi. [id: plan_id bên gọi đã kiểm]")
async def plan_status_rows(ctx: Ctx, inp: PlanIdIn) -> dict[str, Any]:
    return {"plan": await ctx.one("SELECT id, title, status, due_on, baseline_at FROM flow.plans WHERE id = %s", (inp.plan_id,)),
            "tasks": await ctx.all(ROWS, (inp.plan_id,)),
            "moves": await ctx.all("""SELECT m.id, m.task_id, m.old_due, m.new_due, m.reason, m.side, m.root_id, m.at FROM flow.due_moves m JOIN flow.plans p ON p.id = m.plan_id
                                      WHERE m.plan_id = %s AND (p.baseline_at IS NULL OR m.at > p.baseline_at) ORDER BY m.id""", (inp.plan_id,))}


def status_of(data: dict[str, Any], company: str, t0: date) -> dict[str, Any]:
    """Dữ liệu trang tình hình (hàm thuần). CHỈ mốc và việc có ghi bên thực hiện: việc nội bộ không ra ngoài, kể cả trong câu "vì sao" của mốc."""
    tasks, week = data["tasks"], timedelta(days=7)
    by = {t["id"]: t for t in tasks}
    shared = {t["id"] for t in tasks if t["side"] or t["milestone"]}
    first = moves.first_dues(data["moves"])
    marks = []
    for t, key, why, by_task in marks_of(tasks, t0):
        if by_task is not None and by_task["id"] not in shared:
            why = "Có việc chậm ảnh hưởng tới mốc"
        marks.append({"title": t["title"], "due_on": t["due_on"], "first_on": first.get(t["id"], t["due_on"]), "state": key, "label": STATE[key], "tone": STATE_TONE[key], "why": why})
    work = [t for t in tasks if t["side"] and not t["milestone"]]

    def line(t: dict[str, Any]) -> dict[str, Any]:
        return {"title": t["title"], "side": t["side"], "phase": t["phase"], "start_on": t["start_on"], "due_on": t["due_on"], "first_on": first.get(t["id"], t["due_on"]),
                "late": bool(t["status"] in OPEN and t["due_on"] and t["due_on"] < t0), "doing": t["status"] == "doing"}
    live = [t for t in work if t["status"] in OPEN]
    finished = [t for t in work if t["status"] == "done"]
    turn = [t for t in live if t["status"] == "doing" or (t["start_on"] or t["due_on"] or t0) <= t0]   # việc đã tới lượt
    waiting: dict[str, list[dict[str, Any]]] = {}
    for t in turn:
        waiting.setdefault(t["side"], []).append(line(t))
    sides = [{"side": k, "late": sum(x["late"] for x in v), "tasks": v} for k, v in waiting.items()]
    return {"kind": "plan", "company": company, "title": data["plan"]["title"], "as_of": t0, "closed": data["plan"]["status"] != "open", "baseline_on":
            data["plan"]["baseline_at"].astimezone(zone()).date() if data["plan"]["baseline_at"] else None,
            "done": len(finished), "total": len(work), "milestones": marks,
            "waiting": sorted(sides, key=lambda w: (-w["late"], w["side"])),   # bên đang trễ đứng trước
            "next": [line(t) for t in live if t not in turn and t["start_on"] and t["start_on"] <= t0 + week],
            "recent": [line(t) for t in finished if t["done_at"] and t["done_at"].astimezone(zone()).date() > t0 - week],
            "moves": [{"on": x["at"].astimezone(zone()).date(), "title": by[x["task_id"]]["title"], "old": x["old_due"], "new": x["new_due"], "reason": x["reason"], "side": x["side"],
                       "chain": x["root_id"] is not None} for x in reversed(data["moves"]) if x["task_id"] in shared]}


async def _status(ctx: Ctx, plan_id: UUID) -> dict[str, Any]:
    data = await ctx.call_system("flow.plan_status_rows", plan_id=plan_id)
    if data["plan"] is None or data["plan"]["status"] == "cancelled":
        raise NotFound("Kế hoạch không còn")
    return status_of(data, await ctx.company(), today())


def minutes(s: dict[str, Any]) -> str:
    """Biên bản tuần dạng chữ, để chép vào email / Zalo cho bên kia xác nhận."""
    d = lambda x: f"{x:%d/%m}"  # noqa: E731
    out = [f"BIÊN BẢN TIẾN ĐỘ TUẦN — {s['title']}", f"Tính tới ngày {s['as_of']:%d/%m/%Y}. Đã xong {s['done']}/{s['total']} việc.", "", "CÁC MỐC"]
    for x in s["milestones"]:
        old = f", hạn gốc {d(x['first_on'])}" if x["first_on"] != x["due_on"] else ""
        out.append(f"- {x['title']}: {d(x['due_on'])}{old}. {x['label']}" + (f" ({x['why']})" if x["why"] else ""))
    for title, rows in (("XONG TRONG 7 NGÀY QUA", s["recent"]), *((f"ĐANG CHỜ {w['side'].upper()}", w["tasks"]) for w in s["waiting"]), ("BẮT ĐẦU TRONG 7 NGÀY TỚI", s["next"])):
        if rows:
            out += ["", title, *(f"- {t['title']} (" + (f"{t['side']}, " if not title.startswith("ĐANG CHỜ") else "") + (f"hạn {d(t['due_on'])}" if t["due_on"] else "chưa có hạn")
                                  + (", quá hạn" if t["late"] else "") + ")" for t in rows)]
    week = [x for x in s["moves"] if x["on"] > s["as_of"] - timedelta(days=7)]
    if week:
        out += ["", "HẠN ĐÃ DỜI TRONG TUẦN", *(f"- {x['title']}: {d(x['old'])} → {d(x['new'])}. {x['reason']}" + (f" Phát sinh từ: {x['side']}." if x["side"] else "") for x in week)]
    return "\n".join([*out, "", "Anh/chị phản hồi email này để xác nhận nội dung trên."])


class StatusView(Input):
    once_link: str = field("Kế hoạch", hidden=True, max_length=200)   # "<mã kế hoạch>" hoặc "<mã kế hoạch>:<mã link>" ngay sau khi tạo link


@m.query("plan_report", resource="flow", title="Tình hình gửi đối tác")
async def plan_report(ctx: Ctx, inp: StatusView) -> dict[str, Any]:
    """Đúng những gì đối tác thấy qua link, cộng biên bản tuần để chép gửi: các mốc, việc đang chờ từng bên, việc tuần tới, hạn đã dời vì sao. Người phụ trách / quản lý."""
    pid_s, _, token = inp.once_link.partition(":")
    try:
        pid = UUID(pid_s)
    except ValueError as e:
        raise NotFound("Không thấy kế hoạch") from e
    p = await ctx.one("SELECT id, core.can_see('flow', owner_id, team_id) AS runs FROM flow.plans WHERE id = %s", (pid,))
    if p is None or not p["runs"]:
        raise NotFound("Không thấy kế hoạch (hoặc bạn không phụ trách)")
    s = await _status(ctx, pid)
    live = await links.current(ctx, LINK, pid)
    ref = {"plan_id": str(pid)}
    blocks: list[dict[str, Any]] = []
    if token and live and await links.matches(ctx, LINK, pid, token):
        blocks.append(ui.b_callout("accent", "Link gửi đối tác", "Link chỉ hiện lần này. Mất thì tạo link mới.",
                                   draft=f"Tình hình dự án {s['title']}, cập nhật hằng ngày: {settings.web_url.rstrip('/')}/c/{token}"))
    elif live:
        used = f"mở lần cuối {live['last_used_at'].astimezone(zone()):%d/%m %H:%M}" if live["last_used_at"] else "chưa ai mở"
        blocks.append(ui.b_callout("ok", "Đối tác đang xem được trang này", f"Tạo ngày {live['created_at'].astimezone(zone()):%d/%m/%Y}, {used}."))
    if not s["total"]:
        blocks.append(ui.b_callout("warn", "Chưa việc nào ghi bên thực hiện", "Trang chỉ có mốc và việc có ghi bên. Nhập cột “Bên thực hiện” từ Excel, hoặc ghi ở Lịch của việc."))
    blocks.append(ui.b_kpis([ui.kpi("Tiến độ", f"{s['done']}/{s['total']} việc", "text"),
                             *(ui.kpi(f"Đang chờ {w['side']}", f"{len(w['tasks'])} việc", "text", tone="red" if w["late"] else None,
                                      hint=f"{w['late']} việc quá hạn" if w["late"] else "") for w in s["waiting"])]))
    if s["milestones"]:
        blocks.append(ui.b_list([{"title": x["title"], "badge": x["label"], "tone": x["tone"], "subtitle": " · ".join(y for y in (
            f"{x['due_on']:%d/%m/%Y}", f"hạn gốc {x['first_on']:%d/%m}" if x["first_on"] != x["due_on"] else "", x["why"]) if y)} for x in s["milestones"]], "Các mốc"))
    for w in s["waiting"]:
        blocks.append(ui.b_list([_task_line(t) for t in w["tasks"]], f"Đang chờ {w['side']}"))
    if s["next"]:
        blocks.append(ui.b_list([_task_line(t, side=True) for t in s["next"]], "Bắt đầu trong 7 ngày tới"))
    if s["moves"]:
        blocks.append(ui.b_table(ui.table([{"id": i, **x} for i, x in enumerate(s["moves"][:50])], [
            ui.col("on", "Ngày", "date"), ui.col("title", "Việc"), ui.col("old", "Hạn cũ", "date"), ui.col("new", "Hạn mới", "date"), ui.col("reason", "Lý do", width=260),
            ui.col("side", "Phát sinh từ")], title="Hạn đã dời")))
    blocks.append(ui.b_callout("muted", "Biên bản tuần", "Chép gửi email hoặc Zalo để bên kia xác nhận.", draft=minutes(s)))
    acts = [ui.act("flow.share_plan", "Tạo link gửi đối tác" if not live else "Tạo link mới", ref, "primary" if not live else "")] + \
           ([ui.act("flow.baseline_plan", "Chốt lại hạn gốc" if s["baseline_on"] else "Chốt hạn gốc", ref)] if not s["closed"] else []) + \
           ([ui.act("flow.unshare_plan", "Tắt link", ref, "destructive")] if live else []) if ctx.p.can("flow", "write") else []
    return ui.card(s["title"], blocks, subtitle=f"Tính tới {s['as_of']:%d/%m/%Y}" + (f" · hạn gốc chốt {s['baseline_on']:%d/%m/%Y}" if s["baseline_on"] else " · chưa chốt hạn gốc"),
                   icon="person.2.badge.gearshape", actions=acts, open=[{"title": "Mở kế hoạch", **_plan_open(pid)}])


def _task_line(t: dict[str, Any], side: bool = False) -> dict[str, Any]:
    when = f"hạn {t['due_on']:%d/%m}" if t["due_on"] else "chưa có hạn"
    old = f"hạn gốc {t['first_on']:%d/%m}" if t["first_on"] and t["first_on"] != t["due_on"] else ""
    return {"title": t["title"], "subtitle": " · ".join(x for x in (t["side"] if side else "", t["phase"], when, old) if x),
            "badge": "Quá hạn" if t["late"] else ("Đang làm" if t["doing"] else "Chưa làm"), "tone": "bad" if t["late"] else ("accent" if t["doing"] else "muted")}


@m.command("share_plan", subject=(PLAN_SUBJECT, "plan_id"), resource="flow", title="Tạo link gửi đối tác", agent="deny", shows=("flow.plan_report", "once_link"),
           effect="Ai có link đều xem được trang tình hình, không cần đăng nhập. Link cũ của kế hoạch này ngừng chạy.",
           reversible="Tắt link bất cứ lúc nào")
async def share_plan(ctx: Ctx, inp: BaselineIn) -> dict[str, Any]:
    """Trang chỉ đọc: mốc, việc có ghi bên thực hiện, hạn đã dời. Không người làm, không ghi chú, không trao đổi, không việc nội bộ."""
    p = await _run_plan(ctx, inp.plan_id)
    token = await links.issue(ctx, LINK, p["id"], days=LINK_DAYS, renew=True)
    return {"once_link": f"{p['id']}:{token}", "summary": f"Đã tạo link tình hình của “{p['title']}”"}


@m.command("unshare_plan", subject=(PLAN_SUBJECT, "plan_id"), resource="flow", title="Tắt link gửi đối tác", agent="deny", reversible="Tạo link mới")
async def unshare_plan(ctx: Ctx, inp: BaselineIn) -> dict[str, Any]:
    p = await _run_plan(ctx, inp.plan_id, still_open=False)
    if not await links.revoke(ctx, LINK, p["id"]):
        raise Invalid("Kế hoạch chưa có link nào")
    return {"summary": f"Đã tắt link của “{p['title']}”"}


@m.query("link_view", resource="flow", title="Tình hình kế hoạch (đối tác xem qua link)", public=LINK, agent="deny")
async def link_view(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    return await _status(ctx, await ctx.val("SELECT core.link_ref()"))
