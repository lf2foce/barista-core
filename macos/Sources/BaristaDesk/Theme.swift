import SwiftUI

// Ngôn ngữ thiết kế chép từ Barista Desk (barista_bds) — giữ cùng cảm giác giữa hai sản phẩm:
// màu hệ thống Apple sáng / tối, nền nhóm kiểu Cài đặt, thẻ trắng viền mảnh không đổ bóng, chat kiểu tin nhắn.

/// Bảng màu khung chat (kiểu ứng dụng tin nhắn) — như Barista Desk.
enum WA {
    static let wall = Color(light: 0xFFFFFF, dark: 0x000000)
    static let bar = Color(light: 0xF6F6F6, dark: 0x1C1C1E)
    static let outgoing = Color.blue
    static let incoming = Color(light: 0xE9E9EB, dark: 0x262629)
    static let text = Color.primary
    static let meta = Color.secondary
    static let field = Color(light: 0xFFFFFF, dark: 0x2C2C2E)
    static let chip = Color(light: 0xF2F2F7, dark: 0x1C1C1E)
    /// Ô bấm được trong chat (gợi ý hỏi, việc cần xem). iPhone (03/12): nền chat xám nhạt ⇒ ô là thẻ trắng nổi lên (như app iOS); Mac nền trắng ⇒ ô xám.
    #if os(iOS)
    static let tile = Color.surface
    #else
    static let tile = incoming
    #endif
}


extension Fmt {
    static func kpi(_ k: KPI) -> String {
        guard !k.value.isNull else { return "—" }
        switch k.format {
        case "money": return k.value.double.map(compactMoney) ?? k.value.text
        default: return cell(k.value, k.format)
        }
    }
}

struct Pill: View {
    let text: String
    var tone: Color = .secondary
    var filled = false

    var body: some View {
        Text(text)
            .font(.t12m)
            .lineLimit(1)
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .foregroundStyle(filled ? Color.white : tone)
            .background(Capsule().fill(filled ? tone : tone.opacity(0.13)))
    }
}

/// Nhãn trạng thái server gửi (badge) — vẽ bằng Pill.
struct Badge: View {
    let text: String
    let tone: String?
    var body: some View {
        if !text.isEmpty { Pill(text: text, tone: Color.tone(tone)) }
    }
}

struct Initials: View {
    let name: String
    var size: CGFloat = 28
    var colors: [Color] = [Color(red: 0.2, green: 0.55, blue: 1.0), Color(red: 0.36, green: 0.3, blue: 0.95)]

    var body: some View {
        let text = String(name.split(separator: " ").last?.prefix(1) ?? "?")
        Circle()
            .fill(LinearGradient(colors: colors, startPoint: .topLeading, endPoint: .bottomTrailing))
            .frame(width: size, height: size)
            .overlay(Text(text).font(.system(size: size * 0.42, weight: .semibold)).foregroundStyle(.white))
    }
}

/// Ô biểu tượng tô màu (đầu thẻ, dòng xem trước, nút tiện ích đầu cột) — như Barista Desk: gradient ĐẬM, không nhạt.
struct IconTile: View {
    let symbol: String
    let tint: Color
    var size: CGFloat = 30

    var body: some View {
        Image(systemName: SymbolMap.name(symbol))
            .font(.system(size: size * 0.46, weight: .semibold))
            .foregroundStyle(.white)
            .frame(width: size, height: size)
            .background(RoundedRectangle(cornerRadius: size * 0.32, style: .continuous)
                .fill(LinearGradient(colors: [tint, tint.opacity(0.78)], startPoint: .topLeading, endPoint: .bottomTrailing)))
    }
}

extension ScreenSpec {
    /// Màu của màn: server khai theo ý nghĩa; chưa khai ⇒ màu phân hệ của truy vấn.
    var tintColor: Color { Color.named(tint) ?? ModuleStyle.of(query).tint }
}

/// Biểu tượng + màu theo phân hệ của một thao tác (vd "crm.leads" → khách).
enum ModuleStyle {
    static func of(_ op: String) -> (symbol: String, tint: Color) {
        switch op.split(separator: ".").first.map(String.init) ?? "" {
        case "crm": ("person.2.fill", .blue)
        case "catalog": ("building.2.fill", .teal)
        case "deals": ("doc.text.fill", .indigo)
        case "commission": ("wallet.pass.fill", .green)
        case "acct": ("banknote.fill", .orange)
        case "mkt": ("megaphone.fill", .pink)
        case "admin": ("gearshape.2.fill", .gray)
        case "core": ("checkmark.seal.fill", .purple)
        case "kb": ("books.vertical.fill", .brown)
        case "papers": ("doc.richtext.fill", .indigo)
        case "talk": ("bubble.left.and.bubble.right.fill", .cyan)
        case "flow": ("checklist", .mint)
        case "leadflow": ("arrow.triangle.branch", .blue)
        case "work": ("clock.arrow.circlepath", .orange)
        case "hosting": ("house.fill", .teal)
        case "training": ("graduationcap.fill", .purple)
        case "books": ("book.closed.fill", .green)
        case "accounting_service": ("briefcase.fill", .indigo)
        default: ("square.grid.2x2.fill", .blue)
        }
    }
}

struct Toast: Equatable {
    let text: String
    let isError: Bool
}
