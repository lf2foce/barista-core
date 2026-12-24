"""api 2.21: ``ai.run(tools=)`` — model của gói tự gọi công cụ khi cần, lõi giới hạn số lượt và đo cả lượt."""

import asyncio
from typing import Any

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RunUsage

from barista.agent import reliability
from barista.kernel import ai, executor
from barista.kernel.errors import Invalid
from tests.conftest import Who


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
    with pytest.raises(Exception) as failed:
        await ai.run(prep, "Chào", instructions="x", output_type=str, category="core:lab", modules=["core"], model=FunctionModel(silent), timeout_s=.05)
    assert reliability.classify(failed.value) == "timeout"
    assert limits[0]["timeout"] == .05 and limits[0]["request_timeout"] == .1
