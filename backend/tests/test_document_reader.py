"""ADR 0299. Cùng một người ở Tệp và ở trợ lý. Kiểm cả lần dùng lại một mã đã biết."""
# ruff: noqa: F811 — dùng lại công ty Word và chia sẻ
import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart

from barista import docread, seed
from barista.agent import chat
from barista.kernel import convert, executor, registry, sharing
from tests.conftest import Who, ok, owner_val, q
from tests.test_assistant import _turn, call
from tests.test_record_files import _attached
from tests.test_sharing import open_links, who  # noqa: F401
from tests.test_sharing_shelf import _typed
from tests.test_talk_daily import _lead
from tests.test_talk_files import _file, _room

PDF = (Path(docread.__file__).parent / "fixtures/bang-gia.pdf").read_bytes()


async def _find(p: Any, tag: str, **args: Any) -> list[dict[str, Any]]:
    return list((await q(p.as_agent(), "core.find_documents", q=tag, **args))["documents"])


def _ref(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r[k] for k in ("id", "kind", "version")}


async def test_working_copy_and_only_current_policy(who: Who) -> None:
    boss, other = await who("giamdoc"), await who("sale1")
    title = f"Quy chế {uuid.uuid4().hex[:8]}"
    word = await _typed(boss, title, "Trợ cấp đi lại 500 nghìn đồng.")
    row, = await _find(boss, title)
    ref = _ref(row)
    assert row["scope"] == "mine" and row["id"] == word["id"]
    assert not await _find(other, title)
    assert (await executor.query(other.as_agent(), "core.read_document", ref)).status == "not_found"
    got = await q(boss.as_agent(), "core.read_document", **ref, quote="Trợ cấp đi lại 500 nghìn đồng.")
    assert got["verified"] and got["source"]["title"] == title and got["page"] is None
    assert (await executor.query(boss.as_agent(), "core.read_document", {**ref, "quote": "Trợ cấp đi lại 600 nghìn đồng."})).status == "invalid"
    made = await ok(boss, "kb.publish_document", **word, shelf="common")
    await ok(boss, "word.rename", document_id=word["id"], title=title + " sửa")
    assert (await executor.query(boss.as_agent(), "core.read_document", ref)).status == "conflict"
    assert not await _find(other, title)
    assert (await executor.query(other.as_agent(), "core.read_document", {**ref, "kind": "kb.document", "id": made["document_id"]})).status == "invalid"
    assert str(made["document_id"]) in str(await q(other.as_agent(), "kb.search", q=title))


async def test_shared_view_only_then_revoked(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    a, b, c = await who("sale1"), await who("sale2"), await who("sale3")
    tag = uuid.uuid4().hex[:8]
    doc = await _typed(a, tag, "PRIVATE_ORIGINAL")
    await ok(a, "core.share_document", **doc, emails=[b.email], note="PRIVATE_NOTE")
    row, = await _find(b, tag)
    assert row["scope"] == "shared" and "PRIVATE" not in str(row)
    ref = _ref(row)

    async def view(*_: Any) -> bytes:
        return PDF

    monkeypatch.setattr(convert, "to_pdf", view)
    assert not await _find(c, tag)
    assert (await executor.query(c.as_agent(), "core.read_document", ref)).status == "not_found"
    agent = b.as_agent()
    got = await q(agent, "core.read_document", **ref, find="A-0610")
    assert "A-0610" in got["text"] and got["page"] == 1 and got["pages"] == 2 and got["partial"]
    assert "PRIVATE" not in str(got) and "data_b64" not in str(got)
    assert (await q(agent, "core.read_document", **ref, page=2))["page"] == 2
    for query, args in (("word.document_copy", {"document_id": ref["id"]}), ("core.document_original", doc), ("core.document_access", doc)):
        assert (await executor.query(agent, query, args)).status == "denied"
    share = (await q(a, "core.document_people", **doc))["inside"][0]
    await ok(a, "core.unshare_document", share_id=share["id"])
    assert not await _find(b, tag)
    assert (await executor.query(agent, "core.read_document", ref)).status == "not_found"


async def test_revoked_during_render_drops_the_result(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    a, b = await who("sale1"), await who("sale2")
    tag = uuid.uuid4().hex[:8]
    doc = await _typed(a, tag)
    await ok(a, "core.share_document", **doc, emails=[b.email])
    ref = _ref((await _find(b, tag))[0])
    share = (await q(a, "core.document_people", **doc))["inside"][0]

    async def revoke(*_: Any) -> bytes:
        await ok(a, "core.unshare_document", share_id=share["id"])
        return PDF

    monkeypatch.setattr(convert, "to_pdf", revoke)
    result = await executor.query(b.as_agent(), "core.read_document", ref)
    assert result.status == "not_found" and not result.output


async def test_chat_member_and_recalled_message(who: Who) -> None:
    a, b, c = await who("admin"), await who("sale2"), await who("sale3")
    name = uuid.uuid4().hex[:8] + ".pdf"
    room = await _room(a, b)
    mid = await _file(a, room, name, PDF)
    row, = await _find(b, name)
    ref = _ref(row)
    assert row["scope"] == "chat"
    assert "A-0610" in (await q(b.as_agent(), "core.read_document", **ref))["text"]
    assert not await _find(c, name)
    await ok(a, "talk.remove_member", room_id=room["subject_id"], person=b.email)
    assert not await _find(b, name)
    assert (await executor.query(b.as_agent(), "core.read_document", ref)).status == "not_found"
    await ok(a, "talk.recall_message", message_id=mid)
    assert (await executor.query(a.as_agent(), "core.read_document", ref)).status == "not_found"


async def test_record_keeps_its_own_rights(who: Who, demo: dict[str, Any]) -> None:
    a, b = await who("sale1"), await who("sale3")
    name = uuid.uuid4().hex[:8] + ".pdf"
    subject = await _lead(a)
    rid = await _attached(a, subject, PDF, name=name)
    row, = await _find(a, name, scope="record")
    assert row["id"] == rid
    ref = _ref(row)
    assert "A-0610" in (await q(a.as_agent(), "core.read_document", **ref))["text"]
    assert not await _find(b, name)
    outsider = await seed.who(demo["tenant"], "admin", seed.DOMAIN)
    assert outsider.tenant_id != a.tenant_id and not await _find(outsider, name)
    assert (await executor.query(outsider.as_agent(), "core.read_document", ref)).status == "not_found"
    assert (await executor.query(outsider, "core.document_excerpt", ref)).status == "not_found"
    await ok(a, "core.remove_file", record_file_id=rid)
    assert (await executor.query(a.as_agent(), "core.read_document", ref)).status == "not_found"


async def test_only_two_bounded_tools_and_no_replay_of_raw_results(who: Who) -> None:
    p = await who("sale1")
    tools = {op.name for op, _ in await chat.catalog(p)}
    assert {"core.find_documents", "core.read_document"} <= tools
    assert not tools.intersection({"core.shared_with_me", "core.document_access", "core.document_page", "core.share_document", "core.make_open_link",
                                   "kb.publish_document", "talk.file", "word.file", *[d.copy for d in registry.DOCUMENTS.values()]})
    packed = chat._pack([ModelResponse(parts=[ToolCallPart("core__read_document", {"quote": "PRIVATE_QUOTE"})]),
                         ModelRequest(parts=[ToolReturnPart("core__read_document", {"text": "PRIVATE_RESULT"})])])
    assert "PRIVATE" not in json.dumps(packed)


async def test_assistant_source_reopens_exact_quote_and_checks_access_again(who: Who) -> None:
    a, b = await who("admin"), await who("sale1")
    tag = uuid.uuid4().hex[:8]
    room = await _room(a, b)
    msg = await _file(a, room, tag + ".pdf", PDF)
    ref = _ref((await _find(b, tag))[0])
    text = (await q(b.as_agent(), "core.read_document", **ref))["text"]
    quote = text.strip()[:42].strip()
    out, events, model = await _turn(b, "Tìm trong trao đổi và kiểm bản " + tag, [
        [call("core.find_documents", q=tag, scope="chat")],
        [call("core.read_document", **ref, quote=quote)],
        "Đã kiểm câu trích.",
    ])
    assert {"core__find_documents", "core__read_document"} <= model.tools_seen[0]
    assert model.returns[-1]["data"]["verified"]
    card, = out["cards"]
    assert card["query"] == "core.document_excerpt" and quote not in str(events)
    link = card["page"]["blocks"][0]["items"][0]["open"]
    assert link["input"] == card["input"] and "quote" not in link["input"]
    page = await q(b, link["query"], **link["input"])
    assert page["blocks"][0]["text"] == quote and page["open"][0]["input"]["around"] == msg
    assert (await executor.query(b.as_agent(), link["query"], link["input"])).status == "denied"
    await ok(a, "talk.recall_message", message_id=msg)
    assert (await executor.query(b, link["query"], link["input"])).status == "not_found"


async def test_company_agent_deny_applies_to_the_sharer_and_render(who: Who) -> None:
    a, b = await who("sale1"), await who("sale2")
    tag = uuid.uuid4().hex[:8]
    doc = await _typed(a, tag)
    await ok(a, "core.share_document", **doc, emails=[b.email])
    refs = [_ref((await _find(p, tag))[0]) for p in (a, b)]
    for name in ("word.*", "word.document_copy"):
        await owner_val("INSERT INTO core.agent_policies (tenant_id, command, mode) VALUES (%s, %s, 'deny') RETURNING 1", (a.tenant_id, name))
        try:
            for p, ref in zip((a, b), refs, strict=True):
                if name == "word.*":
                    assert not await _find(p, tag)
                assert (await executor.query(p.as_agent(), "core.read_document", ref)).status in ("not_found", "denied")
            assert (await q(a, "core.read_document", **refs[0]))["text"]
        finally:
            await owner_val("DELETE FROM core.agent_policies WHERE tenant_id = %s AND command = %s RETURNING 1", (a.tenant_id, name))


async def test_disabled_editor_and_locked_archive(who: Who, open_links: Any) -> None:
    admin, a = await who("admin"), await who("sale1")
    tag = uuid.uuid4().hex[:8]
    await _typed(a, tag)
    ref = _ref((await _find(a, tag))[0])
    await ok(admin, "admin.set_pack", pack="word", enabled=False)
    try:
        old = await who("sale1")
        assert (await q(old.as_agent(), "core.read_document", **ref))["text"]
        assert not (await q(old, "core.document_excerpt", **ref))["open"]
        await open_links(sharing.KEEP, False)
        assert (await executor.query(old.as_agent(), "core.read_document", ref)).status == "denied"
        locked = await who("sale1")
        assert not await _find(locked, tag)
        assert (await executor.query(locked.as_agent(), "core.read_document", ref)).status == "not_found"
    finally:
        await open_links(sharing.KEEP, True)
        await ok(admin, "admin.set_pack", pack="word", enabled=True)


async def test_find_cursor_and_excerpt_budget(who: Who) -> None:
    p = await who("sale1")
    tag = uuid.uuid4().hex[:8]
    for n in range(5):
        await _typed(p, f"{tag} {n}", "Đầu " + "x" * 5000 + " cuối")
    one = await q(p.as_agent(), "core.find_documents", q=tag)
    after = one["next_by_scope"]["mine"]
    two = await _find(p, tag, scope="mine", after=after)
    assert len(two) == 1 and len({r["id"] for r in [*one["documents"], *two]}) == 5
    assert (await executor.query(p.as_agent(), "core.find_documents", {"q": tag, "scope": "chat", "after": after})).status == "invalid"
    ref = _ref(two[0])
    first = await q(p.as_agent(), "core.read_document", **ref)
    assert len(first["text"]) == 4000 and first["partial"]
    last = await q(p.as_agent(), "core.read_document", **ref, **first["next"])
    assert last["text"].endswith(" cuối") and last["next"] is None


async def test_same_title_different_draft_invalidates_the_citation(who: Who) -> None:
    p = await who("sale1")
    tag = uuid.uuid4().hex[:8]
    doc = await _typed(p, tag, "Khoản hỗ trợ ban đầu")
    before = _ref((await _find(p, tag))[0])
    ops = [{"op": "set", "id": "b0", "runs": [{"src": 0, "text": "Khoản hỗ trợ mới"}]}]
    saved = await ok(p, "word.autosave", document_id=doc["id"], base_version=1, session="nguon-thu", ops_json=json.dumps(ops))
    assert saved["version"] == 1
    assert (await executor.query(p, "core.document_excerpt", before)).status == "conflict"
    assert (await executor.query(p.as_agent(), "core.read_document", before)).status == "conflict"
    after = _ref((await _find(p, tag))[0])
    assert after["version"] != before["version"]
    assert "Khoản hỗ trợ mới" in (await q(p.as_agent(), "core.read_document", **after))["text"]


async def test_attended_authoring_can_request_local_settings_but_does_not_grant_a_tool(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mô phỏng lệnh soạn tài liệu cần thông tin mẫu của chính gói. Người dùng không thể yêu cầu prep đọc hộ một truy vấn tuỳ ý."""
    from dataclasses import replace

    a = await who("sale1")
    p = a.as_agent()
    op = registry.OPS["word.rename"]
    doc = await _typed(a, "Mẫu thử")
    args = {"document_id": doc["id"], "title": "Mẫu sau sửa"}

    async def prepare(prep: executor.Prep, inp: Any) -> Any:
        return await prep.query("word.letterhead")

    monkeypatch.setitem(registry.OPS, op.name, replace(op, agent="allow", prepare=prepare))
    assert (await executor.query(p, "word.letterhead")).status == "denied"
    assert (await executor.run(p, op.name, args, attended=False)).status == "denied"
    made = await executor.run(p, op.name, args, attended=True)
    assert made.ok, made.error
    await owner_val("INSERT INTO core.agent_policies (tenant_id, command, mode) VALUES (%s,'word.letterhead','deny') RETURNING 1", (p.tenant_id,))
    try:
        assert (await executor.run(p, op.name, args, attended=True)).status == "denied"
    finally:
        await owner_val("DELETE FROM core.agent_policies WHERE tenant_id = %s AND command = 'word.letterhead' RETURNING 1", (p.tenant_id,))

    async def unrelated(prep: executor.Prep, inp: Any) -> Any:
        return await prep.query("core.document_access", **doc)

    monkeypatch.setitem(registry.OPS, op.name, replace(op, agent="allow", prepare=unrelated))
    assert (await executor.run(p, op.name, args, attended=True)).status == "denied"


async def test_folder_reader_keeps_live_word_when_writer_leaves_then_stops(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    a, b, c = await who("sale1"), await who("sale2"), await who("sale3")
    tag = uuid.uuid4().hex[:12]
    doc = await _typed(a, tag, "PRIVATE_ORIGINAL")
    root = (await ok(a, "core.create_folder", name="Chung"))["folder_id"]
    await ok(a, "core.place_document", folder_id=root, **doc)
    assert not await _find(b, tag)
    await ok(a, "core.share_folder", folder_id=root, email=b.email)
    await ok(a, "core.share_folder", folder_id=root, email=c.email, role="manager")
    item = (await q(b, "core.document_access", **doc))["folder_item"]
    comment = dict(item_id=item, anchor="Trang 2", body="Xem lại", mentions=[b.email])
    assert not (await executor.run(b, "talk.comment_document", comment)).ok
    assert not (await executor.run(c, "talk.comment_document", {**comment, "mentions": [(await who("admin")).email]})).ok
    await ok(c, "talk.comment_document", **comment)
    thread = await q(b, "talk.document_comments", item_id=item)
    assert not thread["can_post"] and thread["messages"][0]["mentions_me"]
    assert thread["messages"][0]["body"] == "Trang 2 · Xem lại"
    await ok(a, "word.rename", document_id=doc["id"], title="Mới " + tag)
    row, = await _find(b, tag)
    assert row["title"] == "Mới " + tag and row["scope"] == "shared"

    async def view(*_: Any) -> bytes:
        return PDF
    monkeypatch.setattr(convert, "to_pdf", view)
    ref = _ref(row)
    try:
        await owner_val("UPDATE core.memberships SET active=false WHERE tenant_id=%s AND user_id=%s RETURNING user_id", (a.tenant_id, a.user_id))
        assert (await q(b, "core.document_page", **doc))["pages"] == 2
        assert "A-0610" in (await q(b.as_agent(), "core.read_document", **ref))["text"]
        for name, args in (("word.document_copy", {"document_id": doc["id"]}), ("word.view", {"document_id": doc["id"]}), ("core.document_original", doc)):
            assert not (await executor.query(b, name, args)).ok
        await ok(c, "core.share_folder", folder_id=root, email=b.email, role="remove")
        assert not await _find(b, tag)
        assert not (await executor.query(b, "talk.document_comments", {"item_id": item})).ok
        assert (await executor.query(b, "core.document_page", doc)).status == "not_found"
        assert (await executor.query(b.as_agent(), "core.read_document", ref)).status == "not_found"
    finally:
        await owner_val("UPDATE core.memberships SET active=true WHERE tenant_id=%s AND user_id=%s RETURNING user_id", (a.tenant_id, a.user_id))


async def test_contributor_can_withdraw_without_regaining_branch_or_chat(who: Who) -> None:
    manager, owner, viewer = await who("sale1"), await who("sale2"), await who("sale3")
    folder = (await ok(manager, "core.create_folder", name="Nội bộ"))["folder_id"]
    await ok(manager, "core.share_folder", folder_id=folder, email=owner.email, role="editor")
    await ok(manager, "core.share_folder", folder_id=folder, email=viewer.email, role="editor")
    place = "core.place_document"
    doc = await _typed(owner, uuid.uuid4().hex)
    args = dict(folder_id=folder, **doc)
    await ok(owner, place, **args)
    assert not (await executor.run(viewer, place, dict(args, remove=True))).ok
    await ok(owner, place, **args, remove=True)
    await ok(owner, place, **args)
    item = (await q(viewer, "core.document_access", **doc))["folder_item"]
    await ok(manager, "talk.comment_document", item_id=item, body="Góp ý")
    await ok(manager, "core.share_folder", folder_id=folder, email=owner.email, role="remove")
    row, = (await q(owner, "core.documents", refs=[doc]))["documents"]
    assert row["in_groups"] == [folder] and row["folder_id"] == folder and not row["folder_name"] and "folder_item" not in row
    assert (await q(owner, "core.document_people", **doc))["document"]["folder_id"] == folder
    assert not (await executor.query(owner, "talk.document_comments", {"item_id": item})).ok
    assert not (await q(owner, "core.shared_with_me", folder_id=folder))["documents"]
    assert (await q(viewer, "core.document_access", **doc))["folder_item"] == item
    await ok(owner, place, **args, remove=True)
    assert not (await executor.query(viewer, "core.document_access", doc)).ok
    assert not (await executor.query(viewer, "talk.document_comments", {"item_id": item})).ok
    new = (await ok(owner, "core.create_folder", name="Chỗ mới"))["folder_id"]
    await ok(owner, place, folder_id=new, **doc)


async def test_handover_keeps_folder_and_comments_but_direct_share_ends(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    a, b, c, outsider = [await who(u) for u in ("sale1", "sale2", "sale3", "giamdoc")]
    doc = await _typed(a, uuid.uuid4().hex)
    folder = (await ok(b, "core.create_folder", name="Hồ sơ chung"))["folder_id"]
    await ok(b, "core.share_folder", folder_id=folder, email=a.email, role="editor")
    await ok(a, "core.place_document", folder_id=folder, **doc)
    await ok(a, "core.share_document", **doc, emails=[outsider.email])
    item = (await q(b, "core.document_access", **doc))["folder_item"]
    await ok(b, "talk.comment_document", item_id=item, body="Giữ lại")
    await ok(a, "core.document_life", **doc, action="handover", email=c.email)
    assert (await q(b, "core.document_access", **doc))["folder_item"] == item

    async def view(*_: Any) -> bytes:
        return PDF

    monkeypatch.setattr(convert, "to_pdf", view)
    assert (await q(b, "core.document_page", **doc))["pages"] == 2
    assert (await q(b, "talk.document_comments", item_id=item))["messages"][0]["body"] == "Giữ lại"
    assert not (await executor.query(outsider, "core.document_access", doc)).ok
    assert not (await executor.run(a, "core.place_document", dict(**doc, folder_id=folder, remove=True))).ok
    assert not (await executor.query(c, "talk.document_comments", {"item_id": item})).ok
    await ok(c, "core.place_document", folder_id=folder, **doc, remove=True)
    assert not (await executor.query(b, "core.document_access", doc)).ok
