type Form = { title?: string; confirm?: string; effect?: string; irreversible?: boolean };

export function frameConfirmation(name: string, input: Record<string, unknown>, form: Form) {
  if (name === "core.share_folder") {
    const roles: Record<string, string> = { viewer: "Người xem", editor: "Người chỉnh sửa", manager: "Người quản lý", remove: "Gỡ quyền trực tiếp" };
    const who = input.team_id ? "đội đã chọn" : String(input.email || "");
    return { title: roles[String(input.role)] || "Đổi quyền", effect: input.role === "remove"
      ? `Gỡ quyền của ${who} ở nhánh này. Quyền từ đội hoặc thư mục mẹ vẫn còn hiệu lực.`
      : `Cấp quyền cho ${who} với cả thư mục con, nhận xét và tài liệu thêm sau này.` };
  }
  if (name === "core.place_document") return input.remove
    ? { title: "Gỡ khỏi thư mục?", effect: "Mọi người sẽ mất quyền qua thư mục này và không còn mở được các nhận xét tại đây." }
    : { title: "Thêm vào thư mục?", effect: "Những người có quyền vào thư mục sẽ thấy cả các phiên bản bạn cập nhật sau này." };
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
