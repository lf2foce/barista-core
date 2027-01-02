"""PHIẾU KẾ TOÁN và TÀI KHOẢN RIÊNG của công ty: chỗ kế toán ghi phần mà nghiệp vụ của Barista không tự ghi (tài sản cố định, khấu hao, vay, vốn góp,
hàng tồn kho, phân bổ…), và là cửa nhập cả sổ Nhật ký chung của phần mềm cũ (Excel) để lập sổ sách, báo cáo ngay trên Barista.

MỘT TÀI KHOẢN — MỘT NƠI GHI. Phiếu kế toán chỉ ghi vào tài khoản riêng ``own:<số hiệu>``; tài khoản nghiệp vụ (``cash:bank``, ``receivable:…``,
``payable:…``) vẫn chỉ do nghiệp vụ của nó ghi. Số hiệu tài sản / nợ phải trả mà nghiệp vụ đang ghi (vd tiền gửi ngân hàng 1121 khi công ty đối soát
sao kê trên Barista) ⇒ từ chối, vì hai nơi cùng ghi một số dư thì không nơi nào đúng. Doanh thu, chi phí, vốn không có sổ phụ ⇒ ghi thêm được.

KHÔNG BẢNG MỚI. Số hiệu nằm trong chính mã tài khoản (``own:211``; theo đối tượng: ``own:131-<mã bên>``) ⇒ không cần dòng ở bảng Ánh xạ; loại tài khoản
suy từ chữ số đầu; phiếu là bút toán của sổ cái (nguồn ``acct.voucher``, số chứng từ ở ``source_ref``). Số dư đầu kỳ của tài khoản riêng đi qua lô đầu kỳ
sẵn có (``acct.add_opening_line`` — có tổng kiểm và khoá kỳ).

KẾT CHUYỂN: sổ cái Barista không ghi bút toán 911, cũng không chuyển lợi nhuận 4212 sang 4211 đầu năm (báo cáo tự làm khi lập). Tệp Nhật ký chung có
các dòng đó ⇒ bỏ qua và nói rõ. Chỉ khi 4212 có số dư thật (nhập ở số dư đầu kỳ) thì bút toán chuyển mới được ghi.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from datetime import date
from typing import Any
from uuid import UUID, uuid4

from barista.api import Action as A
from barista.api import Conflict, Ctx, Day, Input, Invalid, Money, NotFound, Open, Screen, SubjectRef, entities, field, today, ui
from barista.kernel import ledger
from barista.modules.acct import ACCOUNTING, m
from barista.modules.acct.common import _misa_account, debtor, locked_message, own_code, own_number

SOURCE, REVERSAL = "acct.voucher", "acct.voucher_reversal"   # SOURCE cũng là loại hồ sơ của phiếu
CLOSING = "911"
RETAINED = ("4211", "4212")   # lợi nhuận chưa phân phối các năm trước · năm nay
KIND = {"1": "asset", "2": "asset", "3": "liability", "4": "equity", "5": "revenue", "7": "revenue", "6": "expense", "8": "expense"}
BY_PARTY = ("131", "136", "138", "141", "331", "336", "338", "341", "344")   # số hiệu cần chi tiết theo đối tượng khi đọc từ sổ cũ


def kind_of(number: str) -> str:
    """Hàm thuần: loại tài khoản theo chữ số đầu của số hiệu; ngoài hệ thống tài khoản ghi kép (0…, 911) ⇒ ``Invalid``."""
    if not re.fullmatch(r"[0-9]{3,8}", number):
        raise Invalid(f"Số hiệu tài khoản “{number}” không đúng dạng: 3 đến 8 chữ số, ví dụ 211 hoặc 6421")
    if (kind := KIND.get(number[0])) is None:
        raise Invalid(f"Tài khoản {number} không ghi ở đây" + (": kết chuyển 911 do báo cáo tự tính khi lập" if number == CLOSING else ""))
    return kind


async def _self_carried(ctx: Ctx, debit: str, credit: str, amount: int, on: date, entity: UUID) -> str:
    """Bút toán mà báo cáo đã tự làm khi lập (ghi thêm là tính hai lần) ⇒ lý do; không phải ⇒ ``""``."""
    if CLOSING in (debit[:3], credit[:3]):
        return "Kết chuyển 911 do báo cáo tự tính khi lập"
    if (debit[:4], credit[:4]) in (RETAINED, RETAINED[::-1]):
        held = -sum(int(a["balance"]) for a in await ledger.balances_on(ctx, on, entity) if (own_number(a["code"]) or "").startswith(RETAINED[1]))
        if (held if debit.startswith(RETAINED[1]) else -held) < amount:
            return "Chuyển lợi nhuận năm trước sang 4211 do báo cáo tự tính khi lập"
    return ""


async def open_account(ctx: Ctx, number: str, party_id: UUID | None, party: str) -> str:
    """Tài khoản riêng của số hiệu (và đối tượng): kiểm một nơi ghi, tạo ở sổ cái nếu chưa có, trả mã tài khoản."""
    kind = kind_of(number)
    if kind in ("asset", "liability"):
        mapping = await ctx.all("SELECT ledger_prefix, misa_account FROM acct.account_map")
        for a in await ledger.used_accounts(ctx, ("asset", "liability")):
            theirs = _misa_account(a["code"], mapping)
            if own_number(a["code"]) is None and theirs != "????" and (theirs.startswith(number) or number.startswith(theirs)):
                raise Invalid(f"Tài khoản {number} đang do nghiệp vụ của Barista ghi ({a['name']}, số hiệu {theirs}). Ghi bằng nghiệp vụ đó, "
                              "hoặc dùng tài khoản chi tiết khác")
    pid, name = await debtor(ctx, party_id, party)
    code = own_code(number, pid)
    await ledger.ensure_account(ctx, code, name or f"Tài khoản {number}", kind)
    return code


# ── Đọc sổ Nhật ký chung của phần mềm khác ──

def _plain(value: Any) -> str:
    text = unicodedata.normalize("NFD", str(value or "").replace("đ", "d").replace("Đ", "D").lower())
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).replace("/", " ").replace(".", " ").split())


_HEADS = {   # tên cột hay gặp ở sổ Nhật ký chung / sổ chi tiết xuất từ phần mềm kế toán (đã bỏ dấu)
    "posted_on": ("ngay hach toan", "ngay ghi so", "ngay thang ghi so", "ngay chung tu", "ngay"),
    "doc_no": ("so chung tu", "so ct", "so hieu", "chung tu"),
    "memo": ("dien giai", "noi dung", "dien giai chung"),
    "account": ("tai khoan", "tk", "so hieu tk", "so hieu tai khoan"),
    "contra": ("tk doi ung", "tai khoan doi ung", "tkdu", "tk du"),
    "debit_amount": ("phat sinh no", "so tien no", "no", "ps no"),
    "credit_amount": ("phat sinh co", "so tien co", "co", "ps co"),
    "debit": ("tk no", "tai khoan no"),
    "credit": ("tk co", "tai khoan co"),
    "amount": ("so tien", "thanh tien", "so tien vnd"),
    "party": ("ten doi tuong", "doi tuong", "ten khach hang", "ten nha cung cap"),
}


def _columns(row: Iterable[Any]) -> dict[str, int]:
    heads = [_plain(c) for c in row]
    out: dict[str, int] = {}
    for key, names in _HEADS.items():
        for name in names:
            if name in heads and heads.index(name) not in out.values():
                out[key] = heads.index(name)
                break
    return out


def _vnd(value: Any) -> int:
    if value is None or value == "":
        return 0
    if isinstance(value, int | float):
        return round(value)
    digits = re.sub(r"[^\d-]", "", str(value).split(",")[0] if re.search(r",\d{1,2}$", str(value)) else str(value))
    return int(digits) if digits not in ("", "-") else 0


def journal_rows(grid: list[list[Any]]) -> list[dict[str, Any]]:
    """Hàm thuần: lưới ô của sổ Nhật ký chung ⇒ dòng phiếu kế toán theo nhãn ô của ``acct.post_voucher``. Nhận hai kiểu bảng: mỗi dòng một cặp
    (TK Nợ, TK Có, Số tiền), hoặc mỗi dòng một tài khoản kèm TK đối ứng và hai cột phát sinh. Kiểu sau ghi mỗi cặp hai lần, nên chỉ lấy dòng có phát sinh
    Nợ. Dòng cộng, dòng trống bị bỏ. Không nhận ra tiêu đề ⇒ ``[]`` (đường nhập chung lo). Dòng giống hệt nhau được đánh số lần, để hai bút toán thật
    trùng nội dung không bị coi là nhập lại."""
    heads = [(i, _columns(row)) for i, row in enumerate(grid[:15])]
    found = next(((i, c) for i, c in heads if "posted_on" in c and ({"debit", "credit", "amount"} <= c.keys()
                                                                     or {"account", "contra", "debit_amount"} <= c.keys())), None)
    if found is None:
        return []
    head, c = found
    pair = {"debit", "credit", "amount"} <= c.keys()
    out: list[dict[str, Any]] = []
    seen: Counter[tuple[Any, ...]] = Counter()
    for line, row in enumerate(grid[head + 1:], head + 2):
        def cell(key: str, row: list[Any] = row) -> Any:
            i = c.get(key, -1)
            return row[i] if 0 <= i < len(row) else None

        amount = _vnd(cell("amount" if pair else "debit_amount"))
        debit, credit = (re.sub(r"\D", "", str(cell(k) or "")) for k in (("debit", "credit") if pair else ("account", "contra")))
        if not amount or not debit or not credit or not cell("posted_on"):
            continue
        party = str(cell("party") or "").strip()
        values = (cell("posted_on"), str(cell("doc_no") or "").strip(), str(cell("memo") or "").strip(), debit, credit, amount, party)
        seen[values] += 1
        out.append({"_line": line, "Ngày hạch toán": values[0], "Số chứng từ": values[1], "Diễn giải": values[2] or values[1] or "Bút toán",
                    "TK Nợ": debit, "TK Có": credit, "Số tiền": amount,
                    "Đối tượng Nợ": party if debit.startswith(BY_PARTY) else "", "Đối tượng Có": party if credit.startswith(BY_PARTY) else "",
                    "Lần thứ": seen[values]})
    return out


async def _read_journal(ctx: Ctx, grid: list[list[Any]]) -> list[dict[str, Any]]:
    return journal_rows(grid)


# ── Phiếu ──

class Voucher(Input):
    posted_on: Day = field("Ngày hạch toán", example="31/12/2026", aliases=("Ngày ghi sổ", "Ngày"))
    doc_no: str = field("Số chứng từ", "", max_length=60, example="PKT-0012", aliases=("Số CT",))
    memo: str = field("Diễn giải", max_length=300, example="Trích khấu hao tài sản cố định tháng 12")
    debit: str = field("TK Nợ", max_length=8, example="6424", aliases=("Tài khoản Nợ",))
    credit: str = field("TK Có", max_length=8, example="2141", aliases=("Tài khoản Có",))
    amount_vnd: Money = field("Số tiền", example="12.500.000")
    debit_party: str = field("Đối tượng Nợ", "", max_length=300, help="Khách hàng, nhà cung cấp, nhân viên của tài khoản Nợ", group="Thêm chi tiết")
    credit_party: str = field("Đối tượng Có", "", max_length=300, help="Khách hàng, nhà cung cấp, nhân viên của tài khoản Có", group="Thêm chi tiết")
    entity_code: str = field("Pháp nhân", "", options_query="admin.entity_options", placeholder="Pháp nhân mặc định", group="Thêm chi tiết")
    nth: int = field("Lần thứ", 1, group="Thêm chi tiết", help="Chỉ khi ghi hai bút toán thật giống hệt nhau: bút toán sau ghi 2")


@m.command("post_voucher", resource="acct", action="manage", title="Ghi phiếu kế toán", importable=True, agent="propose", import_rows=_read_journal,
           subject=(SOURCE, "journal_id"),
           purpose="Ghi một bút toán mà nghiệp vụ của Barista không tự ghi (khấu hao, phân bổ, vay, vốn góp, tài sản), hoặc nhập cả sổ Nhật ký chung từ Excel.",
           reversible="Đảo phiếu ở màn Phiếu kế toán (kỳ đã khoá: bút toán đảo ghi vào kỳ đang mở)")
async def post_voucher(ctx: Ctx, inp: Voucher) -> dict[str, Any]:
    """Một cặp Nợ / Có vào tài khoản riêng của công ty theo số hiệu (211, 3411, 6424…). Không ghi vào tiền, phải thu, phải trả mà nghiệp vụ Barista đang
    ghi. Phiếu nhiều dòng: mỗi cặp một dòng, cùng số chứng từ."""
    debit, credit = inp.debit.strip(), inp.credit.strip()
    if inp.amount_vnd <= 0:
        raise Invalid("Số tiền phải lớn hơn 0; ghi giảm thì đổi bên Nợ và Có")
    if inp.posted_on > today():
        raise Invalid(f"Ngày hạch toán {inp.posted_on:%d/%m/%Y} sau hôm nay")
    eid = await entities.resolve(ctx, inp.entity_code)
    if why := await _self_carried(ctx, debit, credit, inp.amount_vnd, inp.posted_on, eid):
        if not ctx.from_file:
            raise Invalid(f"{why}, không cần ghi phiếu")
        return {"created": False, "skipped": f"{why}, không ghi vào sổ", "review": {"verdict": "skip", "note": why, "tag": "Bỏ qua"}}
    if msg := await locked_message(ctx, eid, inp.posted_on):
        raise Invalid(msg)
    d, c = await open_account(ctx, debit, None, inp.debit_party), await open_account(ctx, credit, None, inp.credit_party)
    if d == c:
        raise Invalid("Tài khoản Nợ và Có của phiếu trùng nhau")
    vid = uuid4()
    got = await ledger.post(ctx, key=f"{SOURCE}:{vid}", memo=inp.memo.strip(), source=SOURCE, ref=inp.doc_no.strip() or str(vid)[:8].upper(),
                            lines=[(d, inp.amount_vnd), (c, -inp.amount_vnd)], on=inp.posted_on, entity=eid)
    return {"journal_id": got.journal_id, "created": True, "summary": f"Đã ghi Nợ {debit} / Có {credit}"}


class ReverseVoucher(Input):
    journal_id: UUID = field("Phiếu")
    reason: str = field("Lý do đảo", max_length=300, example="Ghi nhầm tài khoản")
    on: Day | None = field("Ngày hạch toán", None, placeholder="Hôm nay")


@m.command("reverse_voucher", resource="acct", action="manage", title="Đảo phiếu kế toán", agent="deny", subject=(SOURCE, "journal_id"))
async def reverse_voucher(ctx: Ctx, inp: ReverseVoucher) -> dict[str, Any]:
    """Ghi bút toán đảo của một phiếu kế toán (mỗi phiếu đảo một lần). Phiếu gốc giữ nguyên trên sổ."""
    voucher = await ledger.journal_of(ctx, inp.journal_id, SOURCE)
    if voucher is None:
        raise NotFound("Không thấy phiếu kế toán này")
    if not inp.reason.strip():
        raise Invalid("Cần lý do đảo phiếu")
    got = await ledger.reverse(ctx, original_key=voucher["key"], key=f"{REVERSAL}:{inp.journal_id}", memo=f"Đảo phiếu: {inp.reason.strip()}"[:300], source=REVERSAL, on=inp.on)
    if got is None or not got.created:
        raise Conflict("Phiếu này đã được đảo trước đó")
    return {"journal_id": got.journal_id, "summary": "Đã ghi bút toán đảo"}


@m.subject(SOURCE, "Phiếu kế toán")
async def subject_voucher(ctx: Ctx, inp: SubjectRef) -> dict[str, Any]:
    """Phiếu kế toán như một HỒ SƠ (ADR 0270): lệnh ghi và đảo mang khoá của phiếu gốc trên nhật ký. Không thấy sổ cả công ty (RLS) ⇒ NotFound."""
    v = await ledger.journal_of(ctx, inp.subject_id, SOURCE)
    if v is None:
        raise NotFound("Không thấy phiếu kế toán này")
    return {"title": f"Phiếu {v['source_ref']}: {v['memo']}", "owner_id": v["created_by"], "team_id": None, "state": "done" if v["reversed"] else "active",
            "open": {"query": "acct.entry", "input": {"journal_id": str(v["id"])}}}


class VoucherFilter(Input):
    since: Day | None = field("Từ ngày", None, primary=True, placeholder="Đầu năm", span="from")
    until: Day | None = field("Đến ngày", None, primary=True, placeholder="Hôm nay", span="to")


@m.query("vouchers", resource="acct", title="Phiếu kế toán", min_scope="all")
async def vouchers(ctx: Ctx, inp: VoucherFilter) -> dict[str, Any]:
    until = inp.until or today()
    since = inp.since or date(until.year, 1, 1)
    ents = await entities.names(ctx)
    rows = [{"id": str(r["id"]), "posted_on": r["posted_on"], "doc_no": r["source_ref"], "memo": r["memo"], "debit": own_number(r["debit"]) or r["debit"],
             "credit": own_number(r["credit"]) or r["credit"], "amount_vnd": int(r["amount_vnd"]), "entity": ents.get(str(r["entity_id"]), {}).get("code", ""),
             "party": " · ".join(n for c, n in ((r["debit"], r["debit_name"]), (r["credit"], r["credit_name"])) if "-" in c),
             "state": "reversal" if r["source"] == REVERSAL else "reversed" if r["reversed"] else "posted"}
            for r in await ledger.pairs_of(ctx, (SOURCE, REVERSAL), since, until)]
    return ui.table(rows, [
        ui.col("posted_on", "Ngày", "date"), ui.col("doc_no", "Số chứng từ"), ui.col("memo", "Diễn giải", width=320), ui.col("debit", "TK Nợ"),
        ui.col("credit", "TK Có"), ui.col("amount_vnd", "Số tiền", "money"), ui.col("party", "Đối tượng", width=200), ui.col("entity", "Pháp nhân"),
        ui.col("state", "", "badge", labels={"posted": "Đã ghi", "reversed": "Đã đảo", "reversal": "Bút toán đảo"},
               tones={"posted": "green", "reversed": "gray", "reversal": "orange"}),
    ], title="Phiếu kế toán", empty="Chưa có phiếu kế toán nào. Ghi từng phiếu, hoặc nhập cả sổ Nhật ký chung từ Excel.")


m.screens(ACCOUNTING, (
    Screen("vouchers", "Phiếu kế toán", "square.and.pencil", "acct.vouchers", min_scope="all", tab_of="balances", tab="Phiếu kế toán",
           about="Bút toán kế toán tự ghi: khấu hao, phân bổ, vay, vốn góp, tài sản. Nhập được cả sổ Nhật ký chung từ Excel.",
           actions=(A("acct.post_voucher", "Ghi phiếu", style="primary"),), open=Open("acct.entry", {"journal_id": "id"}, "Bút toán"), row_click="open",
           row_actions=(A("acct.reverse_voucher", "Đảo phiếu", bind={"journal_id": "id"}, when={"state": ["posted"]}, style="destructive"),)),
), rank=15)
