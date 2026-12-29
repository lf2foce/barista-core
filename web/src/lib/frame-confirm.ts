type Form = { title?: string; confirm?: string; effect?: string; irreversible?: boolean };

export function frameConfirmation(name: string, input: Record<string, unknown>, form: Form) {
  // Tệp tự hỏi nếu đang chia sẻ và cho Hoàn tác khi bỏ vào thùng rác.
  if (name === "core.document_life") {
    switch (input.action) {
      case "trash":
      case "recover":
        return null;
      case "purge":
        return { title: "Xoá hẳn tài liệu?", effect: "Tài liệu và toàn bộ lịch sử phiên bản sẽ bị xoá khỏi Tệp. Không thể khôi phục." };
      case "handover":
        return { title: "Bàn giao tài liệu?", effect: "Người nhận sẽ giữ cả lịch sử và dữ liệu soạn thảo. Bạn sẽ mất quyền truy cập và các lượt chia sẻ cũ sẽ dừng." };
    }
  }
  if (form.confirm === "none" && !form.irreversible) return null;
  // Lõi trả “consequence”. Cả lệnh chưa rõ quy tắc cũng cần người dùng xác nhận.
  return { title: form.title || name, effect: form.effect || "Thao tác này có thể làm thay đổi dữ liệu." };
}
