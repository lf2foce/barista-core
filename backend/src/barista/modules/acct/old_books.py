"""SO VỚI PHẦN MỀM CŨ — kế toán thả bảng cân đối tài khoản của phần mềm đang dùng, Barista so từng tài khoản với sổ của mình tại cùng ngày. CHỈ SO: không bút
toán nào sinh ra từ đây; sai thì sửa ở nguồn (số dư đầu kỳ, khớp số hiệu tài khoản, chứng từ).

Cách so (hàm thuần ``compare``):
* So ở tài khoản CẤP 1 (3 chữ số). Hai bên mở chi tiết khác nhau (1121 / 11211) nhưng tổng cấp 1 phải bằng nhau. Tệp có cả dòng cha lẫn dòng con thì chỉ lấy dòng
  cha, không cộng hai lần.
* Số dư ghi có dấu, dương = dư Nợ. Tài khoản hai bên (131, 331) so bằng số ròng.
* Doanh thu, chi phí (loại 5 đến 9) gộp vào 421: phần mềm cũ thường đã kết chuyển cuối kỳ, sổ Barista thì chưa ⇒ lãi luỹ kế của hai bên vẫn phải bằng nhau.
* Tài khoản của Barista chưa có số hiệu kế toán đứng riêng một dòng, không giấu vào chỗ khác.
"""

import re
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from barista.api import Action as A
from barista.api import Ctx, Day, Input, Invalid, Money, Screen, dong, entities, field, today, ui
from barista.kernel import ledger
from barista.kernel.registry import ImportTable
from barista.modules.acct import ACCOUNTING, m
from barista.modules.acct.common import _misa_account

MAX_ROWS = 5000
NO_NUMBER = "Chưa có số hiệu"
PROFIT = "421"
LEVEL1 = {
    "111": "Tiền mặt", "112": "Tiền gửi ngân hàng", "113": "Tiền đang chuyển", "121": "Chứng khoán kinh doanh", "128": "Đầu tư nắm giữ tới đáo hạn",
    "131": "Phải thu khách hàng", "133": "Thuế GTGT được khấu trừ", "136": "Phải thu nội bộ", "138": "Phải thu khác", "141": "Tạm ứng", "152": "Nguyên vật liệu",
    "153": "Công cụ, dụng cụ", "154": "Chi phí dở dang", "155": "Thành phẩm", "156": "Hàng hoá", "211": "Tài sản cố định hữu hình", "213": "Tài sản cố định vô hình",
    "214": "Hao mòn tài sản cố định", "242": "Chi phí trả trước", "331": "Phải trả người bán", "333": "Thuế và các khoản phải nộp", "334": "Phải trả người lao động",
    "335": "Chi phí phải trả", "336": "Phải trả nội bộ", "338": "Phải trả, phải nộp khác", "341": "Vay và nợ thuê tài chính", "344": "Nhận ký quỹ, ký cược",
    "411": "Vốn chủ sở hữu", "421": "Lợi nhuận chưa phân phối (gồm doanh thu trừ chi phí)",
}


def last_month_end(t: date) -> date:
    """Cuối tháng gần nhất đã tới (hôm nay là ngày cuối tháng thì chính là hôm nay)."""
    return t if (t + timedelta(days=1)).day == 1 else t.replace(day=1) - timedelta(days=1)


def tops(accounts: list[str]) -> list[str]:
    """Hàm thuần: bỏ tài khoản con khi tệp đã có tài khoản cha (131 và 1311 ⇒ chỉ 131)."""
    have = set(accounts)
    return [a for a in accounts if not any(a[:n] in have for n in range(3, len(a)))]


def level1(number: str) -> str:
    return PROFIT if number[:1] in "56789" else number[:3]


def compare(old: list[dict[str, Any]], ours: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Hàm thuần: ``old`` = dòng bảng cũ ``{account, name, debit_vnd, credit_vnd}``; ``ours`` = số dư sổ ``{mapped, balance_vnd}`` (``mapped`` trống = chưa có số
    hiệu) ⇒ mỗi tài khoản cấp 1 một dòng ``{account, name, old_vnd, ours_vnd, diff_vnd, state}``, dòng lệch lên trước, lệch lớn trước."""
    a: dict[str, int] = {}
    b: dict[str, int] = {}
    names: dict[str, str] = {}
    top = set(tops([r["account"] for r in old]))
    for r in old:
        if r["account"] in top:
            k = level1(r["account"])
            a[k] = a.get(k, 0) + int(r["debit_vnd"]) - int(r["credit_vnd"])
            if r["account"] == k and r["name"]:
                names[k] = r["name"]
    for r in ours:
        k = level1(r["mapped"]) if r["mapped"] else NO_NUMBER
        b[k] = b.get(k, 0) + int(r["balance_vnd"])
    out = []
    for k in sorted(set(a) | set(b)):
        x, y = a.get(k, 0), b.get(k, 0)
        if not x and not y:
            continue
        state = "no_number" if k == NO_NUMBER else "same" if x == y else "only_old" if not y else "only_ours" if not x else "diff"
        out.append({"id": k, "account": "" if k == NO_NUMBER else k, "name": LEVEL1[PROFIT] if k == PROFIT else names.get(k) or LEVEL1.get(k) or ("Tài khoản của Barista chưa có số hiệu kế toán" if k == NO_NUMBER else ""),
                    "old_vnd": x, "ours_vnd": y, "diff_vnd": y - x, "state": state})
    return sorted(out, key=lambda r: (r["state"] == "same", -abs(r["diff_vnd"]), r["account"]))


STATE = {"same": "Khớp", "diff": "Lệch", "only_old": "Chỉ có ở phần mềm cũ", "only_ours": "Chỉ có ở Barista", "no_number": "Chưa có số hiệu"}
TONES = {"same": "green", "diff": "red", "only_old": "red", "only_ours": "red", "no_number": "orange"}


async def compared(ctx: Ctx, eid: UUID, on: date) -> list[dict[str, Any]]:
    """Kết quả so tại một ngày đã có bảng cũ — màn này và màn Sẵn sàng chạy thật cùng đọc."""
    old = await ctx.all("SELECT account, name, debit_vnd, credit_vnd FROM acct.old_balances WHERE entity_id = %s AND as_of = %s ORDER BY account", (eid, on))
    mapping = await ctx.all("SELECT ledger_prefix, misa_account FROM acct.account_map")
    ours = [{"mapped": "" if (n := _misa_account(r["code"], mapping)) == "????" else n, "balance_vnd": int(r["balance"])} for r in await ledger.balances_on(ctx, on, eid)]
    return compare(old, ours)


# ── Thả bảng cân đối ──

class OldBalanceRow(BaseModel):
    line: int = field("Dòng", 0, hidden=True)
    account: str = field("Số hiệu tài khoản", "", max_length=60, example="1121", aliases=("Số tài khoản", "Tài khoản", "Mã tài khoản", "Số hiệu", "TK", "Mã TK", "Số TK"))
    name: str = field("Tên tài khoản", "", max_length=300, example="Tiền gửi ngân hàng", aliases=("Tên TK", "Diễn giải"))
    debit_vnd: Money | None = field("Dư Nợ cuối kỳ", None, example="120.000.000",
                                    aliases=("Số dư cuối kỳ Nợ", "Cuối kỳ Nợ", "Nợ cuối kỳ", "Dư cuối kỳ Nợ", "Số cuối kỳ Nợ", "Dư Nợ"))
    credit_vnd: Money | None = field("Dư Có cuối kỳ", None, aliases=("Số dư cuối kỳ Có", "Cuối kỳ Có", "Có cuối kỳ", "Dư cuối kỳ Có", "Số cuối kỳ Có", "Dư Có"))


class LoadOld(Input):
    entity_code: str = field("Pháp nhân", options_query="admin.entity_options")
    as_of: Day = field("Số dư tại hết ngày")
    rows: list[OldBalanceRow] = field("Các dòng", [], hidden=True)


@m.command("load_old_balances", resource="acct", action="write", title="Thả bảng cân đối của phần mềm cũ", importable=True, agent="deny",
           import_table=ImportTable("rows", preset=("entity_code", "as_of")), effect="Chỉ lưu để so. Không ghi vào sổ kế toán.")
async def load_old_balances(ctx: Ctx, inp: LoadOld) -> dict[str, Any]:
    """Lưu bảng cân đối tài khoản của phần mềm cũ tại một ngày (thay cả bảng cũ của ngày đó) để so với sổ của Barista. Không ghi sổ."""
    if inp.as_of > today():
        raise Invalid("Ngày của bảng cân đối không sau hôm nay")
    if not 1 <= len(inp.rows) <= MAX_ROWS:
        raise Invalid(f"Tệp cần từ 1 đến {MAX_ROWS} dòng tài khoản")
    eid = await entities.resolve(ctx, inp.entity_code)
    keep: dict[str, OldBalanceRow] = {}
    said: list[dict[str, Any]] = []
    for r in inp.rows:
        no = re.sub(r"[\s.]", "", r.account)
        if not re.fullmatch(r"[0-9]{3,12}", no):
            said.append({"line": r.line, "action": "skip", "status": "ok", "error": "không phải dòng tài khoản"})
        elif no in keep:
            said.append({"line": r.line, "action": "create", "status": "invalid", "error": f"Tài khoản {no} đã có ở dòng {keep[no].line}"})
        else:
            keep[no] = r
            said.append({"line": r.line, "action": "create", "status": "ok"})
    if not keep:
        raise Invalid("Không dòng nào có số hiệu tài khoản. Kiểm lại cột “Số hiệu tài khoản”.")
    if not any(r.debit_vnd or r.credit_vnd for r in keep.values()):
        raise Invalid("Chưa đọc được số dư nào. Chọn đúng hai cột dư Nợ và dư Có CUỐI KỲ.")
    await ctx.exec("DELETE FROM acct.old_balances WHERE entity_id = %s AND as_of = %s", (eid, inp.as_of))
    for no, r in keep.items():
        await ctx.exec("INSERT INTO acct.old_balances (entity_id, as_of, account, name, debit_vnd, credit_vnd) VALUES (%s, %s, %s, %s, %s, %s)",
                       (eid, inp.as_of, no, r.name.strip(), r.debit_vnd or 0, r.credit_vnd or 0))
    got = set(tops(list(keep)))
    net = sum((keep[n].debit_vnd or 0) - (keep[n].credit_vnd or 0) for n in got)
    notes = [f"So tại hết ngày {inp.as_of:%d/%m/%Y}. Chỉ để so, không ghi vào sổ."]
    if net:
        notes.append(f"Bảng này không cân: tổng dư Nợ và dư Có chênh {dong(abs(net))}. Kiểm lại cột đã chọn, hoặc tệp thiếu dòng.")
    return {"accounts": len(keep), "summary": f"Đã nhận {len(keep)} tài khoản tại {inp.as_of:%d/%m/%Y}", "import": {"rows": said, "notes": notes, "view": None}}


class OldRef(Input):
    entity_code: str = field("Pháp nhân", options_query="admin.entity_options")
    as_of: Day = field("Bảng tại ngày")


@m.command("drop_old_balances", resource="acct", action="write", title="Bỏ bảng cân đối này", agent="deny", reversible="Thả lại tệp")
async def drop_old_balances(ctx: Ctx, inp: OldRef) -> dict[str, Any]:
    n = await ctx.exec("DELETE FROM acct.old_balances WHERE entity_id = %s AND as_of = %s", (await entities.resolve(ctx, inp.entity_code), inp.as_of))
    return {"removed": n}


# ── Màn ──

class CompareIn(Input):
    entity_code: str = field("Pháp nhân", "", options_query="admin.entity_options", primary=True, placeholder="Pháp nhân mặc định")
    as_of: Day | None = field("Số dư tại hết ngày", None, primary=True, placeholder="Lần thả gần nhất")


@m.query("compare_old", resource="acct", title="So với phần mềm cũ", min_scope="all")
async def compare_old(ctx: Ctx, inp: CompareIn) -> dict[str, Any]:
    """So số dư từng tài khoản của Barista với bảng cân đối của phần mềm kế toán cũ tại cùng ngày: khớp, lệch bao nhiêu, bên nào thiếu. Không sửa sổ."""
    eid = await entities.resolve(ctx, inp.entity_code)
    ent = (await entities.names(ctx))[str(eid)]
    dates = [r["as_of"] for r in await ctx.all("SELECT DISTINCT as_of FROM acct.old_balances WHERE entity_id = %s ORDER BY as_of DESC LIMIT 24", (eid,))]
    on = inp.as_of or (dates[0] if dates else last_month_end(today()))
    ref = {"entity_code": ent["code"], "as_of": on.isoformat()}
    drop = ui.act("acct.load_old_balances", f"{'Thả lại' if on in dates else 'Thả'} bảng cân đối {on:%d/%m/%Y}", ref, "primary" if on not in dates else "default", import_only=True)
    cols = [ui.col("account", "Tài khoản"), ui.col("name", "Tên", width=300), ui.col("old_vnd", "Phần mềm cũ", "money"), ui.col("ours_vnd", "Barista", "money"),
            ui.col("diff_vnd", "Chênh", "money"), ui.col("state", "Kết quả", "badge", labels=STATE, tones=TONES)]
    title = f"So với phần mềm cũ · {ent['name']}"
    if on not in dates:
        return ui.table([], cols, title=title, empty=f"Chưa có bảng cân đối của {ent['name']} tại ngày {on:%d/%m/%Y}. Xuất bảng cân đối tài khoản từ phần mềm đang dùng "
                        "ra Excel rồi thả vào đây. Barista chỉ so, không ghi vào sổ.", empty_actions=[drop])
    rows = await compared(ctx, eid, on)
    bad = [r for r in rows if r["state"] != "same"]
    others = [f"{d:%d/%m/%Y}" for d in dates if d != on]
    off = sum(r["old_vnd"] for r in rows)
    facts = [f"Bảng thả vào tự nó không cân: dư Nợ và dư Có chênh {dong(abs(off))}. Kiểm lại cột đã chọn, hoặc tệp thiếu dòng."] if off else []
    head = ui.b_callout("ok" if not bad and not off else "warn",
                        f"Khớp cả {len(rows)} tài khoản tại {on:%d/%m/%Y}" if not bad else f"Còn {len(bad)} trên {len(rows)} tài khoản chưa khớp tại {on:%d/%m/%Y}",
                        "" if not bad else "Dòng lệch nhiều nhất ở trên cùng. Hay gặp nhất: chưa nạp số dư đầu kỳ, chưa khớp số hiệu tài khoản, hoặc thiếu sao kê của tháng.",
                        facts=facts + ([f"Đã so các ngày khác: {', '.join(others[:6])}"] if others else []),
                        actions=[drop, ui.act("acct.drop_old_balances", "Bỏ bảng này", ref, confirm=f"Bỏ bảng cân đối ngày {on:%d/%m/%Y}? Sổ của Barista không đổi.")])
    return ui.table(rows, cols, title=title, header=[head],
                    note="Số dương là dư Nợ, số âm là dư Có. So theo tài khoản cấp 1. Doanh thu và chi phí chưa kết chuyển gộp vào 421.")


m.screens(ACCOUNTING, (
    Screen("compare_old", "So với phần mềm cũ", "arrow.left.arrow.right.square", "acct.compare_old", tint="purple", min_scope="all", pinnable=False,
           about="Thả bảng cân đối của phần mềm kế toán đang dùng để biết sổ trong Barista đã khớp chưa. Chỉ so, không ghi sổ.",
           row_actions=(A("acct.set_account_map", "Đặt số hiệu tài khoản", when={"state": ["no_number"]}),)),
), rank=50)
