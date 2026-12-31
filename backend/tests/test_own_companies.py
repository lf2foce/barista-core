"""Pháp nhân của chính công ty lọt vào danh bạ đối tác: màn nhận ra và nói rõ, để nợ giữa các công ty của mình không bị đọc thành nợ người ngoài."""

import uuid
from dataclasses import replace

from barista import workspaces
from barista.kernel.principal import Principal
from tests.conftest import Who, ok, q


async def _entity(who: Who, tax: str) -> tuple[str, str]:
    code = f"NB{uuid.uuid4().hex[:6]}".upper()
    name = f"Công ty Cổ phần Mẫu Nội bộ {code}"
    await ok(await who("admin"), "admin.upsert_entity", code=code, name=name, tax_code=tax)
    return code, name


async def _category(kt: Principal) -> str:
    """Loại chi đang có: công ty khai loại riêng thì danh sách mặc định không còn, nên không gõ cứng tên."""
    return str((await q(kt, "acct.expense_category_options"))[0]["value"])


def _tax() -> str:
    return f"09{uuid.uuid4().int % 10**8:08d}"


async def test_a_bill_from_our_own_company_is_flagged_and_counted_apart(who: Who) -> None:
    kt, tax = await who("ketoan"), _tax()
    code, name = await _entity(who, tax)
    before = {k["label"]: k["value"] for k in (await q(kt, "acct.payables", state=""))["kpis"]}
    # tên viết khác hẳn, nhận ra bằng mã số thuế
    out = await ok(kt, "acct.record_expense", category=await _category(kt), amount_vnd="15tr", mode="payable", supplier=f"Cty NB {code}", supplier_tax_code=tax,
                   doc_no=uuid.uuid4().hex[:8])
    assert "công ty của mình" in out["warning"] and code in out["warning"]
    page = await q(kt, "acct.payables", state="", q=f"Cty NB {code}")
    assert [r["own"] for r in page["rows"]] == ["Công ty của mình"]
    after = {k["label"]: k["value"] for k in page["kpis"]}
    assert after["Trong đó nội bộ"] - before.get("Trong đó nội bộ", 0) == 15_000_000
    assert after["Còn phải trả"] - before["Còn phải trả"] == 15_000_000   # tổng không đổi cách tính, chỉ tách ra cho thấy
    listed = {r["display_name"]: r["type"] for r in (await q(await who("admin"), "parties.list", q=f"Cty NB {code}"))["rows"]}
    assert listed == {f"Cty NB {code}": "own"}
    assert name   # tên pháp lý không cần trùng


async def test_name_decides_only_when_a_tax_code_is_missing(who: Who) -> None:
    kt, tax = await who("ketoan"), _tax()
    _, name = await _entity(who, tax)
    same_name = await ok(kt, "acct.record_expense", category=await _category(kt), amount_vnd="1tr", mode="payable", supplier=name.upper(), doc_no=uuid.uuid4().hex[:8])
    assert "warning" in same_name                       # hồ sơ chưa ghi mã số thuế: tên pháp lý đủ để nhận ra
    tax2 = _tax()
    _, name2 = await _entity(who, tax2)
    other = await ok(kt, "acct.record_expense", category=await _category(kt), amount_vnd="1tr", mode="payable", supplier=name2, supplier_tax_code=_tax(),
                     doc_no=uuid.uuid4().hex[:8])
    assert "warning" not in other                       # cùng tên nhưng mã số thuế khác: là công ty khác


async def test_an_ordinary_supplier_is_untouched(who: Who) -> None:
    kt = await who("ketoan")
    out = await ok(kt, "acct.record_expense", category=await _category(kt), amount_vnd="1tr", mode="payable",
                   supplier=f"Công ty Quảng cáo {uuid.uuid4().hex[:6]}", doc_no=uuid.uuid4().hex[:8])
    assert "warning" not in out


async def test_the_intercompany_screen_is_there_only_for_a_company_with_several_entities(who: Who) -> None:
    await _entity(who, _tax())
    kt = await who("ketoan")
    assert kt.multi_entity                              # nạp cùng quyền, không phải công tắc ai đó phải nhớ bật

    def seen(p: Principal) -> bool:
        return any(s["query"] == "acct.intercompany" for w in workspaces.manifest(p, "")["workspaces"] for s in w["screens"])

    assert seen(kt) and not seen(replace(kt, multi_entity=False))
