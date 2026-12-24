"""TÌNH HÌNH DỰ ÁN (ADR 0297) — hàm thuần, MỘT nơi tính cho mọi chỗ cần biết dự án tới đâu: trang dự án, danh sách, gợi ý buổi sáng, trợ lý.

Trả lời ba câu theo thứ tự người đọc cần: dự án có đang vướng không, vướng việc nào và AI đang giữ, mấy ngày tới có gì. Không dự báo ngày xong từ tốc độ làm việc
(bỏ 24/12/2026): kế hoạch đã có hạn từng việc và từng mốc, con số suy từ tốc độ hay nói ngược với chính các mốc đó.

``tasks`` = ``plans._plan_view``: việc phòng khác đã che tên nhưng đủ trạng thái, hạn, việc trước, bên — nên tính trên CẢ dự án mà không lộ tên việc.
"""

from collections import Counter
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from barista.api import zone
from barista.modules.flow import _task_open
from barista.modules.flow.milestones import STATE, STATE_TONE, marks_of
from barista.modules.flow.moves import OPEN

RISK = {"ok": "Đúng hẹn", "risk": "Có nguy cơ", "late": "Trễ", "review": "Chờ nghiệm thu", "done": "Đã nghiệm thu", "cancelled": "Đã huỷ"}
RISK_TONE = {"ok": "green", "risk": "orange", "late": "red", "review": "blue", "done": "gray", "cancelled": "gray"}
TONE = {"ok": "ok", "risk": "warn", "late": "bad", "review": "accent", "done": "ok", "cancelled": "muted"}
# vì sao một việc nằm ở "Đang vướng": (loại, chữ trong câu tóm tắt, màu)
STUCK = {"late": ("việc quá hạn", "bad"), "after": ("việc xếp sau mốc", "warn"), "blocked": ("việc đang kẹt", "bad"), "sign": ("mốc chờ ký", "bad"),
         "asked": ("việc chờ nhận", "warn")}
NOBODY = "Chưa giao ai"
NEXT_DAYS, MAX_NEXT, MAX_STUCK, MAX_HOLDERS = 7, 8, 12, 3


def _holder(t: dict[str, Any]) -> str:
    """Ai đang giữ việc: bên thực hiện (dự án làm cùng đối tác), không thì người làm, không thì phòng."""
    return t.get("side") or t.get("who") or t.get("team") or NOBODY


def _day(d: date, t0: date) -> str:
    return {0: "Hôm nay", 1: "Mai"}.get((d - t0).days, f"{d:%d/%m}" if d.year == t0.year or (d - t0).days < 60 else f"{d:%d/%m/%Y}")


def _left(d: date, t0: date) -> str:
    n = (d - t0).days
    if n < 0:
        return f"quá {-n} ngày"
    return {0: "hôm nay", 1: "ngày mai"}.get(n, f"còn {n} ngày" if n < 60 else f"còn {n // 7} tuần")


def _line(t: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"title": t["title"], "who": t.get("who") or "", **more, **({"open": _task_open(t["id"])} if t.get("seen", True) else {})}


def standing(plan: dict[str, Any], tasks: list[dict[str, Any]], t0: date, goal: dict[str, Any] | None = None, asked: Sequence[dict[str, Any]] = (),
             first: dict[Any, date] | None = None) -> dict[str, Any]:
    """``goal`` = mục tiêu đo được (``plans._goal``); ``asked`` = việc đang nhờ phòng khác, chưa ai nhận; ``first`` = hạn gốc của việc đã dời."""
    every = [t for t in tasks if t["status"] != "cancelled"]
    live = [t for t in every if not t["milestone"]]
    done = [t for t in live if t["status"] == "done"]
    left = [t for t in live if t["status"] in OPEN]
    marks = marks_of(every, t0)
    unsigned = [t for t, key, _, _ in marks if key != "signed"]
    shaky = [m for m in marks if m[1] in ("risk", "late")]
    late = [t for t in left if t["due_on"] and t["due_on"] < t0]
    due = plan["due_on"]

    # ---- đang vướng: mỗi việc một lý do, lý do nặng trước ----
    after: dict[Any, date] = {}
    for ms, _, _, bad in shaky:
        for t in bad:
            after.setdefault(t["id"], ms["due_on"])
    held: dict[str, list[tuple[str, dict[str, Any]]]] = {}

    def hold(kind: str, who: str, row: dict[str, Any]) -> None:
        held.setdefault(who, []).append((kind, {**row, "tone": STUCK[kind][1]}))
    for t in sorted(left, key=lambda x: (x["due_on"] or date.max, x["title"])):
        if t["due_on"] and t["due_on"] < t0:
            hold("late", _holder(t), _line(t, when=f"trễ {(t0 - t['due_on']).days} ngày"))
        elif t["status"] == "blocked":
            hold("blocked", _holder(t), _line(t, when="đang kẹt"))
        elif t["id"] in after:
            hold("after", _holder(t), _line(t, when=f"hạn {t['due_on']:%d/%m}, sau mốc {after[t['id']]:%d/%m}"))
    for ms, key, _, _ in marks:
        if key == "late":
            hold("sign", _holder(ms), _line(ms, when=f"chờ ký, quá {(t0 - ms['due_on']).days} ngày"))
    for r in asked:
        hold("asked", r["team"], {"title": r["title"], "who": "", "when": "chưa ai nhận"})
    heavy = {"late": 0, "sign": 0, "blocked": 1, "after": 2, "asked": 3}
    groups = sorted(held.items(), key=lambda kv: (min(heavy[k] for k, _ in kv[1]), -len(kv[1]), kv[0]))
    said = [f"{who} giữ " + " và ".join(f"{n} {STUCK[k][0]}" for k, n in Counter(k for k, _ in rows).items()) if who != NOBODY
            else f"{len(rows)} việc vướng chưa giao ai" for who, rows in groups]
    holders = ", ".join(said[:MAX_HOLDERS]) + (f" và {len(said) - MAX_HOLDERS} nơi khác" if len(said) > MAX_HOLDERS else "")

    # ---- mức chung + câu mở đầu ----
    behind = goal["status"] if goal and goal["status"] in ("risk", "late") else ""
    blocked = sum(t["status"] == "blocked" for t in left)
    head = ""
    if plan["status"] != "open":
        on = f" {plan['closed_at'].astimezone(zone()):%d/%m/%Y}" if plan.get("closed_at") else ""
        risk, head = plan["status"], RISK[plan["status"]] + on
    elif not every:
        risk, head = "ok", "Chưa có việc nào"
    elif not left and not unsigned and not asked and not behind and (goal is None or goal["status"] == "met"):
        risk, head = "review", "Xong mọi việc, chờ nghiệm thu"
    else:
        # "lung lay" = việc và mốc cộng lại; mục tiêu chậm kéo mức lên chứ không hạ xuống
        over = due is not None and due < t0
        slow = not done and bool(left) and due is not None and (due - t0).days <= NEXT_DAYS
        risk = "late" if late or over or behind == "late" or any(m[1] == "late" for m in shaky) else "risk" if shaky or blocked or slow or behind else "ok"
        if over and due:
            head = f"Quá hạn dự án {(t0 - due).days} ngày"
        elif shaky:
            head = f"{len(shaky)} mốc đang vướng"
        elif late:
            head = f"{len(late)} việc quá hạn"
        elif blocked:
            head = f"{blocked} việc đang kẹt"
        elif behind:
            head = "Mục tiêu đang chậm"
        elif slow and due:
            head = f"Còn {(due - t0).days} ngày, chưa xong việc nào"
        elif not left and unsigned:
            head = f"Xong mọi việc, còn {len(unsigned)} mốc chờ ký"
        elif not left and asked:
            head = f"Còn {len(asked)} việc chờ phòng khác nhận"
        elif not left:
            head = "Xong mọi việc, chưa đạt mục tiêu"
        else:
            head = "Đang đúng hẹn"
    count = f"Đã xong {len(done)} trong {len(live)} việc" if live else ""
    note = (plan.get("closed_note") or "").strip() if plan["status"] != "open" else ""
    why = [goal["why"]] if goal and (behind or (not left and goal["status"] != "met")) and plan["status"] == "open" else []
    text = ". ".join(x.rstrip(".") for x in (*why, note, holders if plan["status"] == "open" else "", count) if x)
    # một dòng trong danh sách dự án: đã có thanh tiến độ nên không nhắc lại số việc xong; câu "ai giữ mấy việc quá hạn" đã nói thay câu mở đầu cùng nghĩa
    same = bool(holders) and head.endswith(("việc quá hạn", "việc đang kẹt"))
    brief = ". ".join(x.rstrip(".") for x in ("" if same else head, *why, holders) if x)

    # ---- mấy ngày tới ----
    listed = {t["id"] for t in late} | set(after) | {t["id"] for t in left if t["status"] == "blocked"}
    coming = sorted((t for t in (*left, *unsigned) if t["due_on"] and t["due_on"] >= t0 and t["id"] not in listed), key=lambda t: (t["due_on"], t["title"]))
    soon = [t for t in coming if t["due_on"] <= t0 + timedelta(days=NEXT_DAYS)]
    how = Counter(t.get("done_by") or "self" for t in done)
    dropped = sum(1 for t in tasks if t["status"] == "cancelled" and t.get("checked"))   # việc có bộ kiểm bị huỷ: hiện rõ, không lặng lẽ rơi khỏi tổng
    proof = " · ".join(f"{n} {what}" for n, what in ((how["evidence"], "có bằng chứng"), (how["self"], "tự báo"), (how["override"], "ngoại lệ"), (dropped, "huỷ (có bộ kiểm)")) if n)
    return {
        "risk": risk, "headline": head, "text": text + "." if text else "", "brief": brief, "total": len(live), "done": len(done), "overdue": len(late), "proof": proof,
        "stuck": [{"holder": who, "items": [row for _, row in rows][:MAX_STUCK], "more": max(0, len(rows) - MAX_STUCK)} for who, rows in groups],
        "next_title": f"{NEXT_DAYS} ngày tới" if soon or not coming else "Sắp tới",
        "next": [_line(t, on=_day(t["due_on"], t0), milestone=t["milestone"]) for t in (soon or coming[:3])[:MAX_NEXT]], "next_more": max(0, len(soon) - MAX_NEXT),
        "milestones": [{"title": ms["title"], "due_on": ms["due_on"], "days": _left(ms["due_on"], t0) if ms["due_on"] and key != "signed" else "", "state": key,
                        "label": STATE[key], "tone": STATE_TONE[key], "why": why_, "wait": f"Chờ {_holder(bad[0])}: {bad[0]['title']}" if bad and _holder(bad[0]) != NOBODY else why_,
                        "first_on": (first or {}).get(ms["id"]) if (first or {}).get(ms["id"]) != ms["due_on"] else None,
                        **({"open": _task_open(ms["id"])} if ms.get("seen", True) else {})} for ms, key, why_, bad in marks],
    }
