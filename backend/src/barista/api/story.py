"""Dòng thời gian của hồ sơ (ADR 0270 mục B, api 1.88) — một hồ sơ kể được toàn bộ chuyện của nó.

* HIỆN: thẻ của module đặt ``await story.block(ctx, "<module>.<loại>", id)`` cạnh khối trao đổi / tệp (None = người xem chưa thấy dòng nào); trang đầy đủ là
  truy vấn ``core.story`` (chia trang, lọc theo loại dòng) — trợ lý hỏi cùng truy vấn đó bằng quyền người hỏi.
* GÓP: module có thứ liên quan tới một hồ sơ khai MỘT thao tác góp bằng ``@m.story(nhãn, resource=…, kinds=(…))`` trên ``async (ctx, inp: StoryIn)`` — trả
  danh sách ``story.row(at, loại, tiêu đề, key=, detail=, actor=, open=)``; đọc bằng quyền NGƯỜI XEM.
  Người xem thiếu ``resource`` / gói của module tắt ⇒ phần đó không góp, không lỗi. Loại dòng: ``story.TYPES``.
* PHÂN TRANG — CON TRỎ ỔN ĐỊNH (1.89): mỗi dòng mang ``key`` ổn định (``story.key(mã dòng, tiền tố)``); phần góp trả các dòng đứng sau con trỏ
  ``(inp.before, inp.before_key)``, đúng ``inp.types`` (lọc TRƯỚC giới hạn), xếp (``at`` giảm, ``key`` giảm), tối đa ``inp.limit`` — ít hơn ``limit`` = đã hết.
  ``story.after(inp, tiền tố, id=UUID|int|str)`` → hai tham số ``(mốc, mã)`` cho ``(x.at, x.id) < (%s, %s)``; ``story.wants(inp, loại…)`` nguồn con có được hỏi
  không; ``story.page(inp, rows)`` bước cuối khi gom nhiều nguồn con / tính trong Python. Lõi kiểm từng lô: sai hợp đồng ⇒ phần đó bị bỏ và trang BÁO rõ.
* LÕI TỰ GÓP (không khai gì): đổi trường (``m.tracks`` + ``ctx.track``), phiếu duyệt và thao tác đã chạy (lệnh khai ``subject=`` — mục A), tệp của hồ sơ.
* HỒ SƠ LIÊN QUAN: ``m.subject(loại, nhãn, related=("<loại khác>", …))`` + thao tác đối tượng trả thêm ``"related": [{"kind": …, "id": …}]`` ⇒ dòng của các
  hồ sơ đó (cái người xem thấy) gom vào dòng thời gian của hồ sơ này. Hợp đồng: ``kernel/story.py``.
* GẮN THỨ CỦA MÌNH VÀO HỒ SƠ CỦA MODULE KHÁC: ``await story.seen(ctx, loại, id)`` — hồ sơ như người gọi thấy (None = loại chưa khai / không thấy / gói tắt);
  kiểm bằng hàm này trước khi ghi cặp ``(subject_kind, subject_id)`` lên dòng của mình."""

from barista.kernel.story import TYPES, after, block, key, page, row, seen, wants

__all__ = ["TYPES", "after", "block", "key", "page", "row", "seen", "wants"]
