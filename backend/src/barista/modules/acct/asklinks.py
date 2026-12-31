"""LINK MỘT CHẠM CHO NGƯỜI NGOÀI (ADR 0281) — hai việc của Tài chính trên năng lực link chung (0064 / 0075):

* HỎI DÒNG SAO KÊ CHƯA RÕ: kế toán chọn các dòng tiền ra chưa có lệnh chi / tiền vào chưa phân bổ ⇒ máy soạn sẵn MỘT bộ câu hỏi (ngày · số tiền · nội
  dung · bên kia · 4 số cuối tài khoản — không số dư, không dòng khác), mở yêu cầu ngoài (``asks.open``) gắn hồ sơ ``acct.line_questions``. Người ngoài mở
  link trong Zalo, mỗi dòng bấm một lựa chọn và chụp ảnh nếu có. Câu trả lời về ĐÚNG dòng (``acct.line_questions``, bên nghe ``asks.item_answered``);
  kế toán nhận rồi mới mở lệnh đề xuất đúng lựa chọn (phiếu chi phí điền sẵn, bỏ qua có lý do). Câu trả lời KHÔNG ghi sổ, KHÔNG đổi ``bank_lines``.
* LINK THU TIỀN: link ``acct.pay`` cho MỘT khoản phải thu — trang công khai chỉ hiện tên công ty, nội dung khoản, số CÒN phải thu, hạn, tài khoản nhận
  và mã VietQR (dựng ở máy chủ, cùng luật với thẻ nội bộ). Người trả có thể gửi kèm ảnh chuyển khoản: căn cứ phụ, không ghi nhận tiền — tiền về vẫn là
  dòng sao kê khớp ở Đối soát (0057).
"""

import base64
import re
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

from barista.api import Action as A
from barista.api import (
    Conflict,
    Ctx,
    Denied,
    Desk,
    Event,
    Input,
    Invalid,
    Line,
    NoInput,
    NotFound,
    Open,
    Screen,
    SubjectRef,
    dong,
    field,
    files,
    kpi,
    line,
    links,
    num,
    today,
    ui,
)
from barista.modules.acct import m
from barista.modules.acct.common import LINE_LEFT

QUESTIONS = "acct.line_questions"
PAY = "acct.pay"
OUT_CHOICES = ("Trả nhà cung cấp", "Tạm ứng", "Chi cá nhân", "Khác")
IN_CHOICES = ("Khách trả tiền hàng", "Vay / góp vốn", "Hoàn tiền", "Khác")
EXPENSE = "Trả nhà cung cấp"   # lựa chọn mở phiếu chi phí điền sẵn; lựa chọn khác của dòng tiền ra mở "bỏ qua có lý do" (hệ thống chưa quản lý loại đó)
MAX_LINES = 30
UNCLEAR_DAYS = 90
STATE = {"asked": "Chờ trả lời", "answered": "Đã trả lời — chờ nhận", "accepted": "Đã nhận"}
PROOF_TYPES = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".heic": "image/heic", ".webp": "image/webp"}
PROOF_MAX = 10 * 1024 * 1024
MAX_PROOFS = 10


def _web(path: str) -> str:
    from barista.api import web

    return web.app_url(path)


# ── Hỏi dòng sao kê chưa rõ ──

async def _unclear(ctx: Ctx, only: set[UUID] | None = None) -> list[dict[str, Any]]:
    """Dòng còn "chưa rõ" trong ``UNCLEAR_DAYS`` ngày: tiền RA chưa ghép lệnh chi nào (cùng phép ghép của màn Tiền ra) và tiền VÀO đã vào sổ mà chưa phân
    bổ hết. Dòng đang được hỏi (chưa nhận trả lời) không lặp lại. Một nơi cho ô chọn lẫn lệnh hỏi."""
    from barista.modules.acct.bank import _out_state

    t = today()
    since = t - timedelta(days=UNCLEAR_DAYS)
    out, _, pairs = await _out_state(ctx, since, t)
    ins = await ctx.all(f"""SELECT * FROM acct.bank_lines WHERE direction = 'in' AND status = 'open' AND accepted_at IS NOT NULL AND {LINE_LEFT} > 0
                            AND received_on >= %s ORDER BY received_on, id""", (since,))
    busy = {r["bank_line_id"] for r in await ctx.all("SELECT bank_line_id FROM acct.line_questions WHERE status <> 'accepted'")}
    rows = [ln for ln in out if ln["status"] == "open" and ln["id"] not in pairs] + list(ins)
    return [ln for ln in rows if ln["id"] not in busy and (only is None or ln["id"] in only)]


def _prompt(ln: dict[str, Any], account_no: str) -> str:
    out = ln["direction"] == "out"
    parts = [f"{ln['received_on']:%d/%m/%Y}", f"{'chi ra' if out else 'nhận vào'} {dong(int(ln['amount_vnd']))}"]
    if memo := " ".join((ln["memo"] or "").split())[:120]:
        parts.append(f"nội dung “{memo}”")
    if who := (ln["payer"] or "").strip()[:80]:
        parts.append(f"{'bên nhận' if out else 'bên chuyển'} {who}")
    if len(account_no) >= 4:
        parts.append(f"tài khoản …{account_no[-4:]}")   # 4 số cuối: đủ nhận ra, không lộ số tài khoản của công ty
    return " · ".join(parts) + " — khoản này là gì?"


@m.query("unclear_line_options", resource="acct", title="Dòng sao kê chưa rõ", min_scope="all")
async def unclear_line_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return ui.options([{"value": str(ln["id"]),
                        "label": f"{ln['received_on']:%d/%m} · {'ra' if ln['direction'] == 'out' else 'vào'} {dong(int(ln['amount_vnd']))}"
                                 + (f" · {' '.join((ln['memo'] or '').split())[:60]}" if (ln["memo"] or "").strip() else "")}
                       for ln in await _unclear(ctx)])


class AskLines(Input):
    line_ids: list[str] = field("Các dòng cần hỏi", [], kind="multiselect", options_query="acct.unclear_line_options",
                                help="Tiền ra chưa có lệnh chi, tiền vào chưa phân bổ — máy soạn sẵn câu hỏi cho từng dòng")
    line_id: UUID | None = field("Dòng", None, hidden=True)
    recipient: str = field("Gửi ai", "", max_length=200, example="Anh Minh — chủ doanh nghiệp", help="In trên trang link")
    days: int = field("Link dùng được (ngày)", 7, ge=1, le=30)


@m.command("ask_about_lines", resource="acct", title="Hỏi về các dòng sao kê chưa rõ (link)", shows=("asks.request", "once_link"), subject=(QUESTIONS, "set_id"),
           purpose="Tiền ra / tiền vào trên sao kê chưa biết là khoản gì — gửi một link (dán vào Zalo) để người biết chuyện bấm chọn và chụp hoá đơn.",
           reversible="Đóng yêu cầu ở Yêu cầu gửi bên ngoài (link mất hiệu lực ngay); chưa có gì ghi sổ")
async def ask_about_lines(ctx: Ctx, inp: AskLines) -> dict[str, Any]:
    """Một bộ câu hỏi + một link một lần. Kế toán không gõ câu hỏi: mỗi dòng thành một thẻ (chọn một + ảnh), mã của dòng nằm ở ``ref`` để câu trả lời về
    đúng dòng."""
    if not ctx.p.has_scope("acct", "all") or ctx.p.user_id is None:
        raise Denied("Cần quyền Giao dịch cả công ty")
    try:
        picked: list[UUID] = [UUID(x) for x in inp.line_ids] + ([inp.line_id] if inp.line_id else [])
        want = list(dict.fromkeys(picked))
    except ValueError as e:
        raise Invalid("Mã dòng sao kê không hợp lệ") from e
    if not want:
        raise Invalid("Chọn ít nhất một dòng")
    if len(want) > MAX_LINES:
        raise Invalid(f"Tối đa {MAX_LINES} dòng một lần hỏi")
    rows = await _unclear(ctx, set(want))
    if missing := len(want) - len(rows):
        raise Invalid(f"{missing} dòng không còn “chưa rõ” (đã có lệnh chi, đã phân bổ, hoặc đang được hỏi) — mở lại danh sách để chọn")
    rows.sort(key=lambda r: (r["received_on"], str(r["id"])))
    numbers = {r["id"]: r["account_no"] for r in await ctx.all("SELECT id, account_no FROM acct.bank_accounts WHERE id = ANY(%s)",
                                                                 ([r["bank_account_id"] for r in rows if r["bank_account_id"]],))}
    set_id = uuid4()
    title = f"{len(rows)} khoản trên sao kê cần anh/chị cho biết"
    items = [{"kind": "choice_file", "prompt": _prompt(r, numbers.get(r["bank_account_id"]) or ""),
              "options": list(OUT_CHOICES if r["direction"] == "out" else IN_CHOICES), "ref": f"bank_line:{r['id']}"} for r in rows]
    got = await ctx.call_system("asks.open", subject_kind=QUESTIONS, subject_id=set_id, subject_title=f"Hỏi {len(rows)} dòng sao kê ({today():%d/%m/%Y})",
                                title=title, recipient=inp.recipient, days=inp.days, items=items,
                                note="Mỗi khoản anh/chị bấm chọn đúng loại; có hoá đơn / uỷ nhiệm chi thì chụp gửi kèm. Kế toán xem rồi mới hạch toán.")
    for r in rows:
        await ctx.exec("INSERT INTO acct.line_questions (set_id, bank_line_id, request_id, prompt) VALUES (%s, %s, %s, %s)",
                       (set_id, r["id"], got["request_id"], _prompt(r, numbers.get(r["bank_account_id"]) or "")))
    return {"set_id": set_id, "request_id": got["request_id"], "once_link": got["once_link"],
            "summary": f"Đã soạn {len(rows)} câu hỏi — copy tin nhắn kèm link gửi qua Zalo"}


@m.on("asks.item_answered")
async def line_answered(ctx: Ctx, event: Event) -> None:
    """Người ngoài bấm chọn / gửi ảnh cho một dòng ⇒ chép về đúng dòng (``ref = bank_line:<id>``). Chỉ ghi câu trả lời — không sổ, không trạng thái dòng."""
    e = event.payload
    ref = str(e.get("ref") or "")
    if e.get("subject_kind") != QUESTIONS or not ref.startswith("bank_line:"):
        return
    doc = e.get("document_id")
    await ctx.exec("""UPDATE acct.line_questions SET seq = %(seq)s, choice = CASE WHEN %(ans)s <> '' THEN %(ans)s ELSE choice END,
                          document_ids = CASE WHEN %(doc)s::uuid IS NULL THEN document_ids ELSE array_append(document_ids, %(doc)s::uuid) END,
                          status = 'answered', answered_at = coalesce(answered_at, now())
                      WHERE request_id = %(r)s AND bank_line_id = %(l)s AND status <> 'accepted'""",
                   {"seq": e.get("seq"), "ans": str(e.get("answer") or ""), "doc": str(doc) if doc else None, "r": UUID(str(e["request_id"])),
                    "l": UUID(ref.split(":", 1)[1])})


class AnswersIn(Input):
    set_id: UUID | None = field("Bộ câu hỏi", None, hidden=True)
    status: str = field("Tình trạng", "open", options={"open": "Chưa nhận", "": "Tất cả", **STATE})


@m.query("line_answers", resource="acct", title="Câu hỏi về dòng sao kê", min_scope="all")
async def line_answers(ctx: Ctx, inp: AnswersIn) -> dict[str, Any]:
    """Mỗi dòng sao kê đã hỏi: người ngoài trả lời gì, có ảnh không, kế toán nhận chưa. Nhận xong, nút của dòng mở đúng lệnh cho lựa chọn đó (người bấm)."""
    rows = await ctx.all(
        """SELECT q.id, q.set_id, q.request_id, q.bank_line_id AS line_id, q.prompt, q.choice, q.status, q.answered_at, cardinality(q.document_ids) AS files,
                  l.direction, l.received_on AS line_on, l.amount_vnd, l.memo, l.payer, l.bank_ref, l.status AS line_status, b.code AS account_code,
                  u.name AS asked_by
           FROM acct.line_questions q JOIN acct.bank_lines l ON l.id = q.bank_line_id LEFT JOIN acct.bank_accounts b ON b.id = l.bank_account_id
           LEFT JOIN core.users u ON u.id = q.created_by
           WHERE (%(set)s::uuid IS NULL OR q.set_id = %(set)s::uuid)
             AND (%(s)s = '' OR (%(s)s = 'open' AND q.status <> 'accepted') OR q.status = %(s)s)
           ORDER BY (q.status = 'answered') DESC, q.created_at DESC, l.received_on LIMIT 500""", {"set": inp.set_id, "s": inp.status})
    still = {ln["id"] for ln in await _unclear(ctx)} | {r["line_id"] for r in rows if r["status"] != "accepted"}
    for r in rows:
        r["side"] = "Tiền ra" if r["direction"] == "out" else "Tiền vào"
        r["request_id"] = str(r["request_id"])
        # việc tiếp theo SAU KHI nhận (lệnh đề xuất, người bấm): dòng ra vẫn chưa rõ ⇒ phiếu chi phí (trả NCC) hoặc bỏ qua có lý do (loại hệ thống chưa quản lý)
        r["next"] = ("" if r["status"] != "accepted" or r["direction"] != "out" or r["line_status"] != "open" or r["line_id"] not in still
                     else "expense" if r["choice"] == EXPENSE else "ignore")
        r["reason"] = f"Người được hỏi trả lời: {r['choice'] or 'gửi ảnh, chưa chọn'}"
    waiting = sum(r["status"] == "answered" for r in rows)
    return ui.table(rows, [
        ui.col("status", "", "badge", labels=STATE, tones={"asked": "orange", "answered": "blue", "accepted": "green"}),
        ui.col("line_on", "Ngày", "date"), ui.col("side", "Chiều"), ui.col("amount_vnd", "Số tiền", "money"), ui.col("memo", "Nội dung", width=240),
        ui.col("choice", "Trả lời"), ui.col("files", "Ảnh / tệp", "number"), ui.col("asked_by", "Người hỏi"),
    ], title="Câu hỏi về dòng sao kê", limit=500,
        kpis=[ui.kpi("Chờ nhận", waiting, tone="blue" if waiting else None), ui.kpi("Chờ trả lời", sum(r["status"] == "asked" for r in rows))],
        empty="Chưa hỏi dòng nào — ở Sao kê › Tiền ra, bấm “Hỏi về các dòng chưa rõ”",
        note="Câu trả lời là giải trình của người ngoài: chưa có bút toán nào được ghi. Nhận rồi mới mở lệnh — phiếu chi phí điền sẵn hoặc bỏ qua có lý do.")


class AnswerRef(Input):
    question_id: UUID = field("Câu hỏi", hidden=True)
    set_id: UUID = field("Bộ câu hỏi", hidden=True)


@m.command("accept_line_answer", resource="acct", title="Nhận câu trả lời về dòng sao kê", agent="deny", subject=(QUESTIONS, "set_id"),
           purpose="Đã xem lựa chọn và ảnh người ngoài gửi cho dòng sao kê — nhận làm căn cứ để mở lệnh tiếp theo.", irreversible=True,
           effect="Câu trả lời thành căn cứ và mục ở yêu cầu gửi bên ngoài cũng thành “đã nhận”; không bỏ nhận được. Chưa có bút toán nào được ghi.")
async def accept_line_answer(ctx: Ctx, inp: AnswerRef) -> dict[str, Any]:
    """Kế toán đã xem câu trả lời (và ảnh) — từ đây mới là căn cứ. Đánh dấu nhận cả mục ở yêu cầu gửi bên ngoài (một nguồn trạng thái). Không ghi sổ."""
    q = await ctx.one("""UPDATE acct.line_questions SET status = 'accepted', decided_by = core.me(), decided_at = now()
                         WHERE id = %s AND set_id = %s AND status = 'answered' RETURNING request_id, seq, choice""", (inp.question_id, inp.set_id))
    if q is None:
        raise NotFound("Không thấy câu trả lời đang chờ nhận")
    if q["seq"] is not None:
        await ctx.call("asks.accept_items", request_id=q["request_id"], seqs=[q["seq"]], note="Kế toán nhận trả lời về dòng sao kê")
    return {"question_id": inp.question_id, "summary": f"Đã nhận: {q['choice'] or 'ảnh / tệp gửi kèm'} — mở lệnh tiếp theo trên dòng"}


@m.subject(QUESTIONS, "Câu hỏi dòng sao kê", view="acct.line_answers")
async def subject_line_questions(ctx: Ctx, inp: SubjectRef) -> dict[str, Any]:
    """Bộ câu hỏi về dòng sao kê như một HỒ SƠ — yêu cầu gửi bên ngoài bám vào đây. Ai thấy các dòng (RLS) thì thấy hồ sơ."""
    rows = await ctx.all("SELECT status, created_by, created_at FROM acct.line_questions WHERE set_id = %s", (inp.subject_id,))
    if not rows:
        raise NotFound("Không thấy bộ câu hỏi")
    return {"title": f"Hỏi {len(rows)} dòng sao kê ({rows[0]['created_at']:%d/%m/%Y})", "owner_id": rows[0]["created_by"], "team_id": None,
            "state": "done" if all(r["status"] == "accepted" for r in rows) else "active",
            "open": {"query": "acct.line_answers", "input": {"set_id": str(inp.subject_id), "status": ""}}}


# ── Link thu tiền một khoản phải thu ──

class ShareIn(Input):
    code: str = field("Khoản phải thu", options_query="acct.receivable_options", example="TT4K7Q2M")
    days: int = field("Link dùng được (ngày)", 14, ge=1, le=60)


@m.command("share_pay_link", resource="acct", title="Gửi link thu tiền (VietQR)", agent="deny", shows=("acct.pay_link", "once_link"),
           purpose="Gửi người phải trả một link mở trong Zalo: thấy đúng khoản, số còn phải thu, mã QR quét bằng app ngân hàng.",
           reversible="Thu hồi link ở thẻ link thu tiền; tạo link mới thì link cũ mất hiệu lực")
async def share_pay_link(ctx: Ctx, inp: ShareIn) -> dict[str, Any]:
    """Link chỉ trả MỘT lần (không lưu). Khoản không dựng được mã (thiếu tài khoản nhận, mã khoản trùng khi viết liền…) ⇒ nói rõ, không gửi link hỏng."""
    from barista.modules.acct import vietqr
    from barista.modules.acct.receivables import _qr, _rest

    r, to, _, why = await _qr(ctx, inp.code)
    if to is None or _rest(r) <= 0 or (why and _rest(r) <= vietqr.FAST_MAX_VND):
        raise Invalid(why or "Khoản này không còn số phải thu")
    token = await links.issue(ctx, PAY, r["id"], days=inp.days)
    return {"receivable_id": r["id"], "once_link": f"{r['id']}:{token}", "summary": f"Link thu {r['code']} — copy tin nhắn gửi qua Zalo"}


class PayLinkView(Input):
    once_link: str = field("Khoản phải thu", hidden=True, max_length=200)   # "<id>" hoặc "<id>:<mã link>" ngay sau khi tạo (mã kiểm lại, không tin app)


@m.query("pay_link", resource="acct", title="Link thu tiền")
async def pay_link(ctx: Ctx, inp: PayLinkView) -> dict[str, Any]:
    rid_s, _, token = inp.once_link.partition(":")
    try:
        rid = UUID(rid_s)
    except ValueError as e:
        raise NotFound("Không thấy khoản phải thu") from e
    r = await ctx.one("SELECT id, code, label, party, amount_vnd, paid_vnd, status, due_on FROM acct.receivables WHERE id = %s", (rid,))
    if r is None:
        raise NotFound("Không thấy khoản phải thu (hoặc bạn không có quyền xem)")
    rest = 0 if r["status"] in ("paid", "void") else int(r["amount_vnd"]) - int(r["paid_vnd"])
    blocks: list[dict[str, Any]] = [ui.b_kpis([ui.kpi("Còn phải thu", rest, "money", tone="green" if not rest else None), ui.kpi("Hạn", r["due_on"], "date")])]
    if token and await links.matches(ctx, PAY, rid, token):
        hello = f"Kính gửi {r['party']}," if r["party"] else "Chào anh/chị,"
        blocks.append(ui.b_callout("accent", "Link thu tiền — copy gửi qua Zalo / email", "Link chỉ hiện lần này (hệ thống không lưu). Mất ⇒ gửi link mới.",
                                   draft=f"{hello} {await ctx.company()} gửi link thanh toán {r['label']}: còn {dong(rest)}, hạn {r['due_on']:%d/%m/%Y}. "
                                         f"Anh/chị mở link để quét mã chuyển khoản (không cần đăng nhập): {_web(f'/c/{token}')}"))
    for proof in await ctx.all("SELECT file_id, filename, uploaded_at FROM acct.pay_proofs WHERE receivable_id = %s ORDER BY uploaded_at DESC LIMIT 3", (rid,)):
        blocks.append(ui.b_image(await files.signed_url(ctx, proof["file_id"], 300, inline=True),
                                 caption=f"Người trả gửi {proof['uploaded_at']:%d/%m/%Y %H:%M} · {proof['filename']} — căn cứ phụ, tiền về xem ở Đối soát"))
    blocks.append(ui.b_callout("muted", "Quét mã chưa phải tiền về",
                               "Tiền được ghi nhận khi dòng sao kê ngân hàng khớp mã khoản ở Đối soát sao kê; ảnh người trả gửi chỉ để đối chiếu."))
    return ui.card(f"Link thu {r['code']}", blocks, subtitle=" · ".join(x for x in (r["label"], r["party"]) if x), icon="qrcode",
                   actions=[ui.act("acct.revoke_pay_link", "Thu hồi link", {"receivable_id": str(rid)}, "destructive")],
                   open=[{"title": "Mở mã QR nội bộ", "query": "acct.receivable_pay", "input": {"code": r["code"]}}])


class ReceivableRef(Input):
    receivable_id: UUID = field("Khoản phải thu", hidden=True)


@m.command("revoke_pay_link", resource="acct", title="Thu hồi link thu tiền", agent="deny",
           purpose="Gửi nhầm người hoặc khoản đã đổi — link cũ mất hiệu lực ngay.", reversible="Gửi link mới bất cứ lúc nào")
async def revoke_pay_link(ctx: Ctx, inp: ReceivableRef) -> dict[str, Any]:
    if await ctx.val("SELECT 1 FROM acct.receivables WHERE id = %s", (inp.receivable_id,)) is None:
        raise NotFound("Không thấy khoản phải thu")
    n = await links.revoke(ctx, PAY, inp.receivable_id)
    return {"receivable_id": inp.receivable_id, "summary": "Đã thu hồi link thu tiền" if n else "Khoản này không có link đang mở"}


# ── Người trả qua link (public="acct.pay"): chỉ đọc qua acct.link_pay() — phiên link không mở bảng nào của Tài chính ──

async def _link_pay(ctx: Ctx) -> dict[str, Any]:
    r = await ctx.one("SELECT * FROM acct.link_pay()")
    if r is None:
        raise NotFound("Link không còn hiệu lực — liên hệ bên gửi link để nhận link mới")
    return r


@m.query("link_view", resource="acct", title="Khoản cần thanh toán (người trả xem qua link)", public=PAY, agent="deny")
async def link_view(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Chỉ tên công ty, nội dung khoản, số CÒN phải thu lúc mở, hạn, tài khoản nhận của pháp nhân và mã QR — cùng luật dựng mã với thẻ nội bộ."""
    from barista.modules.acct import vietqr

    r = await _link_pay(ctx)
    rest = 0 if r["status"] in ("paid", "void") else int(r["amount_vnd"]) - int(r["paid_vnd"])
    has_to = bool(r["account_no"]) and (r["on_papers"] or r["accounts"] == 1)
    memo = vietqr.memo_of(r["code"])
    bin_ = vietqr.bank_bin(r["bank"]) if has_to else None
    ok_qr = bool(rest and has_to and bin_ and memo and re.fullmatch(r"\d{1,19}", r["account_no"] or "") and rest <= vietqr.FAST_MAX_VND)
    qr = base64.b64encode(vietqr.png(vietqr.payload(str(bin_), r["account_no"], rest, memo))).decode() if ok_qr else ""
    proofs = int(await ctx.val("SELECT count(*) FROM acct.pay_proofs WHERE receivable_id = %s", (r["receivable_id"],)) or 0)
    return {"kind": "pay", "company": await ctx.company(), "title": r["label"], "code": r["code"], "amount_left": rest,
            "due_on": r["due_on"].isoformat() if isinstance(r["due_on"], date) else None, "open": rest > 0,
            "bank": {"bank": r["bank"], "account_no": r["account_no"], "holder": r["holder"]} if has_to and rest else None,
            "memo": memo or r["code"], "qr_png_b64": qr, "proofs": proofs, "upload_id": str(r["receivable_id"])}


class ProofUpload(Input):
    item_id: UUID
    filename: str = field("Tên file", max_length=200)
    data_b64: str = field("Nội dung", audit=False)


@m.command("link_upload", resource="acct", title="Người trả gửi ảnh chuyển khoản qua link", public=PAY, agent="deny")
async def link_upload(ctx: Ctx, inp: ProofUpload) -> dict[str, Any]:
    r = await _link_pay(ctx)
    if inp.item_id != r["receivable_id"]:
        raise NotFound("Không thấy khoản này")
    return await ctx.call_system("acct.take_pay_proof", receivable_id=r["receivable_id"], filename=inp.filename, data_b64=inp.data_b64)


class TakeProof(Input):
    receivable_id: UUID
    filename: str = field("Tên file", max_length=200)
    data_b64: str = field("Nội dung", audit=False)


@m.command("take_pay_proof", resource="acct", title="Giữ ảnh chuyển khoản người trả gửi qua link", internal=True, agent="deny", callers=("acct",),
           why="acct.link_upload (người cầm link thu tiền của ĐÚNG khoản này — mã khoản lấy từ link, không từ người gửi; phiên link không ghi được bảng của Tài chính): "
               "giữ MỘT tệp ảnh / PDF ≤ 10 MB vào sổ tệp, ghi acct.pay_proofs cho khoản đó và báo người phụ trách khoản. Không ghi nhận tiền. Trả {filename}.")
async def take_pay_proof(ctx: Ctx, inp: TakeProof) -> dict[str, Any]:
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", inp.filename.strip())[:200] or "chuyen-khoan"
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if ext not in PROOF_TYPES:
        raise Invalid(f"Chỉ nhận ảnh hoặc PDF: {', '.join(sorted(PROOF_TYPES))}")
    if int(await ctx.val("SELECT count(*) FROM acct.pay_proofs WHERE receivable_id = %s", (inp.receivable_id,)) or 0) >= MAX_PROOFS:
        raise Conflict(f"Đã gửi đủ {MAX_PROOFS} ảnh cho khoản này — liên hệ bên gửi link")
    try:
        data = base64.b64decode(inp.data_b64, validate=True)
    except ValueError as e:
        raise Invalid("Tệp hỏng") from e
    stored = await files.put(ctx, data, name, PROOF_TYPES[ext], max_bytes=PROOF_MAX)
    await ctx.exec("INSERT INTO acct.pay_proofs (receivable_id, file_id, filename) VALUES (%s, %s, %s)", (inp.receivable_id, stored.id, name))
    r = await ctx.one("SELECT code, owner_id FROM acct.receivables WHERE id = %s", (inp.receivable_id,))
    if r and r["owner_id"]:
        await ctx.notify([r["owner_id"]], kind="acct", title=f"Người trả gửi ảnh chuyển khoản {r['code']}", body=f"{name} — đối chiếu khi có dòng sao kê",
                         open={"query": "acct.pay_link", "input": {"once_link": str(inp.receivable_id)}})
    return {"filename": name}


# ── Màn ──

def _attn(o: Any) -> Line | None:
    if n := kpi(o, "Chờ nhận"):
        return line("warn", f"{num(n)} câu trả lời về dòng sao kê chờ nhận", "Xem lựa chọn + ảnh, nhận rồi mở lệnh tiếp theo",
                    "Người ngoài trả lời các dòng sao kê thế nào, dòng nào cần ghi phiếu chi phí?")
    return None


m.screens("transactions", (
    Screen("line_answers", "Câu hỏi dòng sao kê", "questionmark.bubble", "acct.line_answers", min_scope="all", tab_of="cash_moves", tab="Đã hỏi",
           about="Dòng sao kê chưa rõ đã gửi link hỏi người biết chuyện: họ chọn loại khoản và gửi ảnh; bạn nhận rồi mới ghi phiếu.",
           desk=Desk("do", say=_attn, menu=True, rank=120, doers_only=True),
           actions=(A("acct.ask_about_lines", "Hỏi về các dòng chưa rõ", style="primary"),),
           open=Open("asks.request", {"once_link": "request_id"}, "Yêu cầu gửi bên ngoài"),
           row_actions=(A("acct.accept_line_answer", "Nhận", bind={"question_id": "id", "set_id": "set_id"}, when={"status": ["answered"]}, style="primary"),
                        A("acct.record_expense", "Ghi phiếu chi phí", when={"next": ["expense"]},
                          prefill={"bill_on": "line_on", "amount_vnd": "amount_vnd", "memo": "memo", "supplier": "payer", "bank_ref": "bank_ref",
                                   "bank_account": "account_code"}),
                        A("acct.ignore_out_line", "Bỏ qua (có lý do)", bind={"line_id": "line_id"}, prefill={"note": "reason"}, when={"next": ["ignore"]}))),
), rank=46)
