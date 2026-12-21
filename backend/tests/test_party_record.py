"""ADR 0270 mục C — người / tổ chức là hồ sơ trung tâm: giấy tờ tuỳ thân + địa chỉ có loại ở danh mục (riêng tư theo tài nguyên ``parties.identity``), ngày
sinh / email của khách MỘT nguồn ở danh mục (crm không còn cột chép), SĐT chính + tên của khách ở crm là khoá tra cứu được khớp theo danh mục cho MỌI đường
ghi liên hệ."""

import hashlib
import uuid
from datetime import timedelta
from typing import Any

from barista.db import db
from barista.kernel import events, executor
from barista.kernel.clock import today
from barista.kernel.executor import core_ctx
from barista.kernel.principal import system_principal
from tests.conftest import fresh_phone, ok, owner_val, q


def _tag() -> str:
    return uuid.uuid4().hex[:6]


async def _customer(cid: Any) -> dict[str, Any]:
    return await owner_val("SELECT jsonb_build_object('name', name, 'phone', phone, 'party', party_id) FROM crm.customers WHERE id = %s", (cid,))


async def _system(tid: Any, module: str, op: str, **inp: Any) -> Any:
    """Gọi một hợp đồng nội bộ như module ``module`` gọi (quyền hệ thống) rồi đẩy sự kiện đi."""
    sp = system_principal(tid)
    async with db.tenant_tx(sp) as conn:
        cx = core_ctx(conn, sp, module=module)
        out = await cx.call_system(op, **inp)
        await executor.flush_events(conn, sp, cx.events)
    await events.drain()
    return out


def _titles(page: dict[str, Any], block: str) -> list[str]:
    return [i["title"] for b in page["blocks"] if b.get("type") == "list" and b.get("title") == block for i in b["items"]]


async def test_identity_papers_and_typed_addresses_live_on_the_person_and_are_private(who: Any) -> None:
    admin, director, accountant, sale = await who("admin"), await who("giamdoc"), await who("ketoan"), await who("sale1")
    made = await ok(sale, "crm.create_lead", name=f"Khách giấy tờ {_tag()}", phone=fresh_phone(), offering_code="HSR")
    pid = (await _customer(made["customer_id"]))["party"]
    number = "001088" + f"{uuid.uuid4().int % 10**6:06d}"
    await ok(admin, "parties.save_id_document", party_id=pid, kind="national_id", number=f" {number[:6]} {number[6:]} ", issued_on="2021-05-10",
             issued_by="Cục Cảnh sát QLHC về TTXH")
    await ok(admin, "parties.save_id_document", party_id=pid, kind="national_id", number=number, expires_on="2046-05-10")   # cùng số ⇒ bổ sung, không thêm dòng
    await ok(admin, "parties.save_id_document", party_id=pid, kind="passport", number="b 1234567")
    assert await owner_val("SELECT array_agg(kind || ':' || number || ':' || coalesce(issued_on::text, '') || ':' || coalesce(expires_on::text, '') ORDER BY kind) "
                           "FROM parties.id_documents WHERE party_id = %s", (pid,)) == [f"national_id:{number}:2021-05-10:2046-05-10", "passport:B1234567::"]
    assert (await executor.run(admin, "parties.save_id_document", {"party_id": pid, "kind": "national_id", "number": "12ab"})).status == "invalid"
    ward = (await q(admin, "core.locations", level="ward", code="00070"))["items"][0]
    location = {"province_code": "01", "ward_ref": ward["ref"]}
    await ok(admin, "parties.save_address", party_id=pid, kind="permanent", address="Số 1 phố Mẫu", **location)
    await ok(admin, "parties.save_address", party_id=pid, kind="permanent", address="Số 2 phố Mẫu", **location)
    await ok(admin, "parties.save_address", party_id=pid, kind="contact", address="Toà Mẫu", **location)
    await ok(admin, "parties.set_tax_code", party_id=pid, tax_code="8000000" + f"{uuid.uuid4().int % 1000:03d}")
    page = await q(admin, "parties.person", party_id=pid)
    assert any(number in t for t in _titles(page, "Định danh")) and any("Mã số thuế" in t for t in _titles(page, "Định danh"))
    assert _titles(page, "Địa chỉ") == ["Liên hệ: Toà Mẫu, Phường Hoàn Kiếm, Thành phố Hà Nội", "Thường trú: Số 2 phố Mẫu, Phường Hoàn Kiếm, Thành phố Hà Nội"]
    assert {"parties.save_id_document", "parties.save_address", "parties.set_tax_code"} <= {a["command"] for a in page["actions"]}

    # giám đốc có parties.identity CHỈ ĐỌC (mặc định 29/11/2026) ⇒ thấy số giấy tờ / địa chỉ nhưng không có nút ghi, lệnh ghi bị từ chối
    seen = await q(director, "parties.person", party_id=pid)
    assert number in str(seen) and "Số 2 phố Mẫu" in str(seen)
    assert "parties.save_id_document" not in {a["command"] for a in seen["actions"]}
    assert (await executor.run(director, "parties.save_id_document", {"party_id": pid, "kind": "passport", "number": "C7654321"})).status == "denied"
    # sales admin (vai lập hợp đồng) đọc và sửa được — quyền khai ở VAI (29/11/2026)
    sa = await who("salesadmin")
    async with db.tenant_tx(sa) as conn:   # không có quyền Danh bạ cả công ty ⇒ không mở trang người; giấy tờ thấy được ở tầng DB (hồ sơ giao dịch đọc qua đó)
        assert (await (await conn.execute("SELECT count(*) AS n FROM parties.id_documents WHERE party_id = %s", (pid,))).fetchone() or {})["n"] == 2
    assert sa.can("parties.identity", "manage")   # sửa trên hồ sơ giao dịch (hợp đồng hẹp của gói ngành); trang người của Danh bạ cần thêm quyền Danh bạ
    # riêng tư: kế toán (có quyền danh mục) và sale không có parties.identity — kiểm ở tầng DB ngay dưới
    for p in (accountant, sale):   # RLS ở DB: bảng con không trả dòng nào cho người thiếu quyền, kể cả kế toán có quyền danh mục
        async with db.tenant_tx(p) as conn:
            assert (await (await conn.execute("SELECT count(*) AS n FROM parties.id_documents")).fetchone() or {})["n"] == 0
            assert (await (await conn.execute("SELECT count(*) AS n FROM parties.addresses")).fetchone() or {})["n"] == 0
        assert (await executor.run(p, "parties.save_id_document", {"party_id": pid, "kind": "passport", "number": "C7654321"})).status == "denied"
    # số giấy tờ không vào nhật ký thao tác
    assert await owner_val("SELECT count(*) FROM core.audit_log WHERE command = 'parties.save_id_document' AND input::text LIKE %s", (f"%{number}%",)) == 0

    doc = await owner_val("SELECT id FROM parties.id_documents WHERE party_id = %s AND kind = 'passport'", (pid,))
    await ok(admin, "parties.remove_id_document", document_id=doc)
    await ok(admin, "parties.remove_address", party_id=pid, kind="contact")
    assert await owner_val("SELECT count(*) FROM parties.id_documents WHERE party_id = %s", (pid,)) == 1
    assert await owner_val("SELECT array_agg(kind) FROM parties.addresses WHERE party_id = %s", (pid,)) == ["permanent"]


async def test_a_module_reads_and_writes_identity_facts_of_the_person_on_its_record(who: Any) -> None:
    """Hợp đồng hẹp cho module soạn giấy tờ: đọc giấy tờ hiện hành / địa chỉ / mã số thuế, ghi lại điều người soạn điền — tờ sau không hỏi lại."""
    sale = await who("sale1")
    made = await ok(sale, "crm.create_lead", name=f"Khách hồ sơ {_tag()}", phone=fresh_phone(), offering_code="HSR")
    pid, tid = (await _customer(made["customer_id"]))["party"], sale.tenant_id
    assert await _system(tid, "papers", "parties.identity_facts", party_id=pid) == {"documents": {}, "addresses": {}, "tax_code": ""}
    old, new = "001090" + f"{uuid.uuid4().int % 10**6:06d}", "001091" + f"{uuid.uuid4().int % 10**6:06d}"
    await _system(tid, "papers", "parties.note_identity", party_id=pid, document={"kind": "national_id", "number": old}, source="papers")
    await _system(tid, "papers", "parties.note_identity", party_id=pid, document={"kind": "national_id", "number": new, "issued_by": "CA Hà Nội"},
                  address_kind="permanent", address="Số 3 phố Mẫu, Hà Nội", source="papers")
    facts = await _system(tid, "papers", "parties.identity_facts", party_id=pid)
    assert facts["documents"]["national_id"]["number"] == new and facts["documents"]["national_id"]["issued_by"] == "CA Hà Nội"   # giấy ghi sau cùng là hiện hành
    assert facts["addresses"] == {"permanent": "Số 3 phố Mẫu, Hà Nội"}
    assert await owner_val("SELECT count(*) FROM parties.id_documents WHERE party_id = %s AND source = 'papers'", (pid,)) == 2


async def test_new_addresses_use_the_current_pair_and_keep_the_recorded_text(who: Any) -> None:
    admin, sale = await who("admin"), await who("sale1")
    made = await ok(sale, "crm.create_lead", name=f"Khách địa chỉ {_tag()}", phone=fresh_phone(), offering_code="HSR")
    pid, tid = (await _customer(made["customer_id"]))["party"], admin.tenant_id
    original = "Số 3 phố Mẫu, Hàng Bạc, Hoàn Kiếm, Hà Nội"
    await _system(tid, "papers", "parties.note_identity", party_id=pid, address_kind="permanent", address=original, source="papers")
    assert "Chưa đối chiếu" in str(await q(admin, "parties.person", party_id=pid))
    data = {"party_id": pid, "address": "Số 3  phố Mẫu"}
    found = await q(admin, "core.locations", level="ward", code="00070")
    ref = found["items"][0]["ref"]
    for pair in ({}, {"province_code": "", "ward_ref": ref}, {"province_code": "79", "ward_ref": ref},
                 {"province_code": "01", "ward_ref": "x/123456"}, {"province_code": "01", "ward_ref": "00070"}, {"province_code": "01", "ward_ref": "2025-01-01/00070"},
                 {"province_code": "01", "ward_ref": ref, "as_of": "2026-09-20"}):
        assert (await executor.run(admin, "parties.save_address", {**data, **pair})).status == "invalid"
    assert await owner_val("SELECT address FROM parties.addresses WHERE party_id=%s", (pid,)) == original
    await ok(admin, "parties.save_address", **data, province_code="01", ward_ref=ref)
    await _system(tid, "papers", "parties.note_identity", party_id=pid, address_kind="permanent", address="Một dòng từ giấy cũ", source="papers")
    row = await owner_val("SELECT to_jsonb(a) FROM parties.addresses a WHERE party_id=%s", (pid,))
    assert (row["country"], row["province_code"], row["ward_code"], row["location_as_of"]) == ("VN", "01", "00070", ref.split("/")[0])
    assert row["address_detail"] == "Số 3 phố Mẫu" and row["original_address"] == original
    assert row["address"] == "Số 3 phố Mẫu, Phường Hoàn Kiếm, Thành phố Hà Nội"
    assert (await _system(tid, "papers", "parties.identity_facts", party_id=pid))["addresses"] == {"permanent": row["address"]}
    page = str(await q(admin, "parties.person", party_id=pid))
    assert "Mã 00070" in page and original in page and "Cần đối chiếu lại" not in page


async def test_birthday_has_one_home_and_is_never_overwritten_from_crm(who: Any) -> None:
    sale, admin = await who("sale1"), await who("admin")
    cols = set(await owner_val("SELECT array_agg(column_name::text) FROM information_schema.columns WHERE table_schema = 'crm' AND table_name = 'customers'"))
    assert not cols & {"birthday", "email"} and {"name", "phone", "party_id"} <= cols
    assert await owner_val("SELECT count(*) FROM information_schema.columns WHERE table_schema = 'core' AND table_name = 'users' AND column_name = 'birthday'") == 0
    born = (today() + timedelta(days=3)).replace(year=1990)
    phone, email = fresh_phone(), f"khach-{_tag()}@vi-du.demo"
    made = await ok(sale, "crm.create_lead", name=f"Khách sinh nhật {_tag()}", phone=phone, email=email, birthday=born.isoformat(), offering_code="HSR")
    pid = (await _customer(made["customer_id"]))["party"]
    assert await owner_val("SELECT born_on FROM parties.birth_dates WHERE party_id = %s", (pid,)) == born
    assert await owner_val("SELECT value FROM parties.identifiers WHERE party_id = %s AND kind = 'email'", (pid,)) == email
    rows = (await q(sale, "crm.reminders"))["rows"]
    mine = [r for r in rows if r["id"] == f"b-{made['customer_id']}"]
    assert len(mine) == 1 and mine[0]["kind"] == "birthday" and mine[0]["detail"] == f"Sinh nhật ({born:%d/%m})" and str(born.year) not in str(mine[0])
    # sale khác không thấy khách đó ⇒ không có dòng nhắc (danh mục chỉ trả mã + ngày sinh nhật; crm lọc bằng RLS của người xem)
    assert not [r for r in (await q(await who("sale3"), "crm.reminders"))["rows"] if r["id"] == f"b-{made['customer_id']}"]
    # nhập lại khách với ngày sinh khác: ngày đã ghi KHÔNG bị đè (tuổi quyết định ai phải đồng ý thay trẻ — ADR 0112), có cảnh báo
    again = await ok(sale, "crm.create_lead", name="Tên gõ lại", phone=phone, birthday="2015-01-01", offering_code="DTP")
    assert "Ngày sinh" in again["warning"] and await owner_val("SELECT born_on FROM parties.birth_dates WHERE party_id = %s", (pid,)) == born
    await ok(admin, "parties.set_birth_date", party_id=pid, born_on="1991-02-03")                          # người có quyền Liên hệ sửa ở danh mục
    assert not [r for r in (await q(sale, "crm.reminders"))["rows"] if r["id"] == f"b-{made['customer_id']}"]


async def test_customer_name_and_main_phone_follow_every_write_path_of_the_directory(who: Any) -> None:
    sale, admin = await who("sale1"), await who("admin")
    tid = sale.tenant_id
    zalo = f"zalo-{_tag()}"
    made = await ok(sale, "crm.create_lead", name=f"Khách khoá {_tag()}", contact_kind="zalo", contact_value=zalo, offering_code="HSR")
    cid = made["customer_id"]
    pid = (await _customer(cid))["party"]
    assert (await _customer(cid))["phone"] is None

    # 1. đổi tên ở danh mục ⇒ tên khách (khoá tìm theo tên) theo, và crm báo tiếp cho module giữ tên khách trên đối tượng của nó
    renamed = f"Khách đổi tên {_tag()}"
    await ok(admin, "parties.update", party_id=pid, display_name=renamed)
    await events.drain()
    assert (await _customer(cid))["name"] == renamed
    assert await owner_val("SELECT count(*) FROM core.events WHERE type = 'crm.customer_renamed' AND payload ->> 'customer_id' = %s", (str(cid),)) == 1

    # 2. thêm SĐT ở danh mục ⇒ thành số chính của khách chưa có số
    first, second = fresh_phone(), fresh_phone()
    await ok(admin, "parties.add_identifier", party_id=pid, kind="phone", value=first)
    await events.drain()
    assert (await _customer(cid))["phone"] == first
    # 3. thêm số thứ hai: số chính giữ nguyên
    await ok(admin, "parties.add_identifier", party_id=pid, kind="phone", value=second)
    await events.drain()
    assert (await _customer(cid))["phone"] == first
    # 4. bỏ số chính ở danh mục ⇒ khách chuyển sang số còn lại; bỏ nốt ⇒ khách không còn số (không giữ số đã bỏ)
    await ok(admin, "parties.remove_identifier", party_id=pid, kind="phone", value=first)
    await events.drain()
    assert (await _customer(cid))["phone"] == second
    await ok(admin, "parties.remove_identifier", party_id=pid, kind="phone", value=second)
    await events.drain()
    assert (await _customer(cid))["phone"] is None
    # sự kiện chỉ mang mã người + loại liên hệ, không mang số
    assert await owner_val("SELECT count(*) FROM core.events WHERE type = 'parties.contact_changed' AND (payload::text LIKE %s OR payload::text LIKE %s)",
                           (f"%{first}%", f"%{second}%")) == 0

    # 5. tìm-hoặc-tạo từ module khác gắn thêm số cho người ĐÃ CÓ (khớp theo Zalo) ⇒ khách nhận số
    third = fresh_phone()
    got = await _system(tid, "crm", "parties.ensure_person", name="Không quan trọng", identifiers=[{"kind": "zalo", "value": zalo}, {"kind": "phone", "value": third}])
    assert str(got["party_id"]) == pid and got["created"] is False and (await _customer(cid))["phone"] == third
    # 6. thêm liên hệ cho khách qua hợp đồng nội bộ (crm.add_contact dùng) cũng phát sự kiện
    await ok(admin, "parties.remove_identifier", party_id=pid, kind="phone", value=third)
    await events.drain()
    fourth = fresh_phone()
    await _system(tid, "crm", "parties.attach_contact", party_id=pid, kind="phone", value=fourth, source="crm")
    assert (await _customer(cid))["phone"] == fourth

    # 7. gộp / tách định danh: khách chưa có số nhận số của định danh được gộp vào; tách ra thì trả lại
    lone = await ok(sale, "crm.create_lead", name=f"Khách chưa số {_tag()}", contact_kind="zalo", contact_value=f"zalo-{_tag()}", offering_code="HSR")
    lone_pid = (await _customer(lone["customer_id"]))["party"]
    other = (await ok(admin, "parties.create", display_name=f"Người có số {_tag()}", kind="person"))["party_id"]
    fifth = fresh_phone()
    await ok(admin, "parties.add_identifier", party_id=other, kind="phone", value=fifth)
    await ok(admin, "parties.merge", party_id=lone_pid, into_party_id=other)
    await events.drain()
    assert (await _customer(lone["customer_id"]))["phone"] == fifth
    await ok(admin, "parties.unmerge", party_id=lone_pid)
    await events.drain()
    assert (await _customer(lone["customer_id"]))["phone"] is None


async def test_ad_match_keys_hash_the_current_contacts(who: Any) -> None:
    sale, admin = await who("sale1"), await who("admin")
    phone, email = fresh_phone(), f"bam-{_tag()}@vi-du.demo"
    made = await ok(sale, "crm.create_lead", name=f"Khách băm {_tag()}", phone=phone, email=email, offering_code="HSR")
    pid = (await _customer(made["customer_id"]))["party"]

    def sha(text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()

    keys = await _system(sale.tenant_id, "mkt", "crm.lead_match_keys", lead_id=made["lead_id"])
    assert keys == {"email_sha256": sha(email), "phone_sha256": sha(phone[1:]), "phone_e164_sha256": sha(phone)}
    new_mail = f"moi-{_tag()}@vi-du.demo"
    await ok(admin, "parties.remove_identifier", party_id=pid, kind="email", value=email)
    await ok(admin, "parties.add_identifier", party_id=pid, kind="email", value=new_mail.upper())
    await events.drain()
    keys = await _system(sale.tenant_id, "mkt", "crm.lead_match_keys", lead_id=made["lead_id"])
    assert keys["email_sha256"] == sha(new_mail) and keys["phone_sha256"] == sha(phone[1:])               # email đã đổi ở danh mục ⇒ dấu băm theo ngay


async def test_a_person_is_a_record_only_people_with_contact_rights_can_open(who: Any) -> None:
    admin, accountant = await who("admin"), await who("ketoan")
    pid = (await ok(admin, "parties.create", display_name=f"Người hồ sơ {_tag()}", kind="person"))["party_id"]
    for p, seen in ((admin, True), (accountant, False)):   # kế toán có quyền DANH MỤC (chọn bên nhận tiền) nhưng không đọc liên hệ ⇒ hồ sơ người không mở cho họ
        async with db.tenant_tx(p) as conn:
            assert (await (await conn.execute("SELECT core.subject_visible('parties.party', %s) AS ok", (pid,))).fetchone() or {})["ok"] is seen
    log = await owner_val("SELECT jsonb_agg(jsonb_build_object('k', subject_kind, 'i', subject_id)) FROM core.audit_log WHERE command = 'parties.create' AND subject_id = %s",
                          (pid,))
    assert log == [{"k": "parties.party", "i": str(pid)}]                                                # lệnh của danh mục mang khoá hồ sơ (mục A)
