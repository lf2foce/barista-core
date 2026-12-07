"""CHỨNG TỪ CHUYỂN KHOẢN của tiền RA (uỷ nhiệm chi — ADR 0280): kế toán THẢ ảnh / PDF uỷ nhiệm chi, máy đọc và GHÉP với lệnh chi, người xác nhận.

* Tải lên (``acct.upload_slip`` — nút nhận nhiều tệp ở màn Lệnh chi): bước chuẩn bị đọc chữ trên tệp (``docread``, mục đích ``invoice`` — bộ đọc + model là hồ
  sơ của công ty) rồi một lượt model trích số tiền / mã giao dịch / ngày / người nhận / số tài khoản. CODE đối chiếu: con số máy trích phải có nguyên văn trên
  chữ đã đọc, không thì ô đó "cần xem lại" và KHÔNG dùng để ghép. AI tắt / đọc không ra ⇒ chứng từ vẫn được giữ, người tự chọn lệnh chi.
* Ghép (``match`` — hàm thuần): lệnh chi đã chuyển có đúng mã giao dịch + số tiền ⇒ chứng từ gắn luôn (không còn gì để quyết). Còn lại: lệnh chi đang chờ
  có đúng số tiền; nhiều lệnh cùng số tiền thì phân biệt bằng tên người nhận / số tài khoản; vẫn không ra MỘT ⇒ để người chọn.
* Chứng từ KHÔNG ghi sổ và không tự xác nhận gì: sổ cái chỉ ghi khi người bấm "Đã chuyển khoản" (``acct.confirm_payout`` / ``confirm_remittance``). Lúc đó
  chứng từ đang ghép của lệnh chi được ĐỐI CHIẾU (``consume``): số tiền trên chứng từ khác lệnh chi, hoặc mã giao dịch người gõ khác mã trên chứng từ ⇒ dừng,
  nói rõ lệch ở đâu — rồi mới gắn chặt vào lệnh chi.
* Trang lệnh chi (``acct.payout_view`` — lệnh chi là hồ sơ ``acct.payout``): chứng từ bên trái, lệnh chi + nút xác nhận ĐIỀN SẴN mã giao dịch / ngày bên phải;
  nút mang căn cứ (0071) — lệnh chi hay chứng từ đổi giữa lúc xem và lúc bấm thì không chạy.
"""

import re
from datetime import date
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from barista.api import (
    Conflict,
    Ctx,
    Denied,
    Input,
    Invalid,
    NoInput,
    NotFound,
    Prep,
    SubjectRef,
    ai,
    basis_token,
    can_run,
    docread,
    entities,
    field,
    files,
    fold,
    ui,
)
from barista.modules.acct import m
from barista.modules.acct.common import _vnd

PAYOUT = "acct.payout"
SLIP_KINDS = "pdf,jpg,jpeg,png"
FILE_MAX = 20 * 1024 * 1024
MODEL: Any = None   # test tiêm model giả (đọc + trích); None = model của công ty theo hồ sơ
EXTRACT_MAX_CHARS = 12_000
OPEN = ("pending_transfer", "unknown")   # lệnh chi còn chờ xác nhận đã chuyển
STATUS = {"unmatched": "Chưa ghép lệnh chi", "matched": "Chờ xác nhận", "confirmed": "Đã kèm lệnh chi", "dropped": "Đã bỏ"}
TONES = {"unmatched": "orange", "matched": "blue", "confirmed": "green", "dropped": "gray"}
PAYOUT_STATUS = {"requested": "Chờ duyệt", "pending_transfer": "Chờ chuyển khoản", "transferred": "Đã chuyển", "cancelled": "Đã huỷ", "rejected": "Từ chối",
                 "unknown": "Cần tra soát"}
LABELS = {"amount_vnd": "Số tiền", "bank_ref": "Mã giao dịch", "transferred_on": "Ngày chuyển", "recipient_name": "Người nhận",
          "recipient_account": "Tài khoản nhận", "recipient_bank": "Ngân hàng nhận", "memo": "Nội dung chuyển khoản"}
INSTRUCTIONS = """Bạn đọc MỘT chứng từ chuyển khoản ngân hàng (uỷ nhiệm chi / biên lai chuyển tiền, tiếng Việt). Điền các ô theo đúng chữ trên chứng từ; ô nào
không thấy thì để trống — KHÔNG đoán.
- amount_vnd: số tiền chuyển, số nguyên đồng (bỏ dấu chấm / phẩy ngăn nghìn).
- bank_ref: mã giao dịch / số tham chiếu / số bút toán của ngân hàng cho lần chuyển này (chép nguyên, kể cả chữ).
- transferred_on: ngày giao dịch, dạng YYYY-MM-DD.
- recipient_name / recipient_account / recipient_bank: BÊN NHẬN (người thụ hưởng), số tài khoản nhận và ngân hàng nhận (chép nguyên tên in trên chứng từ,
  kể cả chi nhánh) — không phải bên chuyển.
- memo: nội dung chuyển khoản."""


class Read(BaseModel):
    amount_vnd: int | None = None
    bank_ref: str = ""
    transferred_on: str = ""
    recipient_name: str = ""
    recipient_account: str = ""
    recipient_bank: str = ""
    memo: str = ""


# ── Phần thuần: đối chiếu chữ, ghép lệnh chi ──

NUMBER = re.compile(r"(?<![\d.,])\d+(?:[.,]\d+)*(?![\d])")


def _digits(v: Any) -> str:
    return re.sub(r"\D", "", str(v or ""))


def _tight(v: Any) -> str:
    return re.sub(r"[^0-9a-z]", "", fold(str(v or "")))


def unverified(read: dict[str, Any], text: str) -> list[str]:
    """Ô máy trích mà KHÔNG thấy nguyên văn trên chữ đã đọc ⇒ "cần xem lại" (lỗi hay gặp nhất của model đọc chứng từ: chép sai một ký tự). Số tiền / số tài
    khoản so với từng CON SỐ đứng riêng; mã giao dịch so cả chuỗi (bỏ khoảng trắng, không phân biệt hoa thường)."""
    nums = {_digits(x.group(0)) for x in NUMBER.finditer(text)}
    out = []
    if read.get("amount_vnd") and _digits(read["amount_vnd"]) not in nums:
        out.append("amount_vnd")
    if read.get("recipient_account") and _digits(read["recipient_account"]) not in nums:
        out.append("recipient_account")
    for k in ("bank_ref", "recipient_name", "recipient_bank"):   # chữ: so cả chuỗi (bỏ dấu cách, không phân biệt hoa thường)
        if read.get(k) and _tight(read[k]) not in _tight(text):
            out.append(k)
    return out


def as_day(v: Any) -> date | None:
    try:
        return date.fromisoformat(str(v or "")[:10])
    except ValueError:
        return None


ACCOUNT_MIN = 6   # ngắn hơn (ngân hàng che số, chỉ in 4 số cuối) ⇒ không đủ để kết luận khớp hay lệch


def other_account(read: dict[str, Any], unsure: list[str], instruction: str) -> str:
    """MỘT quy tắc cho cả lúc ghép lẫn lúc xác nhận (rà Codex 06/12): chứng từ ghi rõ một số tài khoản nhận (ô đã đối chiếu được, đủ dài) mà tài khoản chụp
    trên lệnh chi KHÔNG chứa số đó ⇒ trả số trên chứng từ (tiền đã đi tài khoản khác). Lệnh chi không ghi số tài khoản nào đủ dài ⇒ không kết luận ("")."""
    account = _digits(read.get("recipient_account")) if "recipient_account" not in unsure else ""
    if len(account) < ACCOUNT_MIN or not re.search(rf"\d{{{ACCOUNT_MIN},}}", instruction or ""):
        return ""
    return "" if account in _digits(instruction) else account


def match(read: dict[str, Any], unsure: list[str], payouts: list[dict[str, Any]]) -> tuple[UUID, str] | None:
    """(lệnh chi, trạng thái chứng từ) hoặc None. ``payouts``: lệnh chi chưa huỷ có cùng số tiền — {id, status, bank_ref, name, instruction}. Chỉ dùng ô
    đã đối chiếu được với chữ (không trong ``unsure``)."""
    amount = read.get("amount_vnd") if "amount_vnd" not in unsure else None
    if not amount:
        return None
    ref = _tight(read.get("bank_ref")) if "bank_ref" not in unsure else ""
    if ref:
        done = [p for p in payouts if p["status"] == "transferred" and _tight(p["bank_ref"]) == ref
                and not other_account(read, unsure, p["instruction"])]   # chứng từ tới sau cũng qua cùng quy tắc tài khoản (rà Codex 06/12)
        if len(done) == 1:
            return done[0]["id"], "confirmed"   # đã xác nhận chuyển với đúng mã này ⇒ chứng từ chỉ là phần đính kèm
    waiting = [p for p in payouts if p["status"] in OPEN and not other_account(read, unsure, p["instruction"])]   # lệch tài khoản ⇒ không bao giờ tự ghép
    if len(waiting) > 1:
        name = _tight(read.get("recipient_name"))
        account = _digits(read.get("recipient_account")) if "recipient_account" not in unsure else ""
        narrowed = [p for p in waiting
                    if (name and len(name) >= 4 and (name in _tight(p["name"]) or (_tight(p["name"]) and _tight(p["name"]) in name)))
                    or (len(account) >= ACCOUNT_MIN and account in _digits(p["instruction"]))]
        waiting = narrowed if len(narrowed) == 1 else []
    return (waiting[0]["id"], "matched") if len(waiting) == 1 else None


# ── Tải lên: máy đọc ở bước chuẩn bị, lệnh giữ tệp + ghép ──

class Upload(Input):
    filename: str = field("Tên tệp", max_length=300)
    size: int = field("Cỡ (byte)", ge=1, le=FILE_MAX, hidden=True)
    sha256: str = field("Mã băm SHA-256", max_length=64, hidden=True, help="Của nội dung tệp gửi kèm — tệp không nằm trong đầu vào")


async def _read(prep: Prep, inp: Upload) -> dict[str, Any] | None:
    """Bước CHUẨN BỊ (ngoài giao dịch — ADR 0200), chỉ đọc: chữ trên tệp rồi một lượt model trích ô. Lệnh chạy lại (khoá chống lặp) không đọc lại."""
    data = bytes(prep.files.get("file") or b"")
    if not data:
        return None
    doc = await docread.read(prep.p, inp.filename, data, purpose="invoice", model=MODEL, module="acct")
    text = doc.text()
    if not text.strip():
        why = "; ".join(n.message for n in doc.notices) if doc.notices else "không có chữ"
        return {"source": "none", "read": {}, "unsure": [], "note": f"Chưa đọc được chữ trên tệp ({why}) — chọn lệnh chi bằng tay"}
    try:
        out = await ai.run(prep, text[:EXTRACT_MAX_CHARS], instructions=INSTRUCTIONS, output_type=Read, category="acct:transfer_slip", modules=["acct"],
                           model=MODEL)
    except Denied as e:
        return {"source": "none", "read": {}, "unsure": [], "note": f"Máy chưa trích được ô ({e}) — chọn lệnh chi bằng tay"}
    read = {k: v for k, v in out.model_dump().items() if v not in (None, "")}
    if read.get("transferred_on") and as_day(read["transferred_on"]) is None:
        read.pop("transferred_on")
    return {"source": "model", "read": read, "unsure": unverified(read, text), "note": "Máy đọc chứng từ — liếc ảnh rồi xác nhận"}


async def _candidates(ctx: Ctx, amount: int) -> list[dict[str, Any]]:
    return await ctx.all("""SELECT p.id, p.status, p.bank_ref, coalesce(u.name, p.recipient_name, '') AS name, coalesce(p.recipient_instruction, '') AS instruction
                            FROM acct.payouts p LEFT JOIN core.users u ON u.id = p.user_id
                            WHERE p.kind IN ('payout', 'remittance') AND p.amount_vnd = %s AND p.status IN ('pending_transfer', 'unknown', 'transferred')
                              AND NOT EXISTS (SELECT 1 FROM acct.transfer_slips s WHERE s.payout_id = p.id AND s.status = 'matched')""", (amount,))


@m.command("upload_slip", resource="acct", title="Tải uỷ nhiệm chi", agent="deny", upload=SLIP_KINDS, prepare=_read, prepare_writes=False,
           shows=("acct.slip", "slip_id"),
           purpose="Đưa ảnh / PDF uỷ nhiệm chi vào để máy đọc và ghép với lệnh chi đang chờ; kế toán chỉ còn liếc ảnh rồi bấm xác nhận.",
           reversible="Tải lên không ghi sổ, không xác nhận lệnh chi nào — nhầm tệp thì bấm Bỏ chứng từ")
async def upload_slip(ctx: Ctx, inp: Upload) -> dict[str, Any]:
    """MỘT chứng từ chuyển khoản ⇒ giữ tệp + các ô máy đọc + lệnh chi máy ghép được (nếu có đúng một). Cùng tệp tải lại ⇒ trỏ về chứng từ cũ."""
    data = bytes(ctx.files.get("file") or b"")
    if not data:
        raise Invalid("Thiếu tệp chứng từ")
    sha = inp.sha256.lower()

    async def existing() -> dict[str, Any] | None:
        old = await ctx.one("SELECT id, status FROM acct.transfer_slips WHERE sha256 = %s AND status <> 'dropped'", (sha,))
        return {"slip_id": str(old["id"]), "duplicate": True, "summary": f"{inp.filename} đã tải trước đó ({STATUS[old['status']].lower()})"} if old else None

    if got := await existing():
        return got
    got = ctx.prepared or {"source": "none", "read": {}, "unsure": [], "note": "Chưa đọc — chọn lệnh chi bằng tay"}
    read, unsure = got["read"], list(got["unsure"])
    hit = match(read, unsure, await _candidates(ctx, int(read["amount_vnd"]))) if read.get("amount_vnd") else None
    stored = await files.put(ctx, data, inp.filename, files.sniff(inp.filename, data), max_bytes=FILE_MAX)
    status = hit[1] if hit else "unmatched"
    sid = await ctx.val("""INSERT INTO acct.transfer_slips (file_id, filename, sha256, source, read, unsure, note, status, payout_id, decided_by, decided_at)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, CASE WHEN %s = 'confirmed' THEN core.me() END, CASE WHEN %s = 'confirmed' THEN now() END)
                           ON CONFLICT (tenant_id, sha256) WHERE status <> 'dropped' DO NOTHING RETURNING id""",
                        (stored.id, inp.filename[:300], sha, got["source"], Jsonb(read), unsure, got["note"][:500], status, hit[0] if hit else None,
                         status, status))
    if sid is None:   # lượt khác vừa tải CÙNG tệp ⇒ trỏ về chứng từ đó, bỏ bản tệp thừa
        await files.release(ctx, stored.id)
        if got2 := await existing():
            return got2
        raise Conflict("Tệp này vừa được tải ở lượt khác — tải lại")
    money = f" {_vnd(int(read['amount_vnd']))}" if read.get("amount_vnd") else ""
    if hit is None:
        tail = "chưa ghép được lệnh chi nào — mở chứng từ để chọn"
    else:
        p = await ctx.one("SELECT p.label FROM acct.payouts p WHERE p.kind IN ('payout', 'remittance') AND p.id = %s", (hit[0],))
        about = (p or {}).get("label") or ""
        tail = f"đã kèm lệnh chi {about} (đã chuyển từ trước)" if hit[1] == "confirmed" else f"ghép với lệnh chi {about} — chờ xác nhận đã chuyển"
    return {"slip_id": str(sid), "payout_id": str(hit[0]) if hit else None, "duplicate": False, "summary": f"Đã nhận uỷ nhiệm chi{money}: {tail}"}


# ── Ghép tay / bỏ chứng từ ──

class SlipRef(Input):
    slip_id: UUID = field("Chứng từ", hidden=True)


class SlipAmount(Input):
    slip_id: UUID | None = field("Chứng từ", None, hidden=True)


@m.query("slip_payout_options", resource="acct", title="Lệnh chi đang chờ để ghép chứng từ", min_scope="all")
async def slip_payout_options(ctx: Ctx, inp: SlipAmount) -> list[dict[str, Any]]:
    """Lệnh chi đang chờ xác nhận, chưa có chứng từ chờ — lệnh ĐÚNG số tiền trên chứng từ đứng đầu (đánh dấu gợi ý)."""
    amount = None
    if inp.slip_id:
        s = await ctx.one("SELECT read, unsure FROM acct.transfer_slips WHERE id = %s", (inp.slip_id,))
        if s and "amount_vnd" not in (s["unsure"] or []):
            amount = (s["read"] or {}).get("amount_vnd")
    rows = await ctx.all("""SELECT p.id, p.label, p.amount_vnd, coalesce(u.name, p.recipient_name, '') AS name FROM acct.payouts p
                            LEFT JOIN core.users u ON u.id = p.user_id
                            WHERE p.kind IN ('payout', 'remittance') AND p.status IN ('pending_transfer', 'unknown')
                              AND NOT EXISTS (SELECT 1 FROM acct.transfer_slips s WHERE s.payout_id = p.id AND s.status = 'matched')
                            ORDER BY (p.amount_vnd = %s) DESC NULLS LAST, p.created_at LIMIT 300""", (amount,))
    return [{"value": str(r["id"]), "label": f"{r['name']} — {_vnd(r['amount_vnd'])} · {r['label']}", **({"suggested": True} if amount and r["amount_vnd"] == amount else {})}
            for r in rows]


class MatchSlip(SlipRef):
    payout_id: UUID = field("Lệnh chi", options_query="acct.slip_payout_options", options_with=("slip_id",))


async def _slip(ctx: Ctx, slip_id: UUID, *, lock: bool = False) -> dict[str, Any]:
    s = await ctx.one("SELECT * FROM acct.transfer_slips WHERE id = %s" + (" FOR UPDATE" if lock else ""), (slip_id,))
    if s is None:
        raise NotFound("Không thấy chứng từ này")
    return s


@m.command("match_slip", resource="acct", title="Ghép chứng từ với lệnh chi", agent="propose", subject=(PAYOUT, "payout_id"), shows=("acct.slip", "slip_id"),
           purpose="Chứng từ máy chưa ghép được (nhiều lệnh cùng số tiền, ảnh mờ) — người chỉ đúng lệnh chi nó thuộc về.",
           reversible="Ghép nhầm thì ghép lại với lệnh chi khác trước khi xác nhận đã chuyển; ghép không ghi sổ")
async def match_slip(ctx: Ctx, inp: MatchSlip) -> dict[str, Any]:
    s = await _slip(ctx, inp.slip_id, lock=True)
    if s["status"] not in ("unmatched", "matched"):
        raise Invalid(f"Chứng từ {STATUS[s['status']].lower()} — không ghép lại được")
    p = await ctx.one("""SELECT p.id, p.status, p.label, p.amount_vnd, p.recipient_instruction FROM acct.payouts p
                         WHERE p.kind IN ('payout', 'remittance') AND p.id = %s FOR UPDATE""", (inp.payout_id,))
    if p is None:
        raise NotFound("Không thấy lệnh chi")
    if other := other_account(s["read"] or {}, s["unsure"] or [], p["recipient_instruction"]):
        raise Invalid(f"Chứng từ chuyển vào tài khoản {other}, lệnh chi ghi “{p['recipient_instruction']}” — không phải lệnh chi này")
    if p["status"] not in OPEN:
        raise Invalid(f"Lệnh chi đang “{PAYOUT_STATUS[p['status']]}” — chỉ ghép chứng từ với lệnh đang chờ chuyển khoản")
    if await ctx.val("SELECT 1 FROM acct.transfer_slips WHERE payout_id = %s AND status = 'matched' AND id <> %s", (p["id"], s["id"])):
        raise Invalid("Lệnh chi này đã có một chứng từ đang chờ xác nhận — bỏ chứng từ kia trước nếu nó sai")
    await ctx.exec("UPDATE acct.transfer_slips SET status = 'matched', payout_id = %s WHERE id = %s", (p["id"], s["id"]))
    return {"slip_id": str(s["id"]), "payout_id": str(p["id"]), "summary": f"Đã ghép chứng từ với lệnh chi {p['label']} ({_vnd(p['amount_vnd'])})"}


@m.command("drop_slip", resource="acct", title="Bỏ chứng từ", agent="deny",
           purpose="Tệp tải nhầm (không phải uỷ nhiệm chi, hoặc của khoản không thuộc hệ thống).",
           reversible="Chứng từ chưa xác nhận bỏ được và tải lại bất cứ lúc nào; chứng từ đã kèm lệnh chi đã chuyển thì không bỏ")
async def drop_slip(ctx: Ctx, inp: SlipRef) -> dict[str, Any]:
    s = await _slip(ctx, inp.slip_id, lock=True)
    if s["status"] == "dropped":
        return {"slip_id": str(s["id"]), "summary": "Chứng từ đã bỏ"}
    if s["status"] == "confirmed":
        raise Invalid("Chứng từ đã kèm một lệnh chi đã chuyển — là bằng chứng của lần chuyển đó, không bỏ")
    await ctx.exec("UPDATE acct.transfer_slips SET status = 'dropped', payout_id = NULL, decided_by = %s, decided_at = now() WHERE id = %s",
                   (ctx.p.user_id, s["id"]))
    return {"slip_id": str(s["id"]), "summary": f"Đã bỏ chứng từ {s['filename']}"}


# ── Lúc xác nhận đã chuyển: đối chiếu chứng từ đang ghép rồi gắn chặt ──

async def consume(ctx: Ctx, payout: dict[str, Any], bank_ref: str) -> None:
    """Gọi từ lệnh xác nhận đã chuyển (dòng lệnh chi đã khoá), TRƯỚC khi ghi sổ: chứng từ đang ghép của lệnh chi phải khớp — số tiền trên chứng từ (ô đã đối
    chiếu được) khác lệnh chi, tài khoản nhận trên chứng từ khác tài khoản chụp trên lệnh chi, hoặc mã giao dịch người gõ khác mã trên chứng từ ⇒ dừng.
    Khớp ⇒ chứng từ thành bằng chứng của lần chuyển này."""
    s = await ctx.one("SELECT * FROM acct.transfer_slips WHERE payout_id = %s AND status = 'matched' FOR UPDATE", (payout["id"],))
    if s is None:
        return
    read, unsure = s["read"] or {}, s["unsure"] or []
    amount = read.get("amount_vnd") if "amount_vnd" not in unsure else None
    if amount and int(amount) != payout["amount_vnd"]:
        raise Invalid(f"Chứng từ {s['filename']} ghi {_vnd(int(amount))}, lệnh chi là {_vnd(payout['amount_vnd'])} — ghép lại đúng lệnh chi hoặc bỏ chứng từ")
    if other := other_account(read, unsure, payout["recipient_instruction"]):
        raise Invalid(f"Chứng từ {s['filename']} chuyển vào tài khoản {other}, lệnh chi ghi “{payout['recipient_instruction']}” — tiền đã đi tài khoản khác: "
                      "ghép lại đúng lệnh chi hoặc bỏ chứng từ")
    ref = read.get("bank_ref") if "bank_ref" not in unsure else ""
    if ref and _tight(ref) != _tight(bank_ref):
        raise Invalid(f"Mã giao dịch nhập “{bank_ref}” khác mã trên chứng từ “{ref}” — xem lại ảnh; chứng từ sai thì bỏ chứng từ rồi xác nhận")
    await ctx.exec("UPDATE acct.transfer_slips SET status = 'confirmed', decided_by = %s, decided_at = now() WHERE id = %s", (ctx.p.user_id, s["id"]))
    # NHẬP LIỆU TỐI THIỂU (ADR 0225, anh Anh 06/12): người nhận chưa có tài khoản ⇒ tài khoản trên UNC vừa được người xác nhận chuyển thành tài khoản nhận
    # của họ — không ai phải gõ. Chỉ khi cả ba ô đọc chắc; đã có tài khoản khác thì KHÔNG ghi đè (đổi tài khoản là việc của người).
    sure = {k: str(read.get(k) or "").strip() for k in ("recipient_account", "recipient_bank", "recipient_name") if k not in unsure}
    if payout.get("kind") == "payout" and payout.get("party_id") and len(_digits(sure.get("recipient_account"))) >= ACCOUNT_MIN \
            and sure.get("recipient_bank") and sure.get("recipient_name"):
        await ctx.call_system("parties.learn_bank_account", party_id=payout["party_id"], account_no=_digits(sure["recipient_account"]),
                              bank=sure["recipient_bank"], holder=sure["recipient_name"])


async def payout_basis(ctx: Ctx, payout_id: UUID) -> dict[str, str]:
    """Căn cứ của lệnh xác nhận đã chuyển (0071): người nhận + số tiền + trạng thái lệnh chi và chứng từ đang ghép — đổi giữa lúc xem và lúc bấm ⇒ xem lại."""
    p = await ctx.one("""SELECT p.amount_vnd, p.status, coalesce(u.name, p.recipient_name, '') AS name FROM acct.payouts p
                         LEFT JOIN core.users u ON u.id = p.user_id WHERE p.kind IN ('payout', 'remittance') AND p.id = %s""", (payout_id,))
    if p is None:
        return {}
    s = await ctx.one("SELECT filename, read FROM acct.transfer_slips WHERE payout_id = %s AND status = 'matched'", (payout_id,))
    slip = f"{s['filename']} · {(s['read'] or {}).get('bank_ref', '')} · {(s['read'] or {}).get('amount_vnd', '')}" if s else "chưa có"
    return {"Lệnh chi": f"{p['name']} · {_vnd(p['amount_vnd'])} · {PAYOUT_STATUS[p['status']]}", "Chứng từ chuyển khoản": slip}


# ── Trang: chứng từ / lệnh chi ──

def _read_items(s: dict[str, Any], skip: set[str] | None = None) -> list[dict[str, Any]]:
    read, unsure, skip = s["read"] or {}, set(s["unsure"] or []), skip or set()
    out = []
    for key, label in LABELS.items():
        v = read.get(key)
        if v in (None, "") or key in skip:
            continue
        text = _vnd(int(v)) if key == "amount_vnd" else f"{d:%d/%m/%Y}" if key == "transferred_on" and (d := as_day(v)) else str(v)
        out.append({"title": text, "subtitle": label, "badge": "Cần xem lại" if key in unsure else "", "tone": "warn" if key in unsure else "ok"})
    return out


async def _image(ctx: Ctx, s: dict[str, Any] | None) -> dict[str, Any]:
    if s is None:
        return ui.b_image("", note="Chưa có uỷ nhiệm chi — tải ở nút Tải uỷ nhiệm chi của màn Lệnh chi, máy tự ghép theo số tiền")
    return ui.b_image(await files.signed_url(ctx, s["file_id"], 60, inline=True), caption=s["filename"])


async def _payout_row(ctx: Ctx, payout_id: UUID) -> dict[str, Any]:
    p = await ctx.one("""SELECT p.*, coalesce(u.name, p.recipient_name, '') AS name FROM acct.payouts p LEFT JOIN core.users u ON u.id = p.user_id
                         WHERE p.kind IN ('payout', 'remittance') AND p.id = %s""", (payout_id,))
    if p is None:
        raise NotFound("Không thấy lệnh chi")
    return p


async def _confirm_action(ctx: Ctx, p: dict[str, Any], s: dict[str, Any] | None) -> dict[str, Any]:
    """Nút "Đã chuyển khoản" của lệnh chi: mã giao dịch / ngày ĐIỀN SẴN từ chứng từ (chỉ ô đã đối chiếu được), người vẫn thấy và sửa; mang căn cứ."""
    read, unsure = (s["read"] or {}, s["unsure"] or []) if s else ({}, [])
    values = {k: read[k] for k in ("bank_ref", "transferred_on") if read.get(k) and k not in unsure}
    command, key = ("acct.confirm_payout", "payout_id") if p["kind"] == "payout" else ("acct.confirm_remittance", "remittance_id")
    return ui.act(command, "Đã chuyển khoản", {key: str(p["id"])}, "primary", values=values,
                  basis=basis_token(await payout_basis(ctx, p["id"])))


def _same(p: dict[str, Any], s: dict[str, Any] | None) -> set[str]:
    """Ô chứng từ TRÙNG với lệnh chi (ô đã đối chiếu được với chữ) — trang chỉ hiện MỘT lần, đánh dấu "khớp chứng từ" trên dòng lệnh chi (rà UI 07/12: số tiền,
    người nhận lặp ba chỗ trên cùng trang)."""
    if s is None:
        return set()
    read, unsure = s["read"] or {}, set(s["unsure"] or [])
    sure = {k: v for k, v in read.items() if v not in (None, "") and k not in unsure}
    out = set()
    if sure.get("amount_vnd") and int(sure["amount_vnd"]) == p["amount_vnd"]:
        out.add("amount_vnd")
    name, payee = _tight(sure.get("recipient_name")), _tight(p["name"])
    if len(name) >= 4 and payee and (name in payee or payee in name):
        out.add("recipient_name")
    if len(_digits(sure.get("recipient_account"))) >= ACCOUNT_MIN and _digits(sure["recipient_account"]) in _digits(p["recipient_instruction"]):
        out |= {"recipient_account", "recipient_bank"}   # tài khoản khớp ⇒ ngân hàng đã nằm trong dòng tài khoản nhận của lệnh chi
    return out


def _payout_actions(ctx: Ctx, p: dict[str, Any]) -> list[dict[str, Any]]:
    """Thao tác phụ của lệnh chi đang chờ (tra soát, huỷ) — trên TRANG lệnh chi (bấm một dòng là tới), không xếp thành hàng nút trên danh sách."""
    if p["kind"] != "payout" or p["status"] not in OPEN:
        return []
    acts = [ui.act("acct.mark_payout_unknown", "Cần tra soát", {"payout_id": str(p["id"])})] if p["status"] == "pending_transfer" else []
    acts.append(ui.act("acct.cancel_payout", "Huỷ lệnh", {"payout_id": str(p["id"])}, "destructive"))
    return [a for a in acts if can_run(ctx.p, a["command"])]


async def _payout_blocks(ctx: Ctx, p: dict[str, Any], s: dict[str, Any] | None) -> list[dict[str, Any]]:
    right: list[dict[str, Any]] = []
    same = _same(p, s)
    if (p["status"] in OPEN and p["kind"] == "payout") or p["status"] == "pending_transfer":
        warn = []
        if s and (amount := (s["read"] or {}).get("amount_vnd")) and "amount_vnd" not in (s["unsure"] or []) and int(amount) != p["amount_vnd"]:
            warn.append(f"Chứng từ ghi {_vnd(int(amount))}, lệnh chi là {_vnd(p['amount_vnd'])}")
        title = "Chứng từ khớp lệnh chi — liếc ảnh rồi xác nhận" if s and not warn and not s["unsure"] else \
            "Chứng từ đã ghép — so với ảnh rồi xác nhận" if s else "Chờ chuyển khoản — chưa có uỷ nhiệm chi"
        # nút chỉ vẽ cho người bấm được (kế toán); người nhận tiền mở lệnh chi của CHÍNH mình vẫn xem được tình trạng + chứng từ
        confirm = await _confirm_action(ctx, p, s)
        actions = [confirm] if can_run(ctx.p, confirm["command"]) else []
        if s and can_run(ctx.p, "acct.drop_slip"):
            actions.append(ui.act("acct.drop_slip", "Bỏ chứng từ", {"slip_id": str(s["id"])}, "destructive"))
        if s is None:
            hint = "Có ảnh uỷ nhiệm chi thì thả vào nút Tải uỷ nhiệm chi — máy điền sẵn mã giao dịch và ngày."
        elif s["unsure"]:
            hint = "Có ô máy đọc chưa chắc (đánh dấu “Cần xem lại”) — so với ảnh trước khi xác nhận."
        else:
            hint = "" if s["source"] == "model" else s["note"]   # máy không đọc được: nói lý do; đọc được và chắc: tiêu đề đã đủ
        right.append(ui.b_callout("orange" if warn or (s and s["unsure"]) else "blue", title, hint, facts=warn, actions=actions))
    else:
        done = f"{PAYOUT_STATUS[p['status']]}" + (f" ngày {p['transferred_on']:%d/%m/%Y}, mã {p['bank_ref']}" if p["status"] == "transferred" else "")
        right.append(ui.b_callout("green" if p["status"] == "transferred" else "muted", done, p["status_note"] or ""))

    def line(title: str, label: str, key: str = "") -> dict[str, Any]:
        return {"title": title, "subtitle": label, "badge": "Khớp chứng từ", "tone": "ok"} if key in same else {"title": title, "subtitle": label}

    payer = (await entities.names(ctx)).get(str(p["entity_id"]), {}).get("name") or ""
    right.append(ui.b_list([line(p["name"], "Người nhận", "recipient_name"), line(_vnd(p["amount_vnd"]), "Số tiền", "amount_vnd"),
                            {"title": p["label"], "subtitle": "Chi cho"}, *([{"title": payer, "subtitle": "Pháp nhân chi"}] if payer else []),
                            *([line(p["recipient_instruction"], "Tài khoản nhận (ghi lúc lập lệnh)", "recipient_account")] if p["recipient_instruction"] else
                              [{"title": "Chưa có tài khoản nhận", "subtitle": "Ghi ở hồ sơ người nhận (nút “Ghi tài khoản nhận” trên Phải trả)", "tone": "warn"}]
                              if p["kind"] == "payout" else [])],
                           "Lệnh chi"))
    if s and (items := _read_items(s, same)):
        right.append(ui.b_list(items, "Thêm trên chứng từ"))
    return [ui.b_split([await _image(ctx, s)], right, ratio="1:1")]


class PayoutRef(Input):
    payout_id: UUID = field("Lệnh chi", hidden=True)


@m.query("payout_view", resource="acct", title="Lệnh chi")
async def payout_view(ctx: Ctx, inp: PayoutRef) -> dict[str, Any]:
    """Một lệnh chi (cả chi nội bộ lẫn chi trả thu hộ) với chứng từ chuyển khoản của nó: đang ghép chờ xác nhận, hoặc đã kèm sau khi chuyển."""
    p = await _payout_row(ctx, inp.payout_id)
    s = await ctx.one("""SELECT * FROM acct.transfer_slips WHERE payout_id = %s AND status IN ('matched', 'confirmed')
                         ORDER BY (status = 'matched') DESC, uploaded_at DESC LIMIT 1""", (p["id"],))
    return ui.card(f"{p['name']} — {_vnd(p['amount_vnd'])}", await _payout_blocks(ctx, p, s), subtitle=f"{p['label']} · {PAYOUT_STATUS[p['status']]}",
                   actions=_payout_actions(ctx, p))


@m.query("slip", resource="acct", title="Uỷ nhiệm chi")
async def slip(ctx: Ctx, inp: SlipRef) -> dict[str, Any]:
    """Một chứng từ đã tải: đã ghép ⇒ đúng trang lệnh chi của nó; chưa ghép ⇒ ảnh + ô máy đọc + nút chọn lệnh chi."""
    s = await _slip(ctx, inp.slip_id)
    if s["payout_id"]:
        p = await _payout_row(ctx, s["payout_id"])
        return ui.card(f"{p['name']} — {_vnd(p['amount_vnd'])}", await _payout_blocks(ctx, p, s), subtitle=f"{p['label']} · {PAYOUT_STATUS[p['status']]}",
                       actions=_payout_actions(ctx, p))
    right = [ui.b_callout("muted" if s["status"] == "dropped" else "orange", STATUS[s["status"]], s["note"], actions=[] if s["status"] == "dropped" else [
        ui.act("acct.match_slip", "Chọn lệnh chi", {"slip_id": str(s["id"])}, "primary"),
        ui.act("acct.drop_slip", "Bỏ chứng từ", {"slip_id": str(s["id"])}, "destructive")])]
    right.append(ui.b_list(_read_items(s) or [{"title": "Máy chưa đọc được ô nào", "subtitle": "Chọn lệnh chi bằng tay"}], "Trên chứng từ"))
    return ui.card(s["filename"], [ui.b_split([await _image(ctx, s)], right, ratio="1:1")], subtitle="Uỷ nhiệm chi")


@m.query("slips", resource="acct", title="Uỷ nhiệm chi đã tải", min_scope="all")
async def slips(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Mỗi dòng nói KHOẢN CHI (số tiền · người nhận · mã giao dịch) — tên tệp ảnh (IMG_9022.png) không cho ai biết gì, để cuối. Người nhận: của lệnh chi đã ghép,
    chưa ghép thì tên máy đọc trên chứng từ."""
    rows = await ctx.all("""SELECT s.id, s.filename, s.status, s.uploaded_at, (s.read->>'amount_vnd')::bigint AS amount_vnd, s.read->>'bank_ref' AS bank_ref,
                                   coalesce(pu.name, p.recipient_name, s.read->>'recipient_name', '') AS payee, p.label
                            FROM acct.transfer_slips s LEFT JOIN acct.payouts p ON p.id = s.payout_id AND p.kind IN ('payout', 'remittance')
                            LEFT JOIN core.users pu ON pu.id = p.user_id
                            WHERE s.status <> 'dropped' ORDER BY (s.status = 'unmatched') DESC, (s.status = 'matched') DESC, s.uploaded_at DESC LIMIT 1000""")
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("unmatched", "matched")}
    return ui.table(rows, [
        ui.col("status", "Trạng thái", "badge", labels=STATUS, tones=TONES), ui.col("amount_vnd", "Số tiền", "money"), ui.col("payee", "Người nhận"),
        ui.col("bank_ref", "Mã giao dịch"), ui.col("label", "Chi cho", width=220), ui.col("uploaded_at", "Tải lúc", "datetime"), ui.col("filename", "Tệp", width=160),
    ], title="Uỷ nhiệm chi đã tải",
        kpis=[*([ui.kpi("Chưa ghép lệnh chi", counts["unmatched"], tone="orange")] if counts["unmatched"] else []),
              *([ui.kpi("Chờ xác nhận", counts["matched"])] if counts["matched"] else [])],   # số 0 thì ẩn
        empty="Chưa có uỷ nhiệm chi nào — thả ảnh / PDF chứng từ chuyển khoản vào nút Tải uỷ nhiệm chi, máy đọc và ghép với lệnh chi đang chờ")


class PayableIds(Input):
    payable_ids: list[UUID]


@m.query("payout_trail", resource="acct", title="Lệnh chi và chứng từ của nghĩa vụ", internal=True, agent="deny", family="settlement",
         why="Gói khai consumes(\"settlement\") dựng khối “đã chi cho ai, kèm chứng từ nào” trên hồ sơ nguồn của mình (vd hồ sơ giao dịch): chỉ các nghĩa vụ "
             "nguồn đã ghi (payable_id lưu trên quyết định mở của gói), chỉ của nguồn caller. Trả từng lệnh chi chưa huỷ chạm các nghĩa vụ đó: {payable_id, "
             "payout_id, amount_vnd (phần phân bổ cho nghĩa vụ), status, transferred_on, bank_ref, slip ('' | matched | confirmed)} — không bên nhận, không "
             "tài khoản ngân hàng, không chữ trên chứng từ.")
async def payout_trail(ctx: Ctx, inp: PayableIds) -> list[dict[str, Any]]:
    return await ctx.all(
        """SELECT a.payable_id, x.id AS payout_id, a.amount_vnd, x.status, x.transferred_on, x.bank_ref,
                  coalesce((SELECT s.status FROM acct.transfer_slips s WHERE s.payout_id = x.id AND s.status IN ('matched', 'confirmed')
                            ORDER BY (s.status = 'confirmed') DESC LIMIT 1), '') AS slip
           FROM acct.payout_allocations a JOIN acct.payouts x ON x.id = a.payout_id AND x.kind = 'payout' JOIN acct.payables p ON p.id = a.payable_id
           WHERE a.payable_id = ANY(%s) AND split_part(p.source, '.', 1) = %s AND x.status <> 'cancelled' ORDER BY x.created_at, x.id""",
        (inp.payable_ids, ctx.caller or ctx.module))


@m.subject(PAYOUT, "Lệnh chi", view="acct.payout_view")
async def subject_payout(ctx: Ctx, inp: SubjectRef) -> dict[str, Any]:
    """Lệnh chi như một HỒ SƠ (ADR 0270): lệnh trên lệnh chi (xác nhận, tra soát, huỷ, ghép chứng từ) mang khoá của nó trên nhật ký / đề xuất. Gọi bằng quyền
    người hỏi — không thấy dòng lệnh chi (RLS) ⇒ NotFound."""
    p = await _payout_row(ctx, inp.subject_id)
    return {"title": f"Lệnh chi {p['name']} — {_vnd(p['amount_vnd'])}", "owner_id": p["user_id"], "team_id": None,
            "state": "active" if p["status"] in ("requested", *OPEN) else "done",
            "open": {"query": "acct.payout_view", "input": {"payout_id": str(p["id"])}}}

