import SwiftUI

// BẢN TIN của thẻ (api 2.55, cùng web `news.tsx`): câu kết luận, vài việc cần quyết, hàng gập.

/// Một mẩu của câu kết luận (``ui.b_headline``). ``pick`` ⇒ bấm là đặt ô lọc của màn (vd sang trang khác của thẻ).
struct HeadlinePart: Decodable, Hashable {
    struct Pick: Decodable, Hashable { let param, value: String }
    let text: String
    let tone: String?
    let pick: Pick?
}

/// Câu kết luận: một đoạn chữ liền mạch, mẩu bấm được gạch chân. Bấm đi qua ``openURL`` của chính đoạn chữ nên câu vẫn xuống dòng tự nhiên.
struct HeadlineView: View {
    let parts: [HeadlinePart]
    @Environment(\.screenPick) private var screenPick

    private var sentence: AttributedString {
        parts.enumerated().reduce(into: AttributedString()) { out, item in
            var piece = AttributedString(item.element.text)
            piece.foregroundColor = item.element.tone == "muted" ? .secondary : .primary
            if item.element.pick != nil, screenPick != nil {
                piece.link = URL(string: "pick:\(item.offset)")
                piece.underlineStyle = .single
            }
            out += piece
        }
    }

    var body: some View {
        Text(sentence)
            .font(.system(size: typeSize(22), weight: .semibold)).monospacedDigit()
            .lineSpacing(3)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .tint(.primary)
            .accessibilityAddTraits(.isHeader)
            .environment(\.openURL, OpenURLAction { url in
                guard url.scheme == "pick", let i = Int(url.absoluteString.dropFirst(5)), parts.indices.contains(i), let pick = parts[i].pick else { return .discarded }
                screenPick?.set(pick.param, pick.value)
                return .handled
            })
    }
}

/// Vài việc cần quyết (``ui.b_list(style="decide")``): mỗi việc một ô, con số trước, nút làm luôn ở cuối ô.
struct DecideList: View {
    let items: [CardPage.ListItem]
    let run: (CardPage.ListItem) -> Void

    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 230), spacing: 12, alignment: .top)], spacing: 12) {
            ForEach(Array(items.enumerated()), id: \.offset) { _, it in
                VStack(alignment: .leading, spacing: 4) {
                    if let n = it.badge, !n.isEmpty {
                        Text(n).font(.system(size: typeSize(26), weight: .semibold)).monospacedDigit()
                            .foregroundStyle(it.tone.map(Color.card) ?? .primary)
                    }
                    Text(it.title).font(.t14m)
                    if let s = it.subtitle, !s.isEmpty { Text(s).font(.t14).foregroundStyle(.secondary) }
                    if let cta = it.cta, !cta.isEmpty { Button(cta) { run(it) }.buttonStyle(.borderedProminent).padding(.top, 8) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(16)
                .background(RoundedRectangle(cornerRadius: 18, style: .continuous).fill(Color.surface2))
            }
        }
    }
}

/// Một hàng gập: tên, một câu, bấm mới mở (``ui.fold_row``, danh sách và đoạn chữ ``folded``). Mở rồi mới vẽ bên trong.
struct FoldRow<Content: View>: View {
    let title: String
    var text = ""
    @ViewBuilder let content: () -> Content
    @State private var open = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Divider()
            Button { withAnimation(.snappy) { open.toggle() } } label: {
                HStack(spacing: 12) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(title).font(.t14m)
                        if !text.isEmpty { Text(text).font(.t14).foregroundStyle(.secondary).multilineTextAlignment(.leading) }
                    }
                    Spacer(minLength: 0)
                    Image(systemName: "chevron.right").font(.system(size: 13, weight: .semibold)).foregroundStyle(.tertiary)
                        .rotationEffect(.degrees(open ? 90 : 0))
                }
                .padding(.vertical, 12)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityValue(open ? "Đang mở" : "Đang gập")
            if open { VStack(alignment: .leading, spacing: 16) { content() }.padding(.top, 4).padding(.bottom, 16) }
        }
        .environment(\.foldTitle, title)
    }
}

private struct FoldTitleKey: EnvironmentKey { static let defaultValue = "" }
extension EnvironmentValues {
    /// Tên của hàng gập đang chứa khối: khối trùng tên thì không nhắc lại tên đó.
    var foldTitle: String {
        get { self[FoldTitleKey.self] }
        set { self[FoldTitleKey.self] = newValue }
    }
}

/// Một khối có tên trong thẻ.
struct BlockSection<Content: View>: View {
    let title: String
    @ViewBuilder let content: () -> Content
    @Environment(\.foldTitle) private var foldTitle

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !title.isEmpty, title != foldTitle { Text(title).font(.t16) }
            content()
        }
    }
}
