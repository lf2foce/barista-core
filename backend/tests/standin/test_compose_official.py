"""ADR 0279 lát 2 — giấy của gói thành MẪU công ty sửa được, qua gói thế vai: mẫu khuôn CÔNG VĂN (Nghị định 30) có phần thể thức mang ô (Kính gửi, trích yếu,
nơi nhận, họ tên dưới chỗ ký); module khác của gói GÓP ô vào loại hồ sơ đơn (``extends`` + ``papers.field_extra``, số đọc bằng quyền NGƯỜI SOẠN — đúng hình gói
hoa hồng góp "phí đã thu" vào giao dịch của gói BĐS); mẫu mặc định của gói dùng TIẾP dãy số của loại giấy gói đã cấp (số không đếm lại khi giấy chuyển sang
mẫu); bộ mặc định chỉ thêm, bỏ qua mẫu của loại hồ sơ chưa có."""


import pytest

from barista import presets
from barista.kernel import executor, registry
from barista.kernel.principal import Principal
from tests.conftest import Who, ok, owner_val, q
from tests.standin import pack
from tests.standin.helpers import signed
from tests.standin.test_compose import docx_text, issued, slip_template

STARTER = f"{pack.ORDER}/{pack.FEE_STARTER['key']}"
GROUP_RECEIVERS = ["Như trên;", "Lưu: VT, KT."]


async def fee_template(admin: Principal) -> str:
    """Mẫu mặc định của gói — ``Pack(records=…)`` đã cài lúc bật gói (chép mẫu gợi ý, phát hành sẵn); cài lại chỉ thêm khi công ty chưa có mã đó."""
    await slip_template(admin)   # thông tin công ty / pháp nhân in trên giấy
    assert await ok(admin, "papers.create_template", starter=STARTER, only_new=True, publish=True) == {"added": False}
    return str(await owner_val("SELECT id FROM papers.templates WHERE tenant_id = %s AND key = %s", (admin.tenant_id, pack.FEE_STARTER["key"])))


async def test_pack_default_official_template_fills_its_head_from_the_record_and_continues_the_pack_series(who: Who) -> None:
    admin, kt = await who("admin"), await who("ketoan")   # kế toán cả công ty: đọc được số phí, ban hành giấy hành chính
    tid = await fee_template(admin)
    o = await signed(who, customer="Khách Công Văn")
    fee = o["fee"]

    # giấy CŨ cùng loại (cấp số từ trước khi loại giấy này thành mẫu — dòng lịch sử của công ty) — mẫu mặc định nối tiếp đúng dãy đó
    old = str((await ok(kt, "papers.draft_letter", recipient="Khách Cũ", subject="thanh toán phí đơn cũ", body="Đề nghị thanh toán."))["paper_id"])
    await owner_val("UPDATE papers.documents SET kind = 'order_fee_request', kind_label = 'Đề nghị thanh toán phí đơn', abbr = 'ĐNTT' WHERE id = %s RETURNING 1",
                    (old,))
    await ok(kt, "papers.issue", paper_id=old)
    old_no = await owner_val("SELECT number FROM papers.documents WHERE id = %s", (old,))

    draft = await ok(kt, "papers.start_draft", template_key=pack.FEE_STARTER["key"], ref=o["code"])   # nút của gói: lập theo MÃ mẫu mặc định
    assert draft["missing"] == [] and draft["company_missing"] == []
    pid = str(draft["paper_id"])
    page = await q(kt, "papers.view", paper_id=pid)
    sheet = page["sheet"]
    head = sheet["official"]
    assert head["company"] == "CÔNG TY CỔ PHẦN THẾ VAI" and head["recipient"] == "Khách Công Văn"
    assert head["summary"] == f"V/v thanh toán phí đơn {o['code']}" and head["receivers"] == GROUP_RECEIVERS
    assert head["signer_title"] == "GIÁM ĐỐC" and head["signer_name"] == "Nguyễn Văn Mẫu" and "ngày …" in head["dated"]   # chưa ban hành: ngày để trống
    assert sheet["title"] == "GIẤY ĐỀ NGHỊ THANH TOÁN" and sheet["signers"] == [] and sheet["sign"] == []   # một người ký theo chức vụ
    ask = next(b for b in sheet["blocks"] if b["text"].startswith("Chúng tôi đề nghị"))
    assert {"t": f"{fee:,}".replace(",", ".") + " đồng", "k": "fee_rest_vnd", "layer": "record"} in ask["runs"]   # ô GÓP: số của Tài chính, lớp hồ sơ

    text = docx_text((await q(kt, "papers.export", paper_id=pid))["docx_b64"])
    for want in ("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", "Kính gửi: Khách Công Văn", f"V/v thanh toán phí đơn {o['code']}", "Nơi nhận:", "- Lưu: VT, KT.",
                 "GIÁM ĐỐC", "Nguyễn Văn Mẫu", "GIẤY ĐỀ NGHỊ THANH TOÁN"):
        assert want in text, want

    out = await issued(kt, pid)
    d = await owner_val("SELECT row_to_json(d) FROM papers.documents d WHERE id = %s", (pid,))
    assert d["kind"] == "order_fee_request" and d["number"] == old_no + 1 and out["symbol"] == f"{old_no + 1:02d}/ĐNTT-TV"
    assert d["recipient"] == "Khách Công Văn" and d["summary"] == f"V/v thanh toán phí đơn {o['code']}" and d["content"]["receivers"] == GROUP_RECEIVERS
    assert str(tid) == str(await owner_val("SELECT v.template_id FROM papers.template_versions v WHERE v.id = %s", (d["template_version_id"],)))


async def test_a_record_of_another_legal_entity_prints_that_entity_on_the_head_number_and_signature(who: Who) -> None:
    """Công ty nhiều pháp nhân: đơn của pháp nhân phụ ⇒ tên trên đầu giấy, số ký hiệu, địa danh, người ký là của pháp nhân đó — đúng pháp nhân thân giấy
    nêu và nhận tiền (trước: đầu giấy luôn pháp nhân mặc định — rà màn 06/12, Claude Opus 5.5). Ban hành xong đổi pháp nhân của đơn không đổi giấy đã cấp."""
    admin, kt = await who("admin"), await who("ketoan")
    await fee_template(admin)
    await ok(admin, "admin.upsert_entity", code="PHIANAM", name="Công ty TNHH Thế Vai Phía Nam", tax_code="0100000002", address="Số 2 đường Mẫu, TP. Hồ Chí Minh")
    await ok(admin, "papers.set_settings", entity_code="PHIANAM", short_name="TVPN", city="TP. Hồ Chí Minh", signer_title="Giám đốc", signer_name="Trần Thị Nam")
    eid = await owner_val("SELECT id FROM core.legal_entities WHERE tenant_id = %s AND code = 'PHIANAM'", (admin.tenant_id,))
    o = await signed(who, customer="Khách Phía Nam")
    pack.ENTITY_OF[o["code"]] = str(eid)
    try:
        pid = str((await ok(kt, "papers.start_draft", template_key=pack.FEE_STARTER["key"], ref=o["code"]))["paper_id"])
        head = (await q(kt, "papers.view", paper_id=pid))["sheet"]["official"]
        assert head["company"] == "CÔNG TY TNHH THẾ VAI PHÍA NAM" and head["signer_name"] == "Trần Thị Nam" and head["dated"].startswith("TP. Hồ Chí Minh, ")
        text = docx_text((await q(kt, "papers.export", paper_id=pid))["docx_b64"])
        assert "CÔNG TY TNHH THẾ VAI PHÍA NAM" in text and "Trần Thị Nam" in text and "CÔNG TY CỔ PHẦN THẾ VAI" not in text
        out = await issued(kt, pid)
        assert out["symbol"].endswith("/ĐNTT-TVPN")
        pack.ENTITY_OF.pop(o["code"])   # đơn chuyển về pháp nhân mặc định SAU khi cấp số ⇒ giấy đã cấp giữ nguyên
        head = (await q(kt, "papers.view", paper_id=pid))["sheet"]["official"]
        text = docx_text((await q(kt, "papers.export", paper_id=pid))["docx_b64"])
        assert head["company"] == "CÔNG TY TNHH THẾ VAI PHÍA NAM" and "CÔNG TY TNHH THẾ VAI PHÍA NAM" in text and "Trần Thị Nam" in text
    finally:
        pack.ENTITY_OF.pop(o["code"], None)


async def test_contributed_fields_are_read_with_the_composer_rights(who: Who) -> None:
    """Ô góp là số của Kế toán cả công ty: người lập không có quyền đó ⇒ phần góp bỏ — ô thành ô thiếu (bổ sung ở hồ sơ gốc), không lộ số, không chặn cả hồ sơ."""
    admin, sale = await who("admin"), await who("sale3")
    await fee_template(admin)
    o = await signed(who, owner=sale, customer="Khách Không Xem Phí")
    assert not sale.has_scope("acct", "all")
    draft = await ok(sale, "papers.start_draft", template_key=pack.FEE_STARTER["key"], ref=o["code"])
    assert draft["missing"] == ["Phí còn phải thu"]
    sheet = (await q(sale, "papers.view", paper_id=str(draft["paper_id"])))["sheet"]
    assert sheet["official"]["recipient"] == "Khách Không Xem Phí"            # phần thể thức từ hồ sơ của gói sở hữu vẫn điền
    hole = next(r for b in sheet["blocks"] for r in b.get("runs", []) if r.get("k") == "fee_rest_vnd")
    assert hole["layer"] == "missing"


async def test_a_paper_for_one_part_of_the_record_keeps_that_part_until_it_is_issued(who: Who) -> None:
    """Rà Codex (OpenAI) 06/12 — P1: nút của gói chọn MỘT khoản (vd một đợt phí của giao dịch) ⇒ giấy giữ mã khoản đó (``part``) qua soạn, xem lại, cấp
    số; số của ô góp tính đúng khoản đó, không cộng cả hồ sơ. Mã khoản sai ⇒ ô thiếu (không ban hành được), không rơi về số của cả hồ sơ."""
    admin, kt = await who("admin"), await who("ketoan")
    await fee_template(admin)
    o = await signed(who, customer="Khách Một Khoản")
    pid = str((await ok(kt, "papers.start_draft", template_key=pack.FEE_STARTER["key"], ref=o["code"], part=o["inv"]))["paper_id"])
    assert await owner_val("SELECT ref_part FROM papers.documents WHERE id = %s", (pid,)) == o["inv"]
    page = await q(kt, "papers.view", paper_id=pid)
    belongs = next(f for s in page["sections"] for f in s["fields"] if f["label"] == "Thuộc")
    assert belongs["value"].endswith(f" · {o['inv']}")
    wrong = await ok(kt, "papers.start_draft", template_key=pack.FEE_STARTER["key"], ref=o["code"], part="PD-KHONG-CO")
    assert wrong["missing"] == ["Phí còn phải thu"]
    out = await issued(kt, pid)   # căn cứ lúc cấp số dựng lại tờ giấy với ĐÚNG khoản đó
    assert out["symbol"].endswith("/ĐNTT-TV")


async def test_one_draft_per_part_and_a_part_paid_in_full_blocks_drafting_and_issuing(who: Who) -> None:
    """Rà hướng dẫn theo vai 11/12 (ADR 0289): bấm "Soạn đề nghị thanh toán" nhiều lần từng sinh nhiều giấy nháp trùng cho cùng một khoản; khoản thu đủ
    rồi thì giấy nháp cũ hiện "0 đồng" mà vẫn ban hành được. Nay: soạn lại ⇒ MỞ giấy nháp đang có; gói góp trả ``blocked`` cho khoản đã thu đủ ⇒ không soạn
    mới, không ban hành, màn xem nói lý do."""
    admin, kt = await who("admin"), await who("ketoan")
    await fee_template(admin)
    o = await signed(who, customer="Khách Soạn Lại")
    first = await ok(kt, "papers.start_draft", template_key=pack.FEE_STARTER["key"], ref=o["code"], part=o["inv"])
    again = await ok(kt, "papers.start_draft", template_key=pack.FEE_STARTER["key"], ref=o["code"], part=o["inv"])
    assert again["paper_id"] == first["paper_id"] and again.get("reused") is True and not first.get("reused")
    assert await owner_val("SELECT count(*) FROM papers.documents WHERE tenant_id = %s AND ref_part = %s", (kt.tenant_id, o["inv"])) == 1
    whole = await ok(kt, "papers.start_draft", template_key=pack.FEE_STARTER["key"], ref=o["code"])   # cả hồ sơ là phần khác ⇒ giấy riêng
    assert whole["paper_id"] != first["paper_id"]

    await ok(kt, "acct.record_payment", code=o["inv"], amount_vnd=o["fee"], bank_ref=f"DU-{o['code']}")
    pid = str(first["paper_id"])
    page = await q(kt, "papers.view", paper_id=pid)
    assert any(s.get("title") == "Không phát hành được" and "đã thu đủ" in (s.get("text") or "") for s in page["sections"])
    assert not any(a["command"] == "papers.issue" for a in page["actions"])
    refused = await executor.run(kt, "papers.issue", {"paper_id": pid})   # gọi thẳng (không căn cứ của nút nào) cũng không cấp số
    assert refused.status in ("invalid", "conflict") and await owner_val("SELECT number FROM papers.documents WHERE id = %s", (pid,)) is None
    blocked = await executor.run(kt, "papers.start_draft", {"template_key": pack.FEE_STARTER["key"], "ref": o["code"], "part": o["inv"]})
    assert blocked.status == "invalid" and "đã thu đủ" in (blocked.error or "")


async def test_company_official_template_puts_record_names_under_the_signatures_and_counts_its_own_series(who: Who) -> None:
    admin = await who("admin")
    await fee_template(admin)
    base = {"name": "Giấy xác nhận đơn (công văn)", "subject_kind": pack.ORDER, "layout": "official", "abbr": "XNĐ",
            "body": "# Giấy xác nhận đơn\nĐơn {{order_code}} của {{customer_name}} trị giá {{amount_vnd}}.",
            "recipient": "{{customer_name}}", "summary": "V/v xác nhận đơn {{order_code}}", "receivers": "Như trên; | Lưu: VT.",
            "signers": "người phụ trách = {{owner_name}} | GIÁM ĐỐC"}
    for bad, why in (({"recipient": "{{khong_co_o_nay}}"}, "Phần thể thức dùng ô không hợp lệ"),
                     ({"summary": "## V/v {{order_code}}"}, "phần thể thức chỉ là một dòng chữ"),
                     ({"series": "order_fee_request"}, "đã có mẫu dùng"), ({"series": "mau_x"}, "không hợp lệ"),
                     ({"signers": "A | B | C | D"}, "Tối đa ba bên ký")):
        r = await executor.run(admin, "papers.create_template", {**base, "key": "xac_nhan_don_cv", **bad})
        assert r.status == "invalid" and why in (r.error or ""), (bad, r.error)
    t = await ok(admin, "papers.create_template", **base, key="xac_nhan_don_cv")
    await ok(admin, "papers.publish_template", template_id=str(t["template_id"]))

    o = await signed(who, customer="Khách Ký Tên")
    owner_name = (await who("sale3")).name
    pid = str((await ok(admin, "papers.start_draft", template_id=str(t["template_id"]), ref=o["code"]))["paper_id"])
    sheet = (await q(admin, "papers.view", paper_id=pid))["sheet"]
    assert sheet["sign"] == [{"who": "NGƯỜI PHỤ TRÁCH", "name": owner_name}, {"who": "GIÁM ĐỐC", "name": ""}]
    assert sheet["signers"] == ["NGƯỜI PHỤ TRÁCH", "GIÁM ĐỐC"] and sheet["official"]["receivers"] == ["Như trên;", "Lưu: VT."]
    text = docx_text((await q(admin, "papers.export", paper_id=pid))["docx_b64"])
    assert owner_name in text and "Kính gửi: Khách Ký Tên" in text and "Nơi nhận:" not in text   # nhiều bên ký: khối ký theo cột, không nơi nhận
    out = await issued(admin, pid)
    assert await owner_val("SELECT kind FROM papers.documents WHERE id = %s", (pid,)) == "mau_xac_nhan_don_cv" and out["symbol"].endswith("/XNĐ-TV")


def test_a_default_record_that_needs_another_pack_waits_until_both_are_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rà Codex (OpenAI) 06/12 — P2: mẫu gói góp vào loại hồ sơ của gói KHÁC (vd giấy phí lập từ giao dịch BĐS). Bật gói góp TRƯỚC: dòng đó không thuộc kế
    hoạch (không cài hụt rồi ghi nhật ký "đã cài"); bật gói kia SAU: dòng tới đúng lúc đó — như mẫu quy trình bám đối tượng của gói khác."""
    rec = ("papers.create_template", "x.loai/mau_cho", {"starter": "x.loai/mau_cho", "only_new": True, "publish": True}, ("marketing",))
    monkeypatch.setitem(registry.PACKS[pack.PACK].__dict__, "records", (*registry.PACKS[pack.PACK].records, rec))
    base = registry.pack_closure({"base", pack.PACK})

    def planned(new: set[str], extra: set[str]) -> bool:
        return any(i.kind == "record" and i.key == "papers.create_template:x.loai/mau_cho" for i in presets.plan(new, base | extra, set()))

    assert not planned({pack.PACK}, set())                                  # bật gói góp, gói kia chưa bật ⇒ chờ
    assert planned(registry.pack_closure({"marketing"}), {*registry.pack_closure({"marketing"})})   # bật gói kia sau ⇒ dòng tới lúc đó
    assert planned({pack.PACK}, registry.pack_closure({"marketing"}))      # bật cùng lúc / bật gói góp sau
    assert not planned({"crm"}, registry.pack_closure({"marketing"}))       # gói khác bật — không phải việc của dòng này


async def test_a_pack_default_whose_record_kind_is_not_there_is_not_logged_as_installed(who: Who) -> None:
    """Mẫu gợi ý không có (loại hồ sơ của gói chưa bật / gói đã gỡ mẫu): lệnh báo không thấy kể cả khi cài bộ mặc định — bên cài ghi "chưa cài", không
    ghi nhật ký, lần sau thử lại (không trả ``added: False`` như mẫu đã có)."""
    admin = await who("admin")
    for extra in ({"only_new": True, "publish": True}, {}):
        r = await executor.run(admin, "papers.create_template", {"starter": "khong_co.loai/mau_nao", **extra})
        assert r.status == "not_found", r.status


async def test_a_new_pack_default_retires_the_old_default_only_when_the_company_never_edited_it(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rà Codex (OpenAI) 06/12 — một việc, một mẫu: giấy chuyển từ mẫu mặc định cũ sang mẫu mặc định mới (``replaces``). Mẫu cũ công ty chưa sửa ⇒ ngừng dùng
    khi cài mẫu mới; mẫu cũ công ty đã sửa (phiên bản 2) ⇒ giữ nguyên, không tự áp (ADR 0279, đã chốt 2)."""
    admin = await who("admin")
    await slip_template(admin)
    base = {"subject_kind": pack.ORDER, "layout": "official", "body": "# Đề nghị cũ\nĐơn {{order_code}}."}
    untouched = await ok(admin, "papers.create_template", **base, name="Đề nghị cũ chưa sửa", key="de_nghi_cu_a", publish=True)
    edited = await ok(admin, "papers.create_template", **base, name="Đề nghị cũ đã sửa", key="de_nghi_cu_b", publish=True)
    await ok(admin, "papers.save_template_version", template_id=str(edited["template_id"]), body="# Đề nghị riêng\nĐơn {{order_code}} của công ty.")
    new = {**pack.FEE_STARTER, "key": "de_nghi_moi", "series": "", "replaces": ["de_nghi_cu_a", "de_nghi_cu_b", "khong_co_ma_nay"]}
    monkeypatch.setattr(pack, "FEE_STARTERS", [pack.FEE_STARTER, new])
    got = await ok(admin, "papers.create_template", starter=f"{pack.ORDER}/de_nghi_moi", only_new=True, publish=True)
    assert got["added"] is True and got["retired"] == ["Đề nghị cũ chưa sửa"]
    active = {k: await owner_val("SELECT active FROM papers.templates WHERE tenant_id = %s AND key = %s", (admin.tenant_id, k))
              for k in ("de_nghi_cu_a", "de_nghi_cu_b", "de_nghi_moi")}
    assert active == {"de_nghi_cu_a": False, "de_nghi_cu_b": True, "de_nghi_moi": True}
    # giấy đã lập từ mẫu cũ không đổi; mẫu cũ bật lại được (ngừng dùng, không xoá)
    await ok(admin, "papers.set_template_active", template_id=str(untouched["template_id"]), active=True)
    # người tự chọn mẫu gợi ý ở form (không phải bộ mặc định) ⇒ không ngừng dùng mẫu nào
    again = await ok(admin, "papers.create_template", starter=f"{pack.ORDER}/de_nghi_moi", key="de_nghi_moi_hai")
    assert again["retired"] == [] and await owner_val("SELECT active FROM papers.templates WHERE tenant_id = %s AND key = 'de_nghi_cu_a'", (admin.tenant_id,))


