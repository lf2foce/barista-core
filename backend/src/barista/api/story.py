"""Dòng thời gian của hồ sơ (ADR 0270 mục B, api 1.88) — một hồ sơ kể được toàn bộ chuyện của nó.

* HIỆN: thẻ của module đặt ``await story.block(ctx, "<module>.<loại>", id)`` cạnh khối trao đổi / tệp (None = người xem chưa thấy dòng nào); trang đầy đủ là
  truy vấn ``core.story`` (chia trang, lọc theo loại dòng) — trợ lý hỏi cùng truy vấn đó bằng quyền người hỏi.
* GÓP: module có thứ liên quan tới một hồ sơ khai MỘT thao tác góp bằng ``@m.story(nhãn, resource=…, kinds=(…))`` trên ``async (ctx, inp: StoryIn)`` — trả
  danh sách ``story.row(at, loại, tiêu đề, detail=, actor=, open=)``, mới nhất trước, cũ hơn ``inp.before``, tối đa ``inp.limit``; đọc bằng quyền NGƯỜI XEM.
  Người xem thiếu ``resource`` / gói của module tắt ⇒ phần đó không góp, không lỗi. Loại dòng: ``story.TYPES``.
* LÕI TỰ GÓP (không khai gì): đổi trường (``m.tracks`` + ``ctx.track``), phiếu duyệt và thao tác đã chạy (lệnh khai ``subject=`` — mục A), tệp của hồ sơ.
* HỒ SƠ LIÊN QUAN: ``m.subject(loại, nhãn, related=("<loại khác>", …))`` + thao tác đối tượng trả thêm ``"related": [{"kind": …, "id": …}]`` ⇒ dòng của các
  hồ sơ đó (cái người xem thấy) gom vào dòng thời gian của hồ sơ này. Hợp đồng: ``kernel/story.py``.
* GẮN THỨ CỦA MÌNH VÀO HỒ SƠ CỦA MODULE KHÁC: ``await story.seen(ctx, loại, id)`` — hồ sơ như người gọi thấy (None = loại chưa khai / không thấy / gói tắt);
  kiểm bằng hàm này trước khi ghi cặp ``(subject_kind, subject_id)`` lên dòng của mình."""

from barista.kernel.story import TYPES, block, row, seen

__all__ = ["TYPES", "block", "row", "seen"]
