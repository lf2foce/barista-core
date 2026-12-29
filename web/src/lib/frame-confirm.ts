type Form = { title?: string; confirm?: string; effect?: string; irreversible?: boolean };

/** ``at`` = điều Barista tự biết về nơi nhận (đọc từ câu trả lời của máy chủ, không lấy từ lời gói): đang có người khác xem, đã hỏi rồi. */
export function frameConfirmation(name: string, input: Record<string, unknown>, form: Form, at: { quiet?: boolean } = {}) {
  if (name === "core.place_document") return input.remove
    ? { title: "Gỡ khỏi thư mục?", effect: "Mọi người sẽ mất quyền qua thư mục này và không còn mở được các nhận xét tại đây." }
    : at.quiet ? null : { title: "Thêm vào thư mục?", effect: "Những người có quyền vào thư mục sẽ thấy cả các phiên bản bạn cập nhật sau này." };
  if (name === "core.create_folder" || name === "talk.comment_document") return null;
  // Tệp tự hỏi nếu đang chia sẻ và cho Hoàn tác khi bỏ vào thùng rác.
  if (name === "core.document_life") {
    switch (input.action) {
      case "trash":
      case "recover":
        return null;
      case "purge":
        return { title: "Xoá hẳn tài liệu?", effect: "Tài liệu và toàn bộ lịch sử phiên bản sẽ bị xoá khỏi Tệp. Không thể khôi phục." };
      case "handover":
        return { title: "Bàn giao tài liệu?", effect: "Người nhận sẽ giữ cả lịch sử và dữ liệu soạn thảo. Bạn sẽ mất quyền chủ tài liệu. Chia sẻ trực tiếp và liên kết gửi ngoài sẽ dừng. Quyền qua thư mục vẫn giữ nguyên." };
    }
  }
  if (form.confirm === "none" && !form.irreversible) return null;
  // Lõi trả “consequence”. Cả lệnh chưa rõ quy tắc cũng cần người dùng xác nhận.
  return { title: form.title || name, effect: form.effect || "Thao tác này có thể làm thay đổi dữ liệu." };
}
