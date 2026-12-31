"""BẢO ĐẢM TIỀN (ADR 0228 §D, chặng 2 "Business Assurance") — số đầu tiên: hồ sơ khoản lệch (0223) đã BẮT được bao nhiêu tiền, XỬ LÝ xong bao nhiêu, mất bao lâu.

Chỉ ĐỌC ``acct.discrepancy_dossiers`` (cùng schema; RLS như mọi truy vấn: người phạm vi hẹp chỉ thấy hồ sơ giao cho mình). Không cột mới, không trạng thái mới —
mọi định nghĩa dưới đây dựng trên đúng bốn trạng thái có sẵn ``open | resolved | written_off | dismissed`` và hai mốc ``created_at`` / ``closed_at``
(CHECK của bảng: ``status = 'open'`` ⇔ ``closed_at IS NULL``).

ĐỊNH NGHĨA (một nguồn cho tập dữ liệu ``acct.ds_dossiers`` lẫn màn "Tiền chưa khớp" — cùng ``BASE``):

* **Tiền lệch phát hiện** ("caught") = số tiền của GIAO DỊCH NGÂN HÀNG (dòng sao kê) mà hệ thống đã mở hồ sơ vì không khớp công nợ — ``facts.line.amount_vnd``.
  Số tiền của dòng sao kê không đổi sau khi nạp; hồ sơ chụp nó lúc dựng ⇒ đọc từ hồ sơ (không JOIN ``acct.bank_lines``, bảng đó chỉ người phạm vi cả
  công ty thấy ⇒ người phạm vi hẹp sẽ ra 0 đ giả). Tính theo NGÀY MỞ hồ sơ. Gồm cả hồ sơ sau đó bị đóng vì không phải khoản lệch (xem "Đã đóng — không phải
  khoản lệch" để trừ ra). KHÔNG phải "phần thiếu so với công nợ": phần thiếu lúc mở không được lưu bất biến (``facts`` được làm mới khi hồ sơ còn mở).
* **Đã xử lý xong** ("resolved / recovered") = hồ sơ ở ``resolved`` HOẶC ``written_off``: code đã kiểm dòng tiền phân bổ HẾT vào khoản phải thu và các khoản hồ
  sơ nhắm tới không còn nợ (``dossier._evaluate``). Tiền đã xử lý = số tiền của dòng sao kê đó (toàn bộ đã ghi vào công nợ). Tính theo NGÀY ĐÓNG.
* **Phần thiếu đã xoá** ("written off") = ``written_off_vnd``: phần phải thu đã giảm qua phiếu duyệt (``acct.write_off_dossier`` → giấy báo có) — tiền công ty
  CHẤP NHẬN không thu, không phải tiền thu về. Cộng trên mọi hồ sơ (kể cả còn mở); lọc theo ngày đóng thì chỉ gồm hồ sơ đã đóng trong kỳ.
* **Đã đóng — không phải khoản lệch** = ``dismissed`` (dòng sao kê bị bỏ qua, hoặc kế toán đóng có lý do). Không tính vào đã xử lý.
* **Còn mở** = ``open``; tiền = số tiền dòng sao kê của hồ sơ đang mở. Đồng nhất: phát hiện = đã xử lý + không phải khoản lệch + còn mở (cùng tập hồ sơ).
* **Số ngày xử lý** = ngày đóng − ngày mở (ngày theo múi giờ công ty, đóng cùng ngày = 0), CHỈ hồ sơ đã xử lý xong. Mốc mở là lúc HỒ SƠ được dựng (vòng quét /
  kế toán lập tay), không phải ngày tiền về; mốc đóng là lúc code thấy đủ điều kiện (phiếu thu mới, sau xoá phần thiếu, hoặc vòng quét ~20 phút).
  Tập dữ liệu chỉ cộng / đếm được ⇒ có TRUNG BÌNH (tổng ngày ÷ số hồ sơ); TRUNG VỊ chỉ ở màn (tính riêng bằng SQL trên cùng ``BASE``).
"""

from datetime import date, timedelta
from typing import Any, LiteralString

from barista.api import Ctx, Dim, Measure, NoInput, Ratio, Screen, add_months, dong, today, ui
from barista.modules.acct import G_IN, m
from barista.modules.acct import dossier_logic as L
from barista.modules.acct.common import LINE_LEFT
from barista.modules.acct.dossier import STATUS

# Một dòng = một hồ sơ khoản lệch. ``source`` = phần đầu (trước dấu chấm) nguồn của khoản phải thu ĐẦU TIÊN hồ sơ nhắm tới — đọc từ ứng viên đã chụp trong hồ sơ
# (RLS của hồ sơ, không phải của khoản phải thu); hồ sơ không nhắm khoản nào ⇒ ''.
BASE: LiteralString = """
    SELECT d.code, d.status, d.pattern, d.due_on, e.code AS entity, coalesce(u.name, u.email, '') AS assignee,
           split_part(coalesce((SELECT c->>'source' FROM jsonb_array_elements(d.facts->'candidates') c WHERE c->>'code' = d.target_codes[1] LIMIT 1), ''), '.', 1) AS source,
           coalesce((d.facts->'line'->>'amount_vnd')::bigint, 0) AS amount_vnd, d.written_off_vnd,
           d.status IN ('resolved', 'written_off') AS resolved,
           (d.created_at AT TIME ZONE core.tz())::date AS opened_on, (d.closed_at AT TIME ZONE core.tz())::date AS closed_on,
           CASE WHEN d.status IN ('resolved', 'written_off') THEN (d.closed_at AT TIME ZONE core.tz())::date - (d.created_at AT TIME ZONE core.tz())::date END AS days,
           d.facts->'line'->>'payer' AS payer
    FROM acct.discrepancy_dossiers d JOIN core.legal_entities e ON e.id = d.entity_id LEFT JOIN core.users u ON u.id = d.owner_id"""


m.dataset(
    "dossiers", "Hồ sơ khoản lệch", resource="acct",
    description=("Hồ sơ khoản lệch: tiền giao dịch có hồ sơ, đã xử lý (ghi hết vào công nợ), còn mở, ngày xử lý. Tháng mở = phát hiện; tháng "
                 "đóng = đã xử lý. Định nghĩa: màn Tiền chưa khớp."),
    base=BASE,
    dims={"opened_month": Dim("Tháng mở", "to_char(t.opened_on, 'YYYY-MM')", month=True),
          "closed_month": Dim("Tháng đóng", "coalesce(to_char(t.closed_on, 'YYYY-MM'), '')", month=True),
          "status": Dim("Kết quả", "t.status", labels=STATUS), "pattern": Dim("Dấu hiệu", "t.pattern", labels=L.PATTERNS),
          "entity": Dim("Pháp nhân", "t.entity"), "assignee": Dim("Người phụ trách", "t.assignee"),
          "source": Dim("Nguồn công nợ", "t.source")},
    measures={"opened": Measure("Số hồ sơ", "count(*)"),
              "caught_vnd": Measure("Tiền phát hiện", "sum(t.amount_vnd)", "money"),
              "resolved": Measure("Hồ sơ đã xử lý", "count(*) FILTER (WHERE t.resolved)"),
              "resolved_vnd": Measure("Tiền đã xử lý", "sum(t.amount_vnd) FILTER (WHERE t.resolved)", "money"),
              "written_off_vnd": Measure("Phần thiếu đã xoá", "sum(t.written_off_vnd)", "money"),
              "dismissed": Measure("Hồ sơ không phải lệch", "count(*) FILTER (WHERE t.status = 'dismissed')"),
              "dismissed_vnd": Measure("Tiền không phải lệch", "sum(t.amount_vnd) FILTER (WHERE t.status = 'dismissed')", "money"),
              "open": Measure("Hồ sơ còn mở", "count(*) FILTER (WHERE t.status = 'open')"),
              "open_vnd": Measure("Tiền còn mở", "sum(t.amount_vnd) FILTER (WHERE t.status = 'open')", "money"),
              "days_sum": Measure("Tổng ngày xử lý", "sum(t.days) FILTER (WHERE t.resolved)"),
              "avg_days": Ratio("Ngày xử lý trung bình", "days_sum", "resolved", "number")},
    dates={"opened_on": "Ngày mở hồ sơ", "closed_on": "Ngày đóng hồ sơ"},
    # trước ngày công ty đặt luật khoản lệch đầu tiên vòng quét chưa chạy (0223 soát 14/11) — hồ sơ khi đó chỉ do kế toán lập tay ⇒ số chưa đủ
    coverage="SELECT min(created_at)::date AS reliable_from FROM acct.discrepancy_rules WHERE active",
)


# ── Màn "Tiền chưa khớp" ──

PERIOD_SQL: LiteralString = """
    SELECT count(*) FILTER (WHERE t.opened_on >= %(a)s AND t.opened_on < %(b)s) AS opened,
           coalesce(sum(t.amount_vnd) FILTER (WHERE t.opened_on >= %(a)s AND t.opened_on < %(b)s), 0)::bigint AS caught_vnd,
           count(*) FILTER (WHERE t.resolved AND t.closed_on >= %(a)s AND t.closed_on < %(b)s) AS resolved,
           coalesce(sum(t.amount_vnd) FILTER (WHERE t.resolved AND t.closed_on >= %(a)s AND t.closed_on < %(b)s), 0)::bigint AS resolved_vnd,
           coalesce(sum(t.written_off_vnd) FILTER (WHERE t.closed_on >= %(a)s AND t.closed_on < %(b)s), 0)::bigint AS written_off_vnd,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY t.days) FILTER (WHERE t.resolved AND t.closed_on >= %(a)s AND t.closed_on < %(b)s) AS median_days
    FROM (""" + BASE + """) t"""

# Tiền về đã nằm trên sao kê quá ngần này ngày mà chưa ghi vào công nợ — chưa chắc đã thành hồ sơ khoản lệch (vòng quét chỉ dựng hồ sơ cho dòng khớp
# được một phần / sai mẫu), nên màn KHÔNG được báo xanh chỉ vì "không còn hồ sơ mở" (rà 23/11/2026: ô xanh trong khi còn dòng chưa khớp từ 01/11).
STALE_DAYS = 3
STALE_SQL: LiteralString = f"""SELECT count(*) AS n, coalesce(sum({LINE_LEFT}), 0)::bigint AS amount_vnd, min(received_on) AS since
                               FROM acct.bank_lines WHERE direction = 'in' AND status = 'open' AND received_on <= %s"""

# KHOẢN ĐANG TREO: hồ sơ khoản lệch còn mở + tiền về quá ``STALE_DAYS`` ngày chưa ghi mà chưa có hồ sơ. Mỗi dòng sao kê đúng MỘT lần; tiền = phần CHƯA ghi.
HANGING_SQL: LiteralString = f"""
    SELECT d.code, (d.facts->'line'->>'left_vnd')::bigint AS left_vnd, d.pattern, coalesce(u.name, u.email, '') AS assignee, d.due_on,
           d.facts->'line'->>'payer' AS payer, l.received_on
    FROM acct.discrepancy_dossiers d JOIN acct.bank_lines l ON l.id = d.line_id LEFT JOIN core.users u ON u.id = d.owner_id WHERE d.status = 'open'
    UNION ALL
    SELECT NULL, {LINE_LEFT}, '', '', NULL, payer, received_on FROM acct.bank_lines
    WHERE direction = 'in' AND status = 'open' AND received_on <= %s
      AND NOT EXISTS (SELECT 1 FROM acct.discrepancy_dossiers d WHERE d.line_id = bank_lines.id AND d.status = 'open')
    ORDER BY left_vnd DESC, received_on"""

SHOWN = 10


def _days(v: Any) -> str:
    f = float(v)
    return f"{f:.0f} ngày" if f == int(f) else f"{f:.1f} ngày".replace(".", ",")


async def _period(ctx: Ctx, a: date, b: date) -> dict[str, Any]:
    return await ctx.one(PERIOD_SQL, {"a": a, "b": b}) or {}


def _done(p: dict[str, Any], when: str) -> dict[str, Any]:
    """Một kỳ thành một dòng đọc được: bắt được bao nhiêu, xong bao nhiêu, thường mất mấy ngày."""
    if not p.get("opened") and not p.get("resolved"):
        return {"title": f"{when}: không có khoản lệch nào"}
    return {"title": f"{when}: " + (f"xử lý xong {dong(p['resolved_vnd'])} ({p['resolved']} khoản)" if p["resolved"] else "chưa xử lý xong khoản nào"),
            "subtitle": " · ".join(x for x in (f"phát hiện {dong(p['caught_vnd'])} ({p['opened']} khoản)",
                                               f"thường mất {_days(p['median_days'])}" if p.get("median_days") is not None else "",
                                               f"bỏ qua phần thiếu {dong(p['written_off_vnd'])}" if p.get("written_off_vnd") else "") if x)}


def _hanging(r: dict[str, Any], t: date) -> dict[str, Any]:
    waited = f"về {r['received_on']:%d/%m}, treo {(t - r['received_on']).days} ngày"
    late = bool(r["due_on"] and r["due_on"] < t)
    why = [L.PATTERNS.get(r["pattern"]) or r["pattern"], r["assignee"] or "chưa giao ai"] if r["code"] else ["Chưa ghi vào khoản phải thu nào"]
    return {"title": f"{(r['payer'] or '').strip() or 'Chưa rõ bên chuyển'} — {dong(r['left_vnd'])}", "subtitle": " · ".join([*why, waited]),
            **({"badge": f"Quá hạn {(t - r['due_on']).days} ngày"} if late else {}), "tone": "bad" if late else "warn",
            "open": {"query": "acct.dossier", "input": {"code": r["code"]}} if r["code"] else {"query": "acct.reconcile", "input": {}}}


@m.query("assurance", resource="acct", title="Tiền chưa khớp", min_scope="all")
async def assurance(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Khoản tiền về nào còn treo (hồ sơ khoản lệch đang mở + tiền chưa ghi quá 3 ngày), khoản lớn đứng đầu; dưới gập: đã xử lý được bao nhiêu tháng này và
    3 tháng trước. Số do code tính trên toàn công ty (định nghĩa ở đầu ``acct/assurance.py``); trợ lý chỉ nói lại thẻ."""
    t = today()
    m0 = t.replace(day=1)
    m3 = add_months(m0, -3)
    rows = await ctx.all(HANGING_SQL, (t - timedelta(days=STALE_DAYS),))
    late = sum(1 for r in rows if r["due_on"] and r["due_on"] < t)
    blocks: list[dict[str, Any]] = []
    if rows:
        oldest = max((t - r["received_on"]).days for r in rows)
        blocks.append(ui.b_kpis([ui.kpi("Đang treo", sum(r["left_vnd"] for r in rows), "money", tone="orange", hint=f"{len(rows)} khoản"),
                                 *([ui.kpi("Quá hạn xử lý", f"{late} khoản", "text", tone="red")] if late else []),
                                 ui.kpi("Treo lâu nhất", f"{oldest} ngày", "text")]))
        blocks.append(ui.b_list([_hanging(r, t) for r in rows[:SHOWN]], "Cần xử lý" + (f" · {SHOWN} khoản lớn nhất" if len(rows) > SHOWN else "")))
    else:
        blocks.append(ui.b_callout("ok", "Không còn khoản nào treo", "Tiền về đều đã ghi vào đúng khoản phải thu."))
    months = {"by": ["opened_month"], "measures": ["caught_vnd", "resolved_vnd"]}
    blocks.append(ui.b_list([_done(await _period(ctx, m0, add_months(m0, 1)), "Tháng này"),
                             _done(await _period(ctx, m3, m0), f"Tháng {m3.month} đến {add_months(m0, -1).month}"),
                             {"title": "Từng tháng", "open": {"query": "acct.ds_dossiers", "input": months}},
                             {"title": "Mọi khoản lệch, kể cả đã đóng", "open": {"query": "acct.dossiers", "input": {}}}], "Đã xử lý", folded=True))
    return ui.card("Tiền chưa khớp", blocks, icon="lock.shield")


m.screens("transactions", (
    Screen("money_assurance", "Tiền chưa khớp", "lock.shield", "acct.assurance", tint="indigo", min_scope="all", group=G_IN,
           tab_of="reconcile", tab="Tiền chưa khớp",
           about="Tiền đã về ngân hàng nhưng chưa khớp sổ: lệch bao nhiêu, xử lý xong bao nhiêu, còn treo khoản nào."),
), rank=70)
