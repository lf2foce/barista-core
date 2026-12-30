"""api 2.21: ``ai.run(tools=)`` — model của gói tự gọi công cụ khi cần, lõi giới hạn số lượt và đo cả lượt. api 2.45: ``check=`` (kiểm bằng code, sửa một lần),
``ModelError``, ``ai.catalog`` và việc nối tiếp sau commit (``Ctx.follow_up``)."""

import asyncio
from dataclasses import replace
from typing import Any
from uuid import uuid4

import pytest
from pydantic_ai.exceptions import ContentFilterError, ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RunUsage

from barista.agent import reliability
from barista.kernel import ai, executor, registry
from barista.kernel.errors import Denied, Invalid
from tests.conftest import Who, ok, owner_val


def _returns(messages: list[ModelMessage]) -> list[Any]:
    return [part.content for msg in messages for part in getattr(msg, "parts", []) if isinstance(part, ToolReturnPart)]


async def test_model_calls_a_pack_tool_only_when_it_needs_one(who: Who, demo: dict[str, Any]) -> None:
    prep = executor.core_prep(await who("giamdoc"), "core")
    called: list[str] = []

    async def lookup(name: str) -> str:
        """Tra đơn vị hành chính theo tên."""
        called.append(name)
        return f"{name} nay thuộc Phường Mẫu"

    def needs_lookup(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        assert [t.name for t in info.function_tools] == ["lookup"]
        if found := _returns(messages):
            return ModelResponse(parts=[TextPart(f"Đáp: {found[0]}")])
        return ModelResponse(parts=[ToolCallPart("lookup", {"name": "Hàng Mẫu"})])

    used = RunUsage()
    out = await ai.run(prep, "Hàng Mẫu giờ thuộc đâu?", instructions="x", output_type=str, category="core:lab", modules=["core"],
                       model=FunctionModel(needs_lookup), tools=[lookup], usage=used)
    assert out == "Đáp: Hàng Mẫu nay thuộc Phường Mẫu" and called == ["Hàng Mẫu"] and used.requests == 2

    used = RunUsage()
    assert await ai.run(prep, "Chào", instructions="x", output_type=str, category="core:lab", modules=["core"],
                        model=FunctionModel(lambda _m, _i: ModelResponse(parts=[TextPart("Chào anh")])), tools=[lookup], usage=used) == "Chào anh"
    assert used.requests == 1 and called == ["Hàng Mẫu"]   # không cần tra ⇒ một lượt, công cụ không chạy


async def test_tool_rounds_are_capped(who: Who, demo: dict[str, Any]) -> None:
    prep = executor.core_prep(await who("giamdoc"), "core")
    calls: list[int] = []

    async def lookup(name: str) -> str:
        """Tra."""
        calls.append(1)
        return "chưa rõ"

    def keeps_asking(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart("lookup", {"name": "x"})])

    with pytest.raises(Invalid, match="tra quá nhiều lần"):
        await ai.run(prep, "x", instructions="x", output_type=str, category="core:lab", modules=["core"],
                     model=FunctionModel(keeps_asking), tools=[lookup], max_requests=2)
    assert len(calls) == 2
    with pytest.raises(ValueError, match="max_requests"):
        await ai.run(prep, "x", instructions="x", output_type=str, category="core:lab", modules=["core"],
                     model=FunctionModel(keeps_asking), tools=[lookup], max_requests=1)


async def test_a_silent_provider_is_cut_off(who: Who, demo: dict[str, Any]) -> None:
    """Nhà cung cấp mở kết nối rồi im: lượt gọi bị cắt theo ``timeout_s``, không treo màn của người dùng (api 2.24). Mỗi lần gọi có hạn riêng để lõi còn thử lại."""
    limits: list[Any] = []

    async def silent(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        limits.append(info.model_settings)
        await asyncio.sleep(30)
        return ModelResponse(parts=[TextPart("muộn")])

    prep = executor.core_prep(await who("giamdoc"), "core")
    with pytest.raises(ai.ModelError) as failed:
        await ai.run(prep, "Chào", instructions="x", output_type=str, category="core:lab", modules=["core"], model=FunctionModel(silent), timeout_s=.05)
    assert failed.value.kind == "timeout"
    assert limits[0]["timeout"] == .05 and limits[0]["request_timeout"] == .1


async def test_a_code_check_lets_the_model_fix_its_answer_once(who: Who, demo: dict[str, Any]) -> None:
    prep = executor.core_prep(await who("giamdoc"), "core")
    told: list[str] = []

    def answers(*texts: str) -> FunctionModel:
        left = list(texts)

        def reply(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            told.append(str(messages[-1]))
            return ModelResponse(parts=[TextPart(left.pop(0))])
        return FunctionModel(reply)

    async def ask(model: FunctionModel) -> str:
        return await ai.run(prep, "Doanh số?", instructions="x", output_type=str, category="core:lab", modules=["core"], model=model,
                            check=lambda out: "Bỏ số 99" if "99" in out else "")

    assert await ask(answers("99 tỷ", "chưa có số")) == "chưa có số" and "Bỏ số 99" in told[1]
    assert await ask(answers("99 tỷ", "vẫn 99 tỷ")) == "vẫn 99 tỷ"     # chỉ nhắc một lần, bên gọi tự đánh dấu chỗ còn sai
    told.clear()
    assert await ask(answers("chưa có số")) == "chưa có số" and len(told) == 1


@pytest.mark.parametrize(("error", "kind"), [(ModelHTTPError(401, "m"), "config"), (ModelHTTPError(402, "m"), "quota"), (ContentFilterError("bị chặn"), "safety")])
async def test_a_provider_failure_reaches_the_person_as_one_plain_sentence(who: Who, demo: dict[str, Any], error: Exception, kind: str) -> None:
    def fails(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        raise error

    with pytest.raises(ai.ModelError) as failed:
        await ai.run(executor.core_prep(await who("giamdoc"), "core"), "Chào", instructions="x", output_type=str, category="core:lab", modules=["core"],
                     model=FunctionModel(fails))
    assert failed.value.kind == kind and str(failed.value) == reliability.message(kind)


async def test_the_catalog_offers_only_what_this_person_can_run(who: Who, demo: dict[str, Any]) -> None:
    prep = executor.core_prep(await who("giamdoc"), "core")
    mine = await ai.catalog(prep)
    assert mine._ops and all(op.kind == "query" and not op.internal for op in mine._ops.values())
    name = next(iter(mine._ops))
    assert name in mine and mine.title(name) and "asks.close_subject" not in mine and "khong.co" not in mine
    assert name not in await ai.catalog(prep, skip=[mine._ops[name].module])
    best = mine.find(mine.title(name), 3)
    assert 1 <= len(best) <= 3 and set(best[0]) == {"query", "title", "about", "input"}


async def test_follow_up_runs_after_commit_and_only_writes_through_its_own_internal_commands(who: Who, demo: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    boss = await who("giamdoc")
    subject, seen = str(uuid4()), []

    async def close(ctx: Any, inp: Any) -> dict[str, Any]:
        seen.append(("ghi", ctx.p.system, ctx.p.user_id, str(inp.subject_id)))
        return {"ok": True}

    async def later(prep: Any) -> None:
        assert prep.committed and prep.p.user_id == boss.user_id and not prep.p.system
        seen.append(("đã commit", await owner_val("SELECT count(*) FROM core.audit_log WHERE command = 'asks.create' AND user_id = %s", (boss.user_id,)) > 0))
        assert (await prep.run("asks.close_subject", subject_kind="x", subject_id=subject))["status"] == "ok"
        for name in ("asks.create", "core.create_folder", "khong.co"):   # lệnh thường của chính module, của module khác, không có thật
            with pytest.raises(Denied, match="lệnh nội bộ của chính module"):
                await prep.run(name)

    async def create(ctx: Any, _inp: Any) -> dict[str, Any]:
        ctx.follow_up(later)
        seen.append(("lệnh", ctx.p.user_id))
        return {"ok": True}

    for name, handler in (("asks.create", create), ("asks.close_subject", close)):
        op = registry.get(name)
        assert op is not None
        monkeypatch.setitem(registry.OPS, name, replace(op, handler=handler, **({"prepare": None} if op.prepare else {})))
    await ok(boss, "asks.create", subject_kind="x", subject_id=subject, title="Thử", items="- Mục")
    assert seen == [("lệnh", boss.user_id), ("đã commit", True), ("ghi", True, boss.user_id, subject)]
    with pytest.raises(Denied, match="ghế agent"):   # bước chuẩn bị TRƯỚC lệnh không ghi gì
        await executor.core_prep(boss, "asks").run("asks.close_subject", subject_kind="x", subject_id=subject)
