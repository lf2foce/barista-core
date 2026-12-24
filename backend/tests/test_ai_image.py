"""api 2.24: ``ai.image`` — gói xin MỘT ảnh AI vẽ qua đúng công tắc AI, hạn mức và sổ lượt dùng của công ty."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pytest
from pydantic_ai.exceptions import ContentFilterError, ModelHTTPError
from pydantic_ai.images import ImageGenerationResult, ImageGenerationSettings, TestImageGenerationModel
from pydantic_ai.images.base import ImageGenerationInput

from barista.config import settings
from barista.db import db
from barista.kernel import ai, executor
from barista.kernel.errors import Denied, Invalid
from tests.conftest import Who

ASK: dict[str, Any] = {"category": "core:lab", "modules": ["core"]}


class Fails(TestImageGenerationModel):
    """Hỏng ``times`` lần đầu rồi vẽ được."""

    __test__ = False

    def __init__(self, error: Exception, times: int = 99) -> None:
        super().__init__()
        self.error, self.times, self.calls = error, times, 0

    async def generate(self, prompt: str, *, images: Sequence[ImageGenerationInput] | None = None,
                       settings: ImageGenerationSettings | None = None) -> ImageGenerationResult:
        self.calls += 1
        if self.calls <= self.times:
            raise self.error
        return await super().generate(prompt, images=images, settings=settings)


async def _usage(tenant: Any) -> list[dict[str, Any]]:
    async with db.owner_tx() as conn:
        cur = await conn.execute("SELECT model, ok, category, requests FROM core.ai_usage WHERE tenant_id = %s AND category = 'core:lab' ORDER BY at", (tenant,))
        return list(await cur.fetchall())


async def test_a_picture_is_drawn_for_a_person_and_metered(who: Who, demo: dict[str, Any]) -> None:
    p = await who("giamdoc")
    model, before = TestImageGenerationModel(), len(await _usage(p.tenant_id))
    data = await ai.image(executor.core_prep(p, "core"), "Quán cà phê buổi sáng", aspect="16:9", references=[b"\x89PNG\r\n\x1a\n0"], model=model, **ASK)
    assert data.startswith(b"\x89PNG") and model.last_settings == {"aspect_ratio": "16:9"} and [i.media_type for i in model.last_images] == ["image/png"]
    rows = await _usage(p.tenant_id)
    assert len(rows) == before + 1 and rows[-1]["ok"] and rows[-1]["requests"] == 1


async def test_no_picture_without_the_company_ai_switch_or_outside_the_prepare_step(who: Who, demo: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    p = await who("giamdoc")
    model = TestImageGenerationModel()
    with pytest.raises(Denied, match="tắt trợ lý AI"):
        await ai.image(executor.core_prep(replace(p, ai=False), "core"), "x", model=model, **ASK)
    with pytest.raises(Denied, match="hết hạn mức"):
        await ai.image(executor.core_prep(replace(p, ai_block="Đã hết hạn mức"), "core"), "x", model=model, **ASK)
    monkeypatch.setattr(settings, "image_model", "")
    with pytest.raises(Denied, match="chưa có model vẽ ảnh"):
        await ai.image(executor.core_prep(p, "core"), "x", **ASK)
    with pytest.raises(ValueError, match="aspect"):
        await ai.image(executor.core_prep(p, "core"), "x", aspect="7:3", model=model, **ASK)
    assert model.last_settings is None


async def test_a_busy_provider_is_tried_twice_and_a_refused_prompt_is_not(who: Who, demo: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "llm_retry_base_s", 0.0)
    prep = executor.core_prep(await who("giamdoc"), "core")
    busy = Fails(ModelHTTPError(503, "m"), times=1)
    assert (await ai.image(prep, "x", model=busy, **ASK)).startswith(b"\x89PNG") and busy.calls == 2
    with pytest.raises(Invalid, match="đang bận"):
        await ai.image(prep, "x", model=Fails(ModelHTTPError(503, "m")), **ASK)
    refused = Fails(ContentFilterError("no"))
    with pytest.raises(Invalid, match="tả lại cảnh khác"):
        await ai.image(prep, "x", model=refused, **ASK)
    assert refused.calls == 1
