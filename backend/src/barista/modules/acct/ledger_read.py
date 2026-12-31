"""Hợp đồng ĐỌC sổ cái cho gói (ADR 0245, họ ``ledger_read``, ``barista.api`` 1.68): gói kế toán / báo cáo lập sổ sách từ MỘT sổ cái của Barista mà
không đi vòng qua màn xuất MISA, không đọc bảng ``ledger.*`` (truy vấn sổ ở ``kernel/ledger.py``: ``journal_page``, ``balances_on``).

* ``acct.ledger_lines`` — dòng bút toán theo NGÀY HẠCH TOÁN (0119) trong kỳ, theo trang ĐỦ BÚT TOÁN (một bút toán không bao giờ bị cắt giữa hai trang ⇒
  mỗi trang tự cân Nợ = Có): pháp nhân, tài khoản (mã, loại, số hiệu đã ánh xạ), đối tượng sổ phụ, số tiền có dấu (dương = Nợ), chứng từ nguồn.
* ``acct.ledger_balances`` — số dư theo (pháp nhân, tài khoản) hết một ngày: số dư đầu kỳ của gói không phải đọc sổ từ đầu.

Số hiệu ``mapped`` lấy từ bảng Ánh xạ tài khoản của Kế toán (tiền tố dài nhất khớp); chưa ánh xạ ⇒ ``""`` (gói tự báo, không đoán). Đối tượng chỉ có ở
tài khoản SỔ PHỤ ``<tiền tố>:<uuid>`` (ví nhân viên, tạm ứng, phải trả người hưởng…): ``{kind, id, name, user_id}``; tài khoản thường ⇒ ``None``.

**Chi tiết của tài khoản chung** (``detail=True``, 2.29 — ADR 0295, ``ledger_detail``): dòng của tài khoản phải thu có ``party`` (khách) và ``receivable =
{code, label, due_on}``; dòng tiền gửi ``cash:bank`` có ``bank = {code, label, bank, account_no}``. Ở ``ledger_balances`` số dư các tài khoản này trả theo TỪNG
khoản phải thu / từng tài khoản ngân hàng; tổng các dòng cùng (pháp nhân, tài khoản) = số dư tài khoản. Phần không suy ra được có đủ ô ``None`` — báo cáo
nêu riêng, không đoán. Không xin ``detail`` ⇒ dòng như trước 2.29.

**Dấu ảnh dữ liệu** (1.70, rà 20/11 gói kế toán pháp định): mỗi kết quả kèm ``snapshot = {token, journals, mapping}`` — ``journals`` = số bút toán
của CẢ sổ trong phạm vi pháp nhân đọc (bút toán là một khối, chỉ thêm ⇒ đổi khi và chỉ khi có bút toán mới, kể cả ghi lùi vào trước kỳ), ``mapping``
= dấu của bảng Ánh xạ tài khoản đã dùng để ra ``mapped``. Token không phụ thuộc kỳ / ngày đọc ⇒ MỌI lần đọc của một báo cáo (số dư đầu kỳ, các
trang phát sinh, số dư cuối kỳ) cùng pháp nhân dùng chung một token: truyền ``snapshot=<token>`` của lần đọc đầu vào các lần sau — sổ hoặc ánh xạ
đổi ⇒ ``Conflict``, đọc lại từ đầu; một báo cáo không bao giờ ghép hai trạng thái sổ hay hai phiên bản ánh xạ. Báo cáo lập trong MỘT lệnh thì
khai lệnh đó ``consistent=True`` (một ảnh DB cho mọi truy vấn) — token vẫn nên lưu cùng báo cáo đã duyệt (mở lại thấy ``mapping`` khác ⇒ ánh xạ
đã đổi sau khi duyệt). Trong một lần gọi: ánh xạ đọc một lần (dấu tính từ đúng các dòng đã dùng); số bút toán đếm trước và sau khi đọc — khác ⇒
``Conflict`` (đang có bút toán ghi cùng lúc, gọi lại).

Chi tiết đổi được mà không có bút toán mới (kế toán ghi tài khoản ngân hàng cho bút toán cũ) ⇒ lần đọc ``detail=True`` có thêm ``snapshot.detail``
(``ledger_detail.detail_mark``) và token gồm cả dấu đó: chi tiết đổi giữa hai trang ⇒ ``Conflict`` như trên. Token của lần đọc có chi tiết dùng được cho
lần đọc không chi tiết; ngược lại thì không (token đó không nói gì về chi tiết).

Cả hai đều ``internal`` (gói gọi bằng ``ctx.call_system`` sau khi khai ``m.consumes("ledger_read")``), ``agent="deny"``. Bên GỌI khai
``min_scope="all"`` (kế toán / giám đốc cả công ty) — đây là sổ của cả công ty; acct không kiểm lại người xem.
"""

import hashlib
from datetime import date
from typing import Any
from uuid import UUID

from barista.api import Conflict, Ctx, Input, Invalid, entities
from barista.kernel import ledger
from barista.modules.acct import m
from barista.modules.acct.common import _UUID_RE, _misa_account, own_party
from barista.modules.acct.ledger_detail import NOTHING, describe, detail_mark, has_detail, split_balances

PAGE = 2000   # số BÚT TOÁN tối đa một trang của acct.ledger_lines (mỗi bút toán thường 2–6 dòng)


def party_of(code: str, name: str, owner: Any) -> dict[str, Any] | None:
    """Hàm thuần: tài khoản sổ phụ ``<tiền tố>:<uuid>`` ⇒ đối tượng ``{kind, id, name, user_id}``; tài khoản khác ⇒ ``None``."""
    if (own := own_party(code)) is not None:   # tài khoản riêng theo đối tượng (``own:131-<mã bên>``)
        return {"kind": "own", "id": own, "name": name, "user_id": str(owner) if owner else None}
    pre, sep, rest = code.partition(":")
    if not sep or not _UUID_RE.fullmatch(rest):
        return None
    return {"kind": pre, "id": rest, "name": name, "user_id": str(owner) if owner else None}


def _mapped(code: str, mapping: list[dict[str, Any]]) -> str:
    got = _misa_account(code, mapping)
    return "" if got == "????" else got


def mapping_digest(mapping: list[dict[str, Any]]) -> str:
    """Hàm thuần: dấu của bảng Khớp số hiệu tài khoản (tiền tố ⇒ số hiệu), không phụ thuộc thứ tự dòng; nhãn không tính (không đổi số hiệu)."""
    body = "\n".join(sorted(f"{r['ledger_prefix']}={r['misa_account']}" for r in mapping))
    return hashlib.sha256(body.encode()).hexdigest()[:16]


async def _snapshot(ctx: Ctx, mapping: list[dict[str, Any]], eid: Any, read: Any, given: str, detail: bool) -> tuple[Any, dict[str, Any]]:
    """Chạy ``read()`` kẹp giữa hai lần lấy dấu của sổ (số bút toán; ``detail``: cả dấu chi tiết); trả (kết quả, snapshot). Hai lần lệch ⇒ Conflict;
    ``given`` khác token ⇒ Conflict."""
    async def state() -> tuple[int, str]:
        return await ledger.journal_count(ctx, eid), await detail_mark(ctx, eid) if detail else ""

    seen = given.strip().split(".") if given.strip() else []
    if detail and len(seen) == 2:
        raise Invalid("Dấu này lấy từ lần đọc không có chi tiết — đọc lại từ đầu với detail=True")
    before = await state()
    got = await read()
    after = await state()
    if after != before:
        raise Conflict("Sổ cái đang có bút toán mới hoặc chi tiết đang được sửa cùng lúc — gọi lại")
    journals, mark = after
    snap: dict[str, Any] = {"journals": journals, "mapping": mapping_digest(mapping), **({"detail": mark} if detail else {})}
    parts = [str(v) for v in snap.values()]
    snap["token"] = ".".join(parts)
    if seen and seen[:len(parts)] != parts:
        raise Conflict("Sổ cái, chi tiết của bút toán hoặc bảng Khớp số hiệu tài khoản đã đổi kể từ lần đọc đầu của báo cáo này — đọc lại từ đầu (không ghép hai trạng thái)")
    return got, snap


def _cursor(after: str) -> tuple[date, UUID] | None:
    if not after.strip():
        return None
    day, _, jid = after.strip().partition("|")
    try:
        return date.fromisoformat(day), UUID(jid)
    except ValueError:
        raise Invalid("Con trỏ trang không đúng dạng — dùng nguyên giá trị next của trang trước") from None


class LedgerLinesIn(Input):
    since: date
    until: date                       # gồm cả ngày này
    entity_code: str = ""             # trống = mọi pháp nhân (dòng vẫn ghi pháp nhân của bút toán)
    after: str = ""                   # con trỏ trang: giá trị ``next`` của trang trước
    snapshot: str = ""                # 1.70: token của lần đọc đầu của báo cáo (cùng pháp nhân) — sổ / ánh xạ (detail: cả chi tiết) đổi từ đó ⇒ Conflict
    detail: bool = False              # 2.29: thêm party / receivable / bank trên dòng của tài khoản chung (xem đầu file)


@m.query("ledger_lines", resource="ledger", title="Dòng bút toán sổ cái theo kỳ", internal=True, agent="deny", family="ledger_read",
         why="Gói lập sổ / báo cáo kế toán khai consumes(\"ledger_read\") (vd kế toán pháp định: nhật ký chung, sổ cái, bảng cân đối tài khoản — ADR 0245; "
             "thao tác gọi khai min_scope=\"all\" — người xem có quyền cả công ty; bên gọi kiểm, acct không kiểm lại) đọc dòng bút toán CHỈ từ sổ cái theo "
             "ngày hạch toán, theo trang đủ bút toán: {basis, from, to, entity, rows: [{journal, posted_on, entity, account, kind, mapped, party, "
             "amount_vnd, memo, source, source_ref}], next, accounts: {mã: {name, kind, mapped}}, entities: {mã: tên}, snapshot: {token, journals, mapping}}. amount_vnd dương = Nợ. "
             "Token chung cho mọi lần đọc cùng pháp nhân (cả ledger_balances): truyền lại snapshot=<token>; sổ / ánh xạ đổi ⇒ Conflict, đọc lại từ đầu. "
             "detail=True: dòng phải thu thêm khách + {mã khoản, nội dung, hạn}, dòng tiền gửi thêm tài khoản ngân hàng của công ty; snapshot thêm detail, "
             "chi tiết đổi cũng ⇒ Conflict.")
async def ledger_lines(ctx: Ctx, inp: LedgerLinesIn) -> dict[str, Any]:
    if inp.since > inp.until:
        raise Invalid("Từ ngày sau đến ngày")
    eid = await entities.resolve(ctx, inp.entity_code) if inp.entity_code.strip() else None
    cur = _cursor(inp.after)
    ents = await entities.names(ctx)
    code = {k: v["code"] for k, v in ents.items()}
    mapping = await ctx.all("SELECT ledger_prefix, misa_account FROM acct.account_map")

    async def read() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        page = await ledger.journal_page(ctx, inp.since, inp.until, eid, cur, PAGE + 1)
        return page, await describe(ctx, page) if inp.detail else []

    (rows, more), snap = await _snapshot(ctx, mapping, eid, read, inp.snapshot, inp.detail)
    journals = list(dict.fromkeys((r["posted_on"], r["journal_id"]) for r in rows))
    nxt = None
    if len(journals) > PAGE:   # lấy dư một bút toán để biết còn trang sau; trả đúng PAGE bút toán
        keep = set(journals[:PAGE])
        rows = [r for r in rows if (r["posted_on"], r["journal_id"]) in keep]
        last = journals[PAGE - 1]
        nxt = f"{last[0].isoformat()}|{last[1]}"
    accounts: dict[str, dict[str, Any]] = {}
    out = []
    for r in rows:
        mp = _mapped(r["code"], mapping)
        accounts.setdefault(r["code"], {"name": r["name"], "kind": r["kind"], "mapped": mp})
        out.append({"journal": str(r["journal_id"]), "posted_on": r["posted_on"].isoformat(), "entity": code[str(r["entity_id"])],
                    "account": r["code"], "kind": r["kind"], "mapped": mp, "party": party_of(r["code"], r["name"], r["owner_user_id"]),
                    "amount_vnd": int(r["amount_vnd"]), "memo": r["memo"], "source": r["source"], "source_ref": r["source_ref"] or ""})
    for line, d in zip(out, more, strict=False):   # bút toán lấy dư nằm cuối ⇒ dòng nào vẫn đúng chi tiết của dòng đó
        line.update(d, party=d["party"] or line["party"])
    return {"basis": "ledger", "from": inp.since.isoformat(), "to": inp.until.isoformat(), "entity": code[str(eid)] if eid else "", "rows": out,
            "next": nxt, "accounts": accounts, "entities": {v["code"]: v["name"] for v in ents.values()}, "snapshot": snap}


class LedgerBalancesIn(Input):
    on: date                          # số dư HẾT ngày này (gồm mọi bút toán có ngày hạch toán ≤ on)
    entity_code: str = ""             # trống = mọi pháp nhân (dòng vẫn theo từng pháp nhân)
    snapshot: str = ""                # 1.70: token của lần đọc đầu của báo cáo (cùng pháp nhân, dùng chung với ledger_lines) — đổi ⇒ Conflict
    detail: bool = False              # 2.29: số dư phải thu theo từng khoản (khách, hạn), tiền gửi theo từng tài khoản ngân hàng (xem đầu file)


@m.query("ledger_balances", resource="ledger", title="Số dư sổ cái tại một ngày", internal=True, agent="deny", family="ledger_read",
         why="Gói lập sổ / báo cáo kế toán khai consumes(\"ledger_read\") (ADR 0245; thao tác gọi khai min_scope=\"all\"; bên gọi kiểm, acct không kiểm "
             "lại) lấy số dư đầu kỳ / cuối kỳ CHỈ từ sổ cái theo ngày hạch toán, không phải đọc lại sổ từ đầu: {basis, on, entity, rows: [{entity, "
             "account, kind, mapped, party, balance_vnd}], accounts, entities, snapshot}. Chỉ dòng có số dư khác 0; balance_vnd dương = dư Nợ. "
             "detail=True: số dư phải thu trả theo từng khoản (khách + {mã khoản, nội dung, hạn}), tiền gửi theo từng tài khoản ngân hàng của công ty; "
             "snapshot thêm detail, chi tiết đổi cũng ⇒ Conflict.")
async def ledger_balances(ctx: Ctx, inp: LedgerBalancesIn) -> dict[str, Any]:
    eid = await entities.resolve(ctx, inp.entity_code) if inp.entity_code.strip() else None
    ents = await entities.names(ctx)
    code = {k: v["code"] for k, v in ents.items()}
    mapping = await ctx.all("SELECT ledger_prefix, misa_account FROM acct.account_map")

    async def read() -> list[dict[str, Any]]:
        rows = await ledger.balances_on(ctx, inp.on, eid)
        return [{**NOTHING, **r} for r in rows if not has_detail(r["code"])] + await split_balances(ctx, inp.on, eid) if inp.detail else rows

    rows, snap = await _snapshot(ctx, mapping, eid, read, inp.snapshot, inp.detail)
    accounts: dict[str, dict[str, Any]] = {}
    out = []
    for r in rows:
        mp = _mapped(r["code"], mapping)
        accounts.setdefault(r["code"], {"name": r["name"], "kind": r["kind"], "mapped": mp})
        out.append({"entity": code[str(r["entity_id"])], "account": r["code"], "kind": r["kind"], "mapped": mp,
                    **({k: r[k] for k in NOTHING} if inp.detail else {}),
                    "party": r.get("party") or party_of(r["code"], r["name"], r.get("owner_user_id")), "balance_vnd": int(r["balance"])})
    return {"basis": "ledger", "on": inp.on.isoformat(), "entity": code[str(eid)] if eid else "", "rows": out, "accounts": accounts,
            "entities": {v["code"]: v["name"] for v in ents.values()}, "snapshot": snap}
