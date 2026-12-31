"""SẴN SÀNG CHẠY THẬT — mỗi pháp nhân một bảng kiểm do MÁY TÍNH từ dữ liệu đang có, không ai đánh dấu tay: mục nào đạt, mục nào chưa, vì sao, bấm vào đâu để sửa.

Hai mức theo công ty: chỉ làm giao dịch rồi xuất sang phần mềm kế toán khác ⇒ cần đủ số hiệu để xuất, số dư đầu kỳ là nên làm; LÀM SỔ trên Barista (bật gói
``accounting``) ⇒ số dư đầu kỳ bắt buộc, thêm phần so số dư với phần mềm cũ.

Chỉ đọc. Không thay danh sách việc chung ở Đưa vào dùng (hợp đồng, đào tạo, kiểm thử là việc của người) — đây là phần số liệu kế toán của danh sách đó."""

from datetime import date, timedelta
from typing import Any
from uuid import UUID

from barista.api import Ctx, Input, Screen, dong, entities, field, today, ui
from barista.kernel import ledger
from barista.modules.acct import ACCOUNTING, G_BOOK, m
from barista.modules.acct.common import LINE_LEFT, _misa_account
from barista.modules.acct.old_books import compared

FRESH_DAYS = 7     # sao kê mới trong ngần này ngày thì coi là đang nạp đều
STALE_DAYS = 3     # cùng mốc với màn Tiền chưa khớp
GROUPS = ("Khai báo", "Số liệu", "So với phần mềm cũ")   # nhóm cuối chỉ có khi công ty làm sổ trên Barista
BADGE = {"ok": "Đạt", "must": "Bắt buộc", "should": "Nên làm"}
TONE = {"ok": "ok", "must": "bad", "should": "warn"}


def _item(group: str, title: str, ok: bool, why: str, query: str, inp: dict[str, Any] | None = None, *, must: bool = True) -> dict[str, Any]:
    return {"group": group, "title": title, "state": "ok" if ok else "must" if must else "should", "why": why, "open": {"query": query, "input": inp or {}}}


async def _checks(ctx: Ctx, eid: UUID, ent: dict[str, Any], tax_code: str) -> list[dict[str, Any]]:
    t = today()
    code = ent["code"]
    books = ctx.p.packs is None or ACCOUNTING in ctx.p.packs   # công ty làm sổ ngay trên Barista?
    out = [_item("Khai báo", "Thông tin pháp nhân", bool(tax_code), f"Mã số thuế {tax_code}" if tax_code else "Chưa có mã số thuế", "admin.legal_entities")]
    banks = await ctx.all("""SELECT b.code, b.label, (SELECT max(l.received_on) FROM acct.bank_lines l WHERE l.bank_account_id = b.id) AS last
                             FROM acct.bank_accounts b WHERE b.entity_id = %s AND b.active ORDER BY b.code""", (eid,))
    out.append(_item("Khai báo", "Tài khoản ngân hàng", bool(banks), f"Đã khai {len(banks)} tài khoản" if banks else "Chưa khai tài khoản nào nên chưa biết tiền về tài khoản nào",
                     "acct.bank_accounts"))
    mapping = await ctx.all("SELECT ledger_prefix, misa_account FROM acct.account_map")
    used = await ledger.balances_on(ctx, t, eid)
    unnamed = [r["name"] for r in used if _misa_account(r["code"], mapping) == "????"]
    out.append(_item("Khai báo", "Số hiệu tài khoản kế toán" if books else "Số hiệu tài khoản để xuất MISA", bool(used) and not unnamed,
                     "Sổ chưa có số nào để kiểm" if not used else f"Cả {len(used)} tài khoản có số dư đều có số hiệu" if not unnamed else
                     f"{len(unnamed)} tài khoản chưa có số hiệu: {', '.join(unnamed[:3])}" + ("…" if len(unnamed) > 3 else ""), "acct.account_map"))

    opening = await ctx.one("SELECT code, cut_on FROM acct.opening_batches WHERE entity_id = %s AND status = 'posted' ORDER BY cut_on DESC LIMIT 1", (eid,))
    out.append(_item("Số liệu", "Số dư đầu kỳ", opening is not None, f"Đã ghi lô {opening['code']}, chốt tại {opening['cut_on']:%d/%m/%Y}" if opening else
                     "Chưa ghi. Sổ đang bắt đầu từ số 0" if books else "Chưa ghi số dư tài khoản ngân hàng, nên dòng tiền dự phóng bắt đầu từ số 0", "acct.opening_batches", must=books))
    late = [b for b in banks if b["last"] is None or (t - b["last"]).days > FRESH_DAYS]
    out.append(_item("Số liệu", "Sao kê nạp đều", bool(banks) and not late, "Cần khai tài khoản ngân hàng trước" if not banks else
                     f"Mọi tài khoản có sao kê trong {FRESH_DAYS} ngày qua" if not late else
                     "; ".join(f"{b['label']}: " + (f"mới tới {b['last']:%d/%m/%Y}" if b["last"] else "chưa có sao kê") for b in late[:3]), "acct.cash_moves", must=False))
    stale = await ctx.one(f"""SELECT count(*) AS n, coalesce(sum({LINE_LEFT}), 0)::bigint AS v FROM acct.bank_lines
                              WHERE direction = 'in' AND status = 'open' AND entity_id = %s AND received_on <= %s""", (eid, t - timedelta(days=STALE_DAYS))) or {"n": 0, "v": 0}
    out.append(_item("Số liệu", "Tiền về đã ghi hết", not stale["n"], f"Không còn khoản nào quá {STALE_DAYS} ngày" if not stale["n"] else
                     f"{stale['n']} khoản tiền về quá {STALE_DAYS} ngày chưa ghi, tổng {dong(int(stale['v']))}", "acct.reconcile", must=False))
    lock = await ledger.locked_through(ctx, eid)
    cut = opening["cut_on"] if opening else None
    out.append(_item("Số liệu", "Khoá kỳ cũ", lock is not None and (cut is None or lock >= cut), f"Đã khoá tới {lock:%d/%m/%Y}" if lock else "Chưa khoá kỳ nào, số cũ còn sửa được",
                     "acct.periods", must=False))
    if not books:
        return out

    dates: list[date] = [r["as_of"] for r in await ctx.all("SELECT DISTINCT as_of FROM acct.old_balances WHERE entity_id = %s ORDER BY as_of DESC LIMIT 2", (eid,))]
    results = [(d, [r for r in await compared(ctx, eid, d) if r["state"] != "same"]) for d in dates]
    where = {"entity_code": code}
    out.append(_item("So với phần mềm cũ", "Số dư khớp phần mềm cũ", bool(results) and not results[0][1], "Chưa so lần nào" if not results else
                     f"Khớp tại {results[0][0]:%d/%m/%Y}" if not results[0][1] else f"Còn {len(results[0][1])} tài khoản lệch tại {results[0][0]:%d/%m/%Y}", "acct.compare_old", where))
    two = len(results) == 2 and (results[0][0].year, results[0][0].month) != (results[1][0].year, results[1][0].month) and not results[0][1] and not results[1][1]
    out.append(_item("So với phần mềm cũ", "Khớp hai tháng liền", two, f"Khớp tại {results[1][0]:%d/%m/%Y} và {results[0][0]:%d/%m/%Y}" if two else
                     "Cần hai tháng gần nhất cùng khớp mới yên tâm bỏ phần mềm cũ", "acct.compare_old", where, must=False))
    return out


class ReadyIn(Input):
    entity_code: str = field("Pháp nhân", "", options_query="admin.entity_options", primary=True, placeholder="Tất cả")


@m.query("readiness", resource="acct", title="Sẵn sàng chạy thật", min_scope="all")
async def readiness(ctx: Ctx, inp: ReadyIn) -> dict[str, Any]:
    """Từng pháp nhân đã đủ điều kiện chạy thật trên Barista chưa: mục nào đạt, mục nào còn thiếu, vì sao và mở đâu để sửa. Máy tính từ dữ liệu, không ai đánh dấu."""
    ents = await ctx.all("SELECT id, code, name, tax_code FROM core.legal_entities WHERE active ORDER BY is_default DESC, code")
    if inp.entity_code.strip() or len(ents) == 1:
        eid = await entities.resolve(ctx, inp.entity_code)
        e = next(x for x in ents if x["id"] == eid)
        rows = await _checks(ctx, eid, e, e["tax_code"])
        must = [r for r in rows if r["state"] == "must"]
        should = [r for r in rows if r["state"] == "should"]
        ok = len(rows) - len(must) - len(should)
        head = (ui.b_callout("warn", f"Chưa nên chạy thật: còn {len(must)} việc bắt buộc", f"Làm trước: {must[0]['title'].lower()}. {must[0]['why']}.") if must else
                ui.b_callout("ok", "Đủ điều kiện chạy thật", f"Còn {len(should)} việc nên làm thêm." if should else "Mọi mục đều đạt."))
        blocks = [ui.b_kpis([ui.kpi("Đạt", f"{ok}/{len(rows)}", "text", tone="green" if ok == len(rows) else None),
                             ui.kpi("Bắt buộc còn lại", len(must), tone="red" if must else None), ui.kpi("Nên làm", len(should), tone="orange" if should else None)]), head]
        blocks += [ui.b_list([{"title": r["title"], "subtitle": r["why"], "badge": BADGE[r["state"]], "tone": TONE[r["state"]], "open": r["open"]} for r in rows if r["group"] == g], g)
                   for g in GROUPS if any(r["group"] == g for r in rows)]
        return ui.card(f"Sẵn sàng chạy thật · {e['name']}", blocks, subtitle="Máy tự kiểm từ dữ liệu đang có. Bấm một dòng để mở chỗ cần sửa.", icon="checklist")
    items = []
    ready = 0
    for e in ents:
        rows = await _checks(ctx, e["id"], e, e["tax_code"])
        must = [r for r in rows if r["state"] == "must"]
        ready += not must
        items.append({"title": e["name"], "subtitle": f"Đạt {sum(r['state'] == 'ok' for r in rows)}/{len(rows)}" + (f" · còn thiếu: {', '.join(r['title'].lower() for r in must)}" if must else
                                                      f" · nên làm thêm: {', '.join(r['title'].lower() for r in rows if r['state'] == 'should')}" if len(must) < sum(r["state"] != "ok" for r in rows) else ""),
                      "badge": "Đủ điều kiện" if not must else f"Còn {len(must)} việc", "tone": "bad" if must else "ok" if all(r["state"] == "ok" for r in rows) else "warn",
                      "open": {"query": "acct.readiness", "input": {"entity_code": e["code"]}}})
    return ui.card("Sẵn sàng chạy thật", [ui.b_kpis([ui.kpi("Pháp nhân đủ điều kiện", f"{ready}/{len(ents)}", "text", tone="green" if ready == len(ents) else None)]),
                                          ui.b_list(items, "Từng pháp nhân")], subtitle="Máy tự kiểm từ dữ liệu đang có. Bấm một pháp nhân để xem từng mục.", icon="checklist")


m.screens("transactions", (
    Screen("readiness", "Sẵn sàng chạy thật", "checklist", "acct.readiness", tint="green", min_scope="all", group=G_BOOK, pinnable=False, tab_of="periods", tab="Sẵn sàng chạy thật",
           about="Trước ngày chạy thật, từng pháp nhân còn thiếu gì. Máy tự kiểm từ dữ liệu, bấm vào mục để sửa."),
), rank=46)
