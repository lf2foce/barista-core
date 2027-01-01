"""MỘT LƯỢT MODEL cho gói (bề mặt ``barista.api.ai`` 1.2.0 — 0149; vẽ ảnh 2.24): MỘT lượt model qua công tắc AI + hạn mức tháng của công ty, ghi lượt dùng vào ``core.ai_usage`` — gói không tự dựng
model, không tự ghi hạn mức. Công ty tắt AI / hết hạn mức ⇒ ``Denied`` (lý do người đọc được), không gửi gì ra nhà cung cấp model; model không trả lời
được ⇒ ``ModelError`` (2.45). ``catalog`` + ``digest`` (2.45): danh mục truy vấn người gọi chạy được, để gói cho model tự tìm số liệu."""

import logging
import math
import re
from collections.abc import AsyncIterable, Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from barista.kernel import registry, vocab
from barista.kernel.errors import Denied, Invalid
from barista.kernel.executor import Ctx, Prep

log = logging.getLogger("barista.ai")
WAITING = 6       # số lần gọi model tối đa của một lượt có người đang chờ kết quả lệnh
FOLLOWING = 60    # …của việc nối tiếp sau commit (``Ctx.follow_up``): lưới chặn chạy vô hạn, không phải hạn mức


class ModelError(Invalid):
    """Model không trả lời được (2.45). ``str(e)`` = câu cho người đọc. ``kind``: ``limit`` = chạm ``max_requests``; còn lại là loại lỗi nhà cung cấp —
    ``timeout`` · ``unavailable`` · ``rate_limit`` · ``quota`` · ``config`` · ``safety`` · ``bad_request``."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


async def run[T](ctx: Ctx | Prep, prompt: Any, *, instructions: str, output_type: type[T], category: str, modules: list[str],
                 model: Any = None, usage: Any = None, thinking: Literal["low", "medium", "high"] | None = None,
                 tools: Sequence[Callable[..., Awaitable[Any]]] = (), max_requests: int = 3, timeout_s: float = 180.0,
                 check: Callable[[T], str] | None = None, on_preview: Callable[[T], Awaitable[None]] | None = None) -> T:
    """``ctx``: ngữ cảnh handler, hoặc — tốt hơn cho lệnh ghi — bước chuẩn bị ``Prep`` của ``Module.command(prepare=…)`` (ADR 0200): model chạy khi KHÔNG
    giữ giao dịch / khoá dòng nào. Gọi trong handler vẫn được (lượt dùng ghi sau khi handler trả kết nối, không mượn thêm kết nối).
    ``usage``: ``RunUsage`` do bên gọi đưa vào để ĐỌC số token của lượt (vd đo chi phí của một bước) — không đưa thì lõi tự dựng.
    ``prompt``: chữ hoặc danh sách phần nội dung của Pydantic AI (chữ + ``BinaryContent`` ảnh / âm thanh). ``model``: chỉ cho test / chạy thử
    (vẫn qua công tắc AI). ``category``: loại việc trên màn lượt dùng AI (vd ``<module>:summary``).
    ``thinking`` (api 2.20): mức "nghĩ" của model cho lượt này (low / medium / high); trống = mặc định của nhà cung cấp (Gemini 3.x mặc định nghĩ sâu —
    chậm hơn nhiều). Việc đọc / chấm có khuôn rõ nên đặt ``"low"`` như trợ lý chat (``agent_thinking``).
    ``tools`` (api 2.21): hàm ``async`` của gói cho model TỰ GỌI khi cần (tên, docstring và tham số có kiểu thành mô tả công cụ). Hàm chạy trong
    tiến trình này bằng quyền người gọi — tra dữ liệu qua ``prep.query`` / ``ctx.call``, không giữ giao dịch, không ghi. Model không cần công cụ ⇒ một
    lượt như cũ. ``max_requests``: số lượt gọi model tối đa của cả lượt (mỗi vòng gọi công cụ thêm một lượt, 2–6; việc nối tiếp ``Ctx.follow_up`` không ai
    chờ: tới 60); vượt ⇒ ``ModelError`` ``limit``, không trả nửa chừng. Lượt dùng AI, chi phí và quyết toán ghế tính trên cả các vòng.
    ``check`` (api 2.45): kiểm đầu ra BẰNG CODE — trả câu nói chỗ sai ⇒ model sửa lại MỘT lần trong cùng lượt (thấy đủ những gì đã tra), "" ⇒ đạt. Lần sửa vẫn
    sai ⇒ vẫn trả về, bên gọi tự đánh dấu.
    ``on_preview``: nhận bản tạm từ luồng JSON, có thể bị thay khi model sửa lại. Không ghi, không dùng để thực thi.
    Chỉ kết quả trả về của run mới qua kiểm tra cuối. Không bật ⇒ giữ nguyên đường gọi model của gói.
    ``timeout_s`` (api 2.24): hạn của MỘT lần gọi model; kể cả thử lại thì không quá hai lần số đó. Trước đây không có hạn: nhà cung cấp mở kết nối rồi im
    (gặp 24/12/2026, hơn 4 phút) là màn của người dùng treo theo. Việc ngắn có người đang chờ nên đặt thấp (20–30).

    Chỉ trong lượt có NGƯỜI (review 09/11): quyền hệ thống (vòng quét, bên nghe sự kiện, ``call_system``) mang ``ai=True`` mặc định, không có hạn
    mức của công ty và không ghi được lượt dùng theo người ⇒ từ chối, không để gói đi vòng công tắc AI / hạn mức. Chạy thử (thẻ đề xuất) ⇒ từ chối:
    không gửi gì cho model trước khi người bấm.

    GHẾ AGENT (ADR 0284 mục C, api 2.4): việc nền của gói gọi model bằng ``prep.for_seat(…)`` — lượt tính cho NGƯỜI ỦY QUYỀN (hạn mức AI của họ + của công ty)
    VÀ ngân sách model của ghế (tiền): lõi giữ chỗ mức tối đa của lượt trước khi gửi, quyết toán theo chi phí thật sau (không tra được giá ⇒ tính đủ mức đã giữ).
    Ghế chỉ gọi model ở bước chuẩn bị (``Prep`` — ngoài giao dịch), không trong handler."""
    p = ctx.p
    most = FOLLOWING if isinstance(ctx, Prep) and ctx.committed else WAITING
    if tools and not 2 <= max_requests <= most:
        raise ValueError(f"max_requests phải từ 2 đến {most} khi có công cụ")
    if p.system or p.user_id is None:
        raise Denied("Lượt AI của gói chỉ chạy trong thao tác của một người (không chạy bằng quyền hệ thống)")
    if ctx.preview:
        raise Denied("Chạy thử không gửi gì cho model")
    if p.seat_id is not None and not isinstance(ctx, Prep):
        raise Denied("Ghế agent gọi model ở bước chuẩn bị (prep.for_seat) — ngoài giao dịch, không trong handler (ADR 0284)")
    from pydantic_ai import ModelRetry, ModelSettings, Tool
    from pydantic_ai.exceptions import UsageLimitExceeded
    from pydantic_ai.usage import RunUsage, UsageLimits

    from barista.agent import reliability
    from barista.agent import usage as metering
    from barista.agent.llm import AIDisabled, make_agent, model_for
    from barista.config import settings
    from barista.kernel import seat_gate

    hold: tuple[str, int] | None = await seat_gate.model_hold(p, category=category) if p.seat_id is not None else None
    try:
        m = model_for(p, model, media=not isinstance(prompt, str))   # ảnh / âm thanh ⇒ model mặc định của bản cài (0193)
    except Exception as e:   # chưa gửi gì: AI tắt / hết hạn mức, hoặc bản cài thiếu khoá / sai tên model
        if hold is not None and p.seat_id is not None:
            await seat_gate.mark(p, p.seat_id, hold[0], "release", kind="model", note="không dựng được model — không gửi")
        if isinstance(e, AIDisabled):
            raise Denied(str(e)) from None
        kind = reliability.classify(e) or "config"
        log.warning("ai.run %s: không dựng được model (%s)", category, kind, exc_info=True)
        raise ModelError(kind, reliability.message(kind)) from None
    used, ok, msgs = usage if usage is not None else RunUsage(), False, []
    failure: BaseException | None = None
    fixes: list[str] = []
    try:
        extra: dict[str, Any] = {"tools": [Tool(f, takes_ctx=False) for f in tools]} if tools else {}
        if check is not None:
            extra["retries"] = {"output": 2}   # một lần cho đầu ra sai khuôn, một lần cho ``check``
        stream: dict[str, Any] = {}
        if on_preview is not None:
            from pydantic import TypeAdapter
            from pydantic_ai import AgentStreamEvent, PartDeltaEvent, PartStartEvent, PromptedOutput, TextPart, TextPartDelta
            from pydantic_core import from_json

            adapter = TypeAdapter(output_type)

            async def preview(_: Any, events: AsyncIterable[AgentStreamEvent]) -> None:
                # Một bộ đệm riêng mỗi lượt model (cả khi thử lại). Không chuyển suy luận hay đối số công cụ.
                text = ""
                async for event in events:
                    if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart):
                        text = event.part.content
                    elif isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
                        text += event.delta.content_delta
                    else:
                        continue
                    try:
                        raw = from_json(text.lstrip().removeprefix("```json").removeprefix("```").strip(),
                                        allow_partial="trailing-strings")
                        value = adapter.validate_python(raw, experimental_allow_partial=True)
                    except ValueError:
                        continue
                    await on_preview(value)

            stream["event_stream_handler"] = preview
            extra["output_type"] = PromptedOutput(output_type)
        else:
            extra["output_type"] = output_type
        agent = make_agent(m, instructions=instructions, **extra)
        if check is not None:
            def once(out: T) -> T:
                if not fixes and (fix := check(out)):
                    fixes.append(fix)
                    raise ModelRetry(fix)
                return out
            agent.output_validator(once)
        result = await agent.run(
            prompt, usage=used, model_settings=ModelSettings(timeout=timeout_s, request_timeout=2 * timeout_s, **({"thinking": thinking} if thinking else {})),  # type: ignore[typeddict-item]
            usage_limits=UsageLimits(request_limit=max_requests) if tools else None, **stream)
        ok, msgs = True, result.new_messages()
        return result.output
    except UsageLimitExceeded as e:   # gói không import pydantic_ai: trả lỗi của lõi, người đọc được
        failure = e
        raise ModelError("limit", "Trợ lý cần tra quá nhiều lần cho yêu cầu này. Hãy hỏi cụ thể hơn.") from None
    except Exception as e:   # lỗi nhà cung cấp ⇒ câu người đọc được + loại lỗi vào lượt đo; lỗi khác (code, đầu ra sai khuôn mãi) đi ra nguyên
        failure = e
        if (kind := reliability.classify(e)) is None:
            raise
        log.warning("ai.run %s: model không trả lời (%s)", category, kind, exc_info=True)
        raise ModelError(kind, reliability.message(kind)) from None
    finally:
        # mặt "work" = lượt nền / lệnh của gói, không phải chat (ràng buộc core.ai_usage.surface); loại việc ở ``category``
        mine = {f.__name__ for f in tools}
        steps = [{"tool": part.tool_name, "status": "ok"} for msg in msgs for part in msg.parts if part.part_kind == "tool-return" and part.tool_name in mine]
        await metering.record(p, surface="work", category=category, modules=modules, usage=used, model=getattr(m, "model_name", ""), messages=msgs, ok=ok, error=failure,
                              steps=[*steps, *({"tool": "check", "status": "error"} for _ in fixes)])
        if hold is not None and p.seat_id is not None:
            cost = metering.cost_usd(msgs) if ok else None
            spent = hold[1] if cost is None else math.ceil(cost * settings.ai_vnd_per_usd)
            await seat_gate.mark(p, p.seat_id, hold[0], "settle", kind="model", amount=spent)


@dataclass(frozen=True)
class Catalog:
    """Truy vấn (báo cáo, danh sách) người gọi CHẠY ĐƯỢC — đúng danh mục trợ lý của họ thấy: quyền, gói đang bật, chính sách trợ lý của công ty. Gói dùng để
    cho model tự tìm số liệu (``find`` trong một công cụ) rồi chạy bằng ``prep.query`` / ``ctx.call`` như mọi truy vấn."""

    _ops: Mapping[str, registry.Op]
    _terms: Mapping[str, str] | None

    def __contains__(self, name: object) -> bool:
        return name in self._ops

    def title(self, name: str) -> str:
        return vocab.resolve(self._ops[name].title, self._terms)

    def inputs(self, name: str) -> dict[str, Any]:
        """Lược đồ các ô đầu vào của truy vấn (tên ⇒ kiểu, giá trị hợp lệ, mô tả) — đưa cho model."""
        from barista.agent import chat

        return chat.tool_schema(self._ops[name], self._terms).get("properties", {})

    def find(self, need: str, k: int = 8) -> list[dict[str, Any]]:
        """Tối đa ``k`` truy vấn hợp nhu cầu nhất: ``[{query, title, about, input}]``."""
        from barista.agent import toolset

        return [{"query": n, "title": self.title(n), "input": self.inputs(n),
                 "about": vocab.resolve(re.sub(r"\s+", " ", self._ops[n].description or ""), self._terms)[:300]}
                for n in toolset.retrieve_for(need, list(self._ops), k)]


async def catalog(ctx: Ctx | Prep, *, skip: Collection[str] = ()) -> Catalog:
    """Danh mục truy vấn của người gọi (2.45). ``skip``: khoá module bỏ qua (vd module của chính gói, kho tài liệu đã có công cụ riêng)."""
    from barista.agent import chat

    ops = await chat.catalog(ctx.p, ctx.conn if isinstance(ctx, Ctx) else None)
    return Catalog({op.name: op for op, _ in ops if op.kind == "query" and op.module not in skip}, ctx.p.vocab)


def digest(page: dict[str, Any], rows: int = 12) -> dict[str, Any]:
    """Bản rút gọn một trang kết quả truy vấn cho MODEL đọc (2.45): nhãn, ô số, ``rows`` dòng đầu."""
    from barista.agent import chat

    return chat.compact(page, rows)


ASPECTS = ("1:1", "4:3", "3:4", "3:2", "2:3", "4:5", "5:4", "16:9", "9:16", "21:9")


async def image(ctx: Prep, prompt: str, *, category: str, modules: list[str], aspect: str = "1:1", references: Sequence[bytes] = (), model: Any = None) -> bytes:
    """MỘT ẢNH do AI vẽ theo lời tả (api 2.24): cùng công tắc AI, hạn mức và sổ lượt dùng như ``run`` — gói không tự nối nhà cung cấp ảnh. Chỉ trong bước chuẩn
    bị (``Prep``, ngoài giao dịch) của một NGƯỜI. Trả nội dung ảnh (PNG / JPEG, cạnh dài khoảng 1.300 px); gói tự cất bằng ``files.put``.
    ``aspect``: tỷ lệ khung, một trong ``ASPECTS``. ``references``: ảnh mẫu kèm theo (sửa ảnh, giữ nhân vật). ``model``: chỉ cho test.
    AI tắt / hết hạn mức / bản cài không có model vẽ ⇒ ``Denied``; nhà cung cấp từ chối lời tả ⇒ ``Invalid`` (đổi lời tả); quá hạn, quá tải ⇒ ``Invalid``."""
    import asyncio
    import time

    from pydantic_ai import BinaryImage, ImageGenerationResult, ImageGenerator
    from pydantic_ai.exceptions import ContentFilterError
    from pydantic_ai.usage import RunUsage

    from barista.agent import reliability
    from barista.agent import usage as metering
    from barista.agent.llm import AIDisabled, image_model_for
    from barista.config import settings

    p = ctx.p
    if aspect not in ASPECTS:
        raise ValueError(f"aspect phải là một trong {', '.join(ASPECTS)}")
    if p.system or p.user_id is None or p.seat_id is not None:
        raise Denied("Vẽ ảnh chỉ chạy trong thao tác của một người")
    if not isinstance(ctx, Prep):
        raise Denied("Vẽ ảnh ở bước chuẩn bị (prepare=) — ngoài giao dịch, không trong handler")
    try:
        m = image_model_for(p, model)
    except AIDisabled as e:
        raise Denied(str(e)) from None
    images = [BinaryImage(data=b, media_type=_image_type(b)) for b in references]
    started, used, cost, failure, name = time.monotonic(), RunUsage(), None, None, m.model_name

    async def draw() -> ImageGenerationResult:
        async with asyncio.timeout(settings.image_timeout_s):
            return await ImageGenerator(m).generate(prompt, images=images, settings={"aspect_ratio": aspect})  # type: ignore[typeddict-item]

    try:
        got = await reliability.call_with_retry(draw, pol=reliability.policy(2), label="vẽ ảnh")
        used.incr(got.usage)
        used.requests, name = 1, got.model_name or name
        try:
            cost = got.cost().total_price
        except Exception:   # model chưa có trong bảng giá ⇒ không báo số đoán
            cost = None
        return got.image.data
    except ContentFilterError as e:
        failure = e
        raise Invalid("Lời tả này không vẽ được — tả lại cảnh khác, tránh người có thật và nội dung nhạy cảm") from None
    except Exception as e:
        failure = e
        if reliability.classify(e) in reliability.RETRYABLE:
            raise Invalid("Máy vẽ đang bận — thử lại sau ít phút") from None
        raise
    finally:
        await metering.record(p, surface="work", category=category, modules=modules, usage=used, model=name, ok=failure is None, started=started, priced=cost, error=failure)


def _image_type(data: bytes) -> str:
    return "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/webp" if data[8:12] == b"WEBP" else "image/jpeg"
