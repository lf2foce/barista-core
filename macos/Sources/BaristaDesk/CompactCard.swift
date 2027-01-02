import SwiftUI

/// THẺ GỌN (0094 đợt 2, compact-card.tsx): CHÍNH trang của một truy vấn, server cắt bớt (≤ 3 dòng theo thứ tự module đã xếp, ≤ 3 cột, bỏ thanh công
/// cụ) — vẽ bằng bộ vẽ trang sẵn có nên nút trong khối (ghi đã gọi, kéo trạng thái…) chạy y như màn đầy đủ. Dùng chung cho câu trả lời trong chat
/// và mục bung trên bàn việc. "3/28" chỉ khi server biết tổng thật. Bấm một nút xong ⇒ tải lại đúng truy vấn đó; "Mở" ⇒ bản đầy đủ.
/// Trên iPhone (một ngăn) đây là chỗ xem / làm nhanh mà không rời cuộc trò chuyện.
struct CompactCard: View {
    @Environment(Desk.self) private var desk
    let title: String
    let query: String
    let input: Input
    var initial: Page? = nil
    let onOpen: () -> Void
    @State private var page: Page?
    @State private var loading = false
    @State private var failed = false

    private var count: String {
        guard let c = (page ?? initial)?.compact, c.shown > 0 else { return "" }
        // tổng có thể cộng lẫn nhiều loại khối (cảnh báo + thẻ phòng + việc) ⇒ không hiện "3/14"; chỉ nói còn bao nhiêu mục chưa hiện (như web — lib/compact.ts)
        if let total = c.total { return total > c.shown ? "còn \(total - c.shown) mục" : "" }
        return "\(c.shown) dòng đầu"
    }

    var body: some View {
        let shown = page ?? initial
        Group {
            #if os(iOS)
            // iPhone: thẻ chỉ gồm vài dòng báo ⇒ không vẽ hộp trong hộp — kiểu chọn theo SỐ VIỆC (ổn: một dòng; một việc: thẻ tô màu; nhiều: danh sách)
            if !failed, case .card(let c)? = shown, let notes = Self.notes(c) { LiteCard(title: title, notes: notes, onOpen: onOpen) }
            else { boxed(shown) }
            #else
            boxed(shown)
            #endif
        }
        .task { if initial == nil && page == nil { await load() } }   // mục bung trên bàn việc: tải một lần bằng quyền lúc này
    }

    #if os(iOS)
    /// Nội dung thẻ quy về các dòng báo — chỉ khi MỌI khối là dòng báo / danh sách không có nút thao tác hay dữ kiện kèm; khác ⇒ nil (vẽ thẻ đầy đủ).
    private static func notes(_ c: CardPage) -> [LiteNote]? {
        var out: [LiteNote] = []
        for block in c.blocks {
            switch block {
            case .callout(let tone, let title, let text, let facts, let draft, let actions, let picks):
                guard actions.isEmpty, picks.isEmpty, draft.isEmpty, facts.isEmpty, !title.isEmpty else { return nil }
                out.append(LiteNote(id: out.count, title: title, detail: text, tone: tone, badge: "", open: nil))
            case .list(_, let items, _):
                for i in items {
                    guard i.file == nil, i.ask == nil, i.cta == nil else { return nil }
                    out.append(LiteNote(id: out.count, title: i.title, detail: i.subtitle ?? "", tone: i.tone ?? "", badge: i.badge ?? "", open: i.open))
                }
            default: return nil
            }
        }
        return out.isEmpty ? nil : out
    }
    #endif

    private func boxed(_ shown: Page?) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Text(title).font(.t14m).lineLimit(1)
                Spacer(minLength: 6)
                if !count.isEmpty {
                    Text(count).font(.t12).monospacedDigit().foregroundStyle(.secondary)
                        .help(shown?.compact?.total == nil ? "Chưa biết tổng — mở để xem đủ" : "")
                }
                if loading { ProgressView().controlSize(.mini) }
                Button { onOpen() } label: {
                    HStack(spacing: 3) { Text("Mở").font(.t12m); Image(systemName: "arrow.up.right").font(.system(size: 10, weight: .semibold)) }
                }
                .buttonStyle(.plain).foregroundStyle(Color.accent)
            }
            .padding(.horizontal, 12).padding(.vertical, 8)
            Rectangle().fill(Color.hairline).frame(height: 1)
            Group {
                if failed {
                    Text("Chưa tải được — có thể quyền hoặc dữ liệu vừa đổi. Bấm “Mở” để xem.").font(.t12).foregroundStyle(Color.warn)
                } else if let shown {
                    switch shown {
                    case .card(let c): CardView(page: c, onChanged: { Task { await reload() } })
                    case .table(let t):
                        if t.rows.isEmpty { Text(t.empty).font(.t12).foregroundStyle(.secondary) }
                        else {
                            DataTable(page: t, selection: .constant([]), menu: { _ in EmptyView() }, open: { _ in onOpen() })
                            #if os(macOS)
                                // ``Table`` của Mac giãn hết chỗ được cho ⇒ thẻ một dòng cao gần hết cột chat (20/11). Cao đúng số dòng (≤ 3), không cuộn.
                                .frame(height: 30 + CGFloat(t.rows.count) * 28)
                                .scrollDisabled(true)
                            #endif
                        }
                    case .detail: Text("Bấm “Mở” để xem chi tiết.").font(.t12).foregroundStyle(.secondary)
                    }
                } else {
                    Text("Đang tải…").font(.t12).foregroundStyle(.secondary)
                }
            }
            .padding(.horizontal, 12).padding(.vertical, 10)
            .opacity(loading && shown != nil ? 0.6 : 1)
        }
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.surface))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Color.primary.opacity(0.12)))
    }

    private func load() async {
        loading = true
        defer { loading = false }
        do { page = try await desk.api.queryCompact(query, input); failed = false } catch { failed = true }
    }

    /// Làm xong một việc ngay trên thẻ ⇒ tải lại đúng truy vấn này (dòng vừa làm biến mất) + bàn việc / số trên nút cập nhật.
    private func reload() async {
        await load()
        await desk.refreshInbox()
    }
}

#if os(iOS)
struct LiteNote: Identifiable {
    let id: Int
    let title, detail, tone, badge: String
    let open: CardPage.Open?
}

/// Thẻ gọn chỉ gồm dòng báo (duyệt 13/12): mọi thứ ổn ⇒ một dòng không hộp; một việc ⇒ cả thẻ tô màu trạng thái; nhiều việc ⇒ thẻ trung tính,
/// mỗi việc một dòng ngăn bằng vạch mảnh — không có hộp nằm trong hộp.
private struct LiteCard: View {
    @Environment(Desk.self) private var desk
    let title: String
    let notes: [LiteNote]
    let onOpen: () -> Void

    var body: some View {
        if notes.count == 1, let n = notes.first {
            if n.tone == "ok" { allClear(n) } else { single(n) }
        } else {
            list
        }
    }

    private func allClear(_ n: LiteNote) -> some View {
        Button(action: onOpen) {
            HStack(spacing: 8) {
                Image(systemName: "checkmark.circle.fill").foregroundStyle(Color.ok)
                Text(n.title).font(.t14m).foregroundStyle(Color.primary).multilineTextAlignment(.leading)
                Spacer(minLength: 8)
                openLabel
            }
            .padding(.horizontal, 4).padding(.vertical, 6).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(n.title). Mở \(title)")
    }

    private func single(_ n: LiteNote) -> some View {
        Button { tap(n) } label: {
            HStack(alignment: .top, spacing: 12) {
                Image(systemName: symbol(n.tone)).font(.system(size: 19, weight: .semibold)).foregroundStyle(color(n.tone))
                VStack(alignment: .leading, spacing: 3) {
                    Text(n.title).font(.t14m).foregroundStyle(Color.primary)
                    if !n.detail.isEmpty { Text(n.detail).font(.t12).foregroundStyle(.secondary).lineLimit(3) }
                }
                .multilineTextAlignment(.leading)
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.system(size: 11, weight: .semibold)).foregroundStyle(.secondary)
            }
            .padding(14)
            .background(RoundedRectangle(cornerRadius: 18, style: .continuous).fill(color(n.tone).opacity(0.13)))
            .contentShape(RoundedRectangle(cornerRadius: 18, style: .continuous))
        }
        .buttonStyle(.plain)
    }

    private var list: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Text(title).font(.t14m).lineLimit(1)
                Text("\(notes.count)").font(.t12m).monospacedDigit().padding(.horizontal, 7).padding(.vertical, 2)
                    .background(Capsule().fill(Color.primary.opacity(0.1)))
                Spacer(minLength: 8)
                Button(action: onOpen) { openLabel }.buttonStyle(.plain)
            }
            .padding(.bottom, 4)
            ForEach(notes) { n in
                if n.id > 0 { Divider().padding(.leading, 18) }
                Button { tap(n) } label: {
                    HStack(spacing: 10) {
                        Circle().fill(color(n.tone)).frame(width: 8, height: 8)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(n.title).font(.t14).foregroundStyle(Color.primary).lineLimit(2)
                            if !n.detail.isEmpty { Text(n.detail).font(.t12).foregroundStyle(.secondary).lineLimit(1) }
                        }
                        .multilineTextAlignment(.leading)
                        Spacer(minLength: 6)
                        if !n.badge.isEmpty { Text(n.badge).font(.t12).foregroundStyle(.secondary) }
                        Image(systemName: "chevron.right").font(.system(size: 10, weight: .semibold)).foregroundStyle(.secondary)
                    }
                    .padding(.vertical, 10).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(14)
        .background(RoundedRectangle(cornerRadius: 18, style: .continuous).fill(Color.surface))
        .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).strokeBorder(Color.primary.opacity(0.12)))
    }

    private var openLabel: some View {
        HStack(spacing: 3) { Text("Mở").font(.t12m); Image(systemName: "arrow.up.right").font(.system(size: 10, weight: .semibold)) }
            .foregroundStyle(Color.accent)
    }

    private func tap(_ n: LiteNote) {
        if let o = n.open { Task { await desk.openTargetOrTalk(query: o.query, input: o.input, title: o.title ?? n.title) } } else { onOpen() }
    }

    private func color(_ tone: String) -> Color { tone.isEmpty || tone == "muted" ? Color.secondary : Color.card(tone) }

    private func symbol(_ tone: String) -> String {
        switch tone {
        case "ok": "checkmark.circle.fill"
        case "bad": "exclamationmark.octagon.fill"
        case "warn": "exclamationmark.triangle.fill"
        default: "info.circle.fill"
        }
    }
}
#endif
