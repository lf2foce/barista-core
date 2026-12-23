"""Tài liệu từ nguồn ngoài (Google Drive) — quyền = quyền ở nguồn VÀ kệ nội bộ. Giả lập bộ đồng bộ: thu hồi quyền, chuyển thư mục
(quyền kế thừa đổi), đổi thành viên nhóm. Mọi khẳng định chạy qua kb.search như người / trợ lý thật."""

import uuid
from typing import Any

from barista.kernel import executor
from barista.kernel.principal import system_principal
from tests.conftest import Who, q


async def _sync(tenant: Any, op: str, **inp: Any) -> None:
    r = await executor.run(system_principal(tenant), op, inp)
    assert r.status == "ok", r.error


async def _finds(p, word: str) -> bool:
    return bool((await q(p, "kb.search", q=word))["rows"])


async def test_source_permission_and_shelf_both_required(who: Who) -> None:
    acc, gd, sale1, sale2 = await who("ketoan"), await who("giamdoc"), await who("sale1"), await who("sale2")
    t = acc.tenant_id
    await _sync(t, "admin.sync_groups", groups={"ketoan-team@sanmau.demo": [acc.email]})
    await _sync(t, "kb.sync_external", external_id="drive-A", title="Bảng đối soát nội bộ QQX1", body="Số liệu QQX1 nội bộ.",
                shelf="finance", acl=[{"type": "group", "principal": "ketoan-team@sanmau.demo"}])
    await _sync(t, "kb.sync_external", external_id="drive-B", title="Hợp đồng riêng ZZY2", body="Điều khoản ZZY2.",
                shelf="common", acl=[{"type": "user", "principal": sale1.email}])

    assert await _finds(acc, "QQX1")
    assert not await _finds(gd, "QQX1"), "giám đốc đọc được kệ kế toán nhưng KHÔNG được chia sẻ trên Drive ⇒ không thấy"
    assert await _finds(sale1, "ZZY2")
    assert not await _finds(sale2, "ZZY2"), "kệ chung không cấp rộng hơn quyền chia sẻ ở nguồn"
    assert await _finds(sale1.as_agent(), "ZZY2") and not await _finds(sale2.as_agent(), "ZZY2")  # trợ lý y như người

    # thu hồi chia sẻ ở nguồn ⇒ lần tìm kế tiếp đã không còn (trước khi nội dung tới model)
    await _sync(t, "kb.sync_external", external_id="drive-B", title="Hợp đồng riêng ZZY2", body="Điều khoản ZZY2.", shelf="common", acl=[])
    assert not await _finds(sale1, "ZZY2")

    # đổi thành viên nhóm ⇒ mất quyền theo
    await _sync(t, "admin.sync_groups", groups={"ketoan-team@sanmau.demo": []})
    assert not await _finds(acc, "QQX1")

    # chuyển thư mục: quyền kế thừa mới = cả tên miền — vẫn phải qua kệ: giám đốc / kế toán thấy, sale (không có kệ kế toán) không
    await _sync(t, "kb.sync_external", external_id="drive-A", title="Bảng đối soát nội bộ QQX1", body="Số liệu QQX1 nội bộ.",
                shelf="finance", acl=[{"type": "domain", "principal": "sanmau.demo"}])
    assert await _finds(gd, "QQX1") and await _finds(acc, "QQX1") and not await _finds(sale1, "QQX1")

    # xoá ở nguồn ⇒ xoá luôn
    await _sync(t, "kb.drop_external", external_ids=["drive-A"])
    assert not await _finds(gd, "QQX1")


async def test_rights_or_title_change_without_reading_the_file_again(who: Who) -> None:
    """Chỉ quyền / kệ / tên đổi ⇒ bộ kết nối gửi không kèm nội dung: kho giữ chữ và đoạn cắt đang có."""
    acc, word = await who("ketoan"), f"RRW{uuid.uuid4().hex[:6]}"
    t, doc = acc.tenant_id, f"drive-{word}"
    mine = [{"type": "user", "principal": acc.email}]
    r = await executor.run(system_principal(t), "kb.sync_external", {"external_id": doc, "title": "Quy chế", "acl": mine})
    assert r.status == "not_found", "lần đầu phải có nội dung"
    await _sync(t, "kb.sync_external", external_id=doc, title="Quy chế", body=f"Điều khoản {word}.", acl=mine)
    first = (await q(acc, "kb.search", q=word))["rows"][0]

    await _sync(t, "kb.sync_external", external_id=doc, title="Quy chế", acl=[])
    assert not await _finds(acc, word), "bỏ chia sẻ có hiệu lực dù không gửi lại nội dung"
    await _sync(t, "kb.sync_external", external_id=doc, title="Quy chế", acl=mine)
    again = (await q(acc, "kb.search", q=word))["rows"][0]
    assert again["id"] == first["id"], "đoạn cắt giữ nguyên, không cắt và nhúng lại"
    await _sync(t, "kb.sync_external", external_id=doc, title=f"Quy chế mới {word}B", acl=mine)
    assert await _finds(acc, f"{word}B"), "đổi tên ⇒ tìm được bằng tên mới"


async def test_synced_copy_is_read_only_and_links_to_the_original(who: Who) -> None:
    boss, word = await who("giamdoc"), f"LLK{uuid.uuid4().hex[:6]}"
    url = f"https://docs.google.com/document/d/{word}/edit"
    await _sync(boss.tenant_id, "kb.sync_external", external_id=word, title=f"Quy trình {word}", body="Bước một.", url=url, source="Google Drive › Vận hành",
                acl=[{"type": "user", "principal": boss.email}])
    row = next(r for r in (await q(boss, "kb.documents"))["rows"] if word in r["title"])
    page = await q(boss, "kb.document", document_id=str(row["id"]))
    assert page["external"] == {"title": "Mở trong Google Drive", "url": url} and "nguồn: Google Drive › Vận hành" in page["subtitle"]
    assert not page.get("actions"), "không có nút thay bản / đặt hiệu lực: tệp đúng nằm ở Drive"
    doc = {"document_id": str(row["id"])}
    for command, inp in (("kb.delete_document", doc), ("kb.set_validity", doc), ("kb.update_document", {**doc, "title": "Khác"}),
                         ("kb.attach_original", {**doc, "filename": "a.pdf", "content_type": "application/pdf", "data_b64": "YQ=="})):
        r = await executor.run(boss, command, inp)
        assert r.status == "invalid" and "đồng bộ từ Google Drive" in (r.error or ""), (command, r.status, r.error)
    bad = await executor.run(system_principal(boss.tenant_id), "kb.sync_external", {"external_id": f"{word}x", "title": "x", "body": "x", "url": "javascript:alert(1)"})
    assert bad.status == "invalid", "chỉ nhận link https"


async def test_people_cannot_write_external_documents(who: Who) -> None:
    r = await executor.run(await who("giamdoc"), "kb.sync_external", {"external_id": "x", "title": "x", "body": "x"})
    assert r.status == "not_found"  # thao tác nội bộ — chỉ bộ đồng bộ (quyền hệ thống)
