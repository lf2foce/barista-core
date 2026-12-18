"""MỘT LƯỢT MODEL cho gói (bề mặt ``barista.api.ai`` 1.2.0 — 0149): MỘT lượt model qua công tắc AI + hạn mức tháng của công ty, ghi lượt dùng vào ``core.ai_usage`` — gói không tự dựng
model, không tự ghi hạn mức. Công ty tắt AI / hết hạn mức ⇒ ``Denied`` (lý do người đọc được), không gửi gì ra nhà cung cấp model."""

import math
from typing import Any, Literal

from barista.kernel.errors import Denied
from barista.kernel.executor import Ctx, Prep


async def run[T](ctx: Ctx | Prep, prompt: Any, *, instructions: str, output_type: type[T], category: str, modules: list[str],
                 model: Any = None, usage: Any = None, thinking: Literal["low", "medium", "high"] | None = None) -> T:
    """``ctx``: ngữ cảnh handler, hoặc — tốt hơn cho lệnh ghi — bước chuẩn bị ``Prep`` của ``Module.command(prepare=…)`` (ADR 0200): model chạy khi KHÔNG
    giữ giao dịch / khoá dòng nào. Gọi trong handler vẫn được (lượt dùng ghi sau khi handler trả kết nối, không mượn thêm kết nối).
    ``usage``: ``RunUsage`` do bên gọi đưa vào để ĐỌC số token của lượt (vd đo chi phí của một bước) — không đưa thì lõi tự dựng.
    ``prompt``: chữ hoặc danh sách phần nội dung của Pydantic AI (chữ + ``BinaryContent`` ảnh / âm thanh). ``model``: chỉ cho test / chạy thử
    (vẫn qua công tắc AI). ``category``: loại việc trên màn lượt dùng AI (vd ``<module>:summary``).
    ``thinking`` (api 2.20): mức "nghĩ" của model cho lượt này (low / medium / high); trống = mặc định của nhà cung cấp (Gemini 3.x mặc định nghĩ sâu —
    chậm hơn nhiều). Việc đọc / chấm có khuôn rõ nên đặt ``"low"`` như trợ lý chat (``agent_thinking``).

    Chỉ trong lượt có NGƯỜI (review 09/11): quyền hệ thống (vòng quét, bên nghe sự kiện, ``call_system``) mang ``ai=True`` mặc định, không có hạn
    mức của công ty và không ghi được lượt dùng theo người ⇒ từ chối, không để gói đi vòng công tắc AI / hạn mức. Chạy thử (thẻ đề xuất) ⇒ từ chối:
    không gửi gì cho model trước khi người bấm.

    GHẾ AGENT (ADR 0284 mục C, api 2.4): việc nền của gói gọi model bằng ``prep.for_seat(…)`` — lượt tính cho NGƯỜI ỦY QUYỀN (hạn mức AI của họ + của công ty)
    VÀ ngân sách model của ghế (tiền): lõi giữ chỗ mức tối đa của lượt trước khi gửi, quyết toán theo chi phí thật sau (không tra được giá ⇒ tính đủ mức đã giữ).
    Ghế chỉ gọi model ở bước chuẩn bị (``Prep`` — ngoài giao dịch), không trong handler."""
    p = ctx.p
    if p.system or p.user_id is None:
        raise Denied("Lượt AI của gói chỉ chạy trong thao tác của một người (không chạy bằng quyền hệ thống)")
    if ctx.preview:
        raise Denied("Chạy thử không gửi gì cho model")
    if p.seat_id is not None and not isinstance(ctx, Prep):
        raise Denied("Ghế agent gọi model ở bước chuẩn bị (prep.for_seat) — ngoài giao dịch, không trong handler (ADR 0284)")
    from pydantic_ai import ModelSettings
    from pydantic_ai.usage import RunUsage

    from barista.agent import usage as metering
    from barista.agent.llm import AIDisabled, make_agent, model_for
    from barista.config import settings
    from barista.kernel import seat_gate

    hold: tuple[str, int] | None = await seat_gate.model_hold(p, category=category) if p.seat_id is not None else None
    try:
        m = model_for(p, model, media=not isinstance(prompt, str))   # ảnh / âm thanh ⇒ model mặc định của bản cài (0193)
    except AIDisabled as e:
        if hold is not None and p.seat_id is not None:
            await seat_gate.mark(p, p.seat_id, hold[0], "release", kind="model", note="AI tắt / hết hạn mức — không gửi")
        raise Denied(str(e)) from None
    used, ok, msgs = usage if usage is not None else RunUsage(), False, []
    failure: BaseException | None = None
    try:
        result = await make_agent(m, instructions=instructions, output_type=output_type).run(
            prompt, usage=used, model_settings=ModelSettings(thinking=thinking) if thinking else None)  # type: ignore[typeddict-item]
        ok, msgs = True, result.new_messages()
        return result.output
    except Exception as e:   # loại lỗi nhà cung cấp vào lượt đo (agent/reliability); ngoại lệ vẫn đi ra như cũ cho gói xử lý
        failure = e
        raise
    finally:
        # mặt "work" = lượt nền / lệnh của gói, không phải chat (ràng buộc core.ai_usage.surface); loại việc ở ``category``
        await metering.record(p, surface="work", category=category, modules=modules, usage=used,
                              model=getattr(m, "model_name", ""), messages=msgs, ok=ok, error=failure)
        if hold is not None and p.seat_id is not None:
            cost = metering.cost_usd(msgs) if ok else None
            spent = hold[1] if cost is None else math.ceil(cost * settings.ai_vnd_per_usd)
            await seat_gate.mark(p, p.seat_id, hold[0], "settle", kind="model", amount=spent)
