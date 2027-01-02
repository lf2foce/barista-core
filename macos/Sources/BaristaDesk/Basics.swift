import SwiftUI

// Chữ, màu, số: app và widget iPhone (ios/Widget) dùng chung ⇒ tệp này không dựa vào tệp nào khác ngoài JSON.swift.

extension Color {
    /// Màu theo chế độ sáng / tối của hệ thống (hex 0xRRGGBB).
    init(light: UInt32, dark: UInt32) {
        func comp(_ v: UInt32) -> (CGFloat, CGFloat, CGFloat) {
            (CGFloat((v >> 16) & 0xFF) / 255, CGFloat((v >> 8) & 0xFF) / 255, CGFloat(v & 0xFF) / 255)
        }
        let (lr, lg, lb) = comp(light), (dr, dg, db) = comp(dark)
        #if os(macOS)
        self.init(nsColor: NSColor(name: nil) {
            $0.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
                ? NSColor(srgbRed: dr, green: dg, blue: db, alpha: 1) : NSColor(srgbRed: lr, green: lg, blue: lb, alpha: 1)
        })
        #else
        self.init(uiColor: UIColor { $0.userInterfaceStyle == .dark
            ? UIColor(red: dr, green: dg, blue: db, alpha: 1) : UIColor(red: lr, green: lg, blue: lb, alpha: 1) })
        #endif
    }
}

// Thang chữ tiếng Việt: 3 độ đậm, bốn bậc 20/16/14/12, không in hoa có dấu, không nghiêng. iPhone nhân theo cỡ chữ người dùng chọn (``typeSize``).
extension Font {
    static let t20 = Font.system(size: typeSize(20), weight: .semibold)
    static let t16 = Font.system(size: typeSize(16), weight: .semibold)
    static let t14 = Font.system(size: typeSize(14))
    static let t14m = Font.system(size: typeSize(14), weight: .medium)
    static let t12 = Font.system(size: typeSize(12))
    static let t12m = Font.system(size: typeSize(12), weight: .medium)
}

extension Color {
    static let ok = Color.green
    static let warn = Color.orange
    static let bad = Color.red
    static let cold = Color.blue
    static let accent = Color.blue
    // Nền nhóm kiểu Cài đặt hệ thống: sáng #F2F2F7 / thẻ trắng — tối đen / thẻ #1C1C1E / ô #2C2C2E
    static let canvas = Color(light: 0xF2F2F7, dark: 0x000000)
    static let surface = Color(light: 0xFFFFFF, dark: 0x1C1C1E)
    static let surface2 = Color(light: 0xF2F2F7, dark: 0x2C2C2E)
    static let hairline = Color.primary.opacity(0.08)

    /// Tông do server gửi (badge, KPI) → màu hệ thống.
    static func tone(_ name: String?) -> Color {
        switch name {
        case "green": .ok
        case "orange": .warn
        case "red": .bad
        case "blue": .cold
        case "purple": .purple
        case "gray": .secondary
        default: .primary
        }
    }
}

extension Color {
    /// Tên màu hệ thống server gửi (``Screen.tint``) ⇒ màu SwiftUI; tên lạ ⇒ nil (dùng màu phân hệ).
    static func named(_ name: String?) -> Color? {
        switch name {
        case "blue": .blue
        case "teal": .teal
        case "green": .green
        case "orange": .orange
        case "red": .red
        case "pink": .pink
        case "purple": .purple
        case "indigo": .indigo
        case "mint": .mint
        case "brown": .brown
        case "gray": .gray
        case "yellow": .yellow
        case "cyan": .cyan
        default: nil
        }
    }
}

/// Cỡ chữ của thang 20/16/14/12 (Theme.swift): iPhone nhân theo cỡ chữ người dùng chọn trong Cài đặt (đọc lúc mở app), trần ×1,6 để bố cục
/// còn đứng; Mac giữ nguyên cỡ.
func typeSize(_ base: CGFloat) -> CGFloat {
    #if os(macOS)
    base
    #else
    min(UIFontMetrics.default.scaledValue(for: base), base * 1.6).rounded()
    #endif
}

/// Định dạng số / ngày kiểu Việt Nam: 4.500.000.000 · 4,5 tỷ · 30/10/2026 · 2,3%.
enum Fmt {
    private static func decimalFormatter(_ digits: Int) -> NumberFormatter {
        let f = NumberFormatter()
        f.numberStyle = .decimal
        f.locale = Locale(identifier: "vi_VN")
        f.maximumFractionDigits = digits
        return f
    }
    private static let grouping = decimalFormatter(2)
    private static let percent = decimalFormatter(8)

    static func number(_ v: Double) -> String { grouping.string(from: NSNumber(value: v)) ?? "\(v)" }

    /// Tiền gọn: đủ số lẻ để không lệch quá ~1% — 4,55 tr · 45,5 tr · 455 tr · 4,55 tỷ (cùng luật web `compactMoney`; trước đây 4.500.000 đ hiện "5 tr").
    static func compactMoney(_ v: Double) -> String {
        let a = abs(v)
        func at(_ unit: Double, _ digits: Double) -> String { number((v / unit * pow(10, digits)).rounded() / pow(10, digits)) }
        if a >= 1e9 { return at(1e9, 2) + " tỷ" }
        if a >= 1e6 { return at(1e6, a >= 1e8 ? 0 : a >= 1e7 ? 1 : 2) + " tr" }
        return number(v) + " đ"
    }

    private static let isoDay: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        return f
    }()
    private static let shortDateTime: DateFormatter = {
        let f = DateFormatter()
        f.timeZone = TimeZone(identifier: "Asia/Ho_Chi_Minh")
        f.dateFormat = "dd/MM/yyyy HH:mm"
        return f
    }()
    private static let clock: DateFormatter = {
        let f = DateFormatter()
        f.timeZone = TimeZone(identifier: "Asia/Ho_Chi_Minh")
        f.dateFormat = "HH:mm"
        return f
    }()

    /// ISO (UTC "Z" / "+00:00", có / không phần lẻ giây) → Date.
    static func parse(_ s: String) -> Date? {
        guard s.count >= 19, let base = isoDay.date(from: String(s.prefix(19))) else { return nil }
        var offset = 0
        let tail = s.dropFirst(19).drop { $0 == "." || $0.isNumber }
        if let sign = tail.first, sign == "+" || sign == "-" {
            let parts = tail.dropFirst().split(separator: ":").compactMap { Int($0) }
            if parts.count >= 1 { offset = (parts[0] * 3600 + (parts.count > 1 ? parts[1] * 60 : 0)) * (sign == "-" ? -1 : 1) }
        }
        return base.addingTimeInterval(TimeInterval(-offset))
    }

    static func datetime(_ s: String) -> String { parse(s).map { shortDateTime.string(from: $0) } ?? s }

    private static let dayMonth: DateFormatter = {
        let f = DateFormatter()
        f.timeZone = TimeZone(identifier: "Asia/Ho_Chi_Minh")
        f.dateFormat = "dd/MM"
        return f
    }()

    /// Mốc giờ ở danh sách tin nhắn: hôm nay "14:05", hôm qua "Hôm qua", cũ hơn "28/10" (giờ Việt Nam).
    static func stamp(_ s: String) -> String {
        guard let d = parse(s) else { return "" }
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "Asia/Ho_Chi_Minh") ?? .current
        if cal.isDateInToday(d) { return clock.string(from: d) }
        if cal.isDateInYesterday(d) { return "Hôm qua" }
        return dayMonth.string(from: d)
    }
    static func time(_ d: Date) -> String { clock.string(from: d) }

    static func date(_ s: String) -> String {
        let p = s.prefix(10).split(separator: "-")
        return p.count == 3 ? "\(p[2])/\(p[1])/\(p[0])" : s
    }

    /// SĐT lưu E.164 (ADR 0199, bổ sung 15/11/2026): số Việt Nam `+84…` hiện số nội địa liền (`0898654936`, không dấu cách); số nước khác giữ `+<mã nước><số>`.
    /// Cùng luật `phone_display` (backend) và `format.ts::phone` (web); chuỗi không phải E.164 (số đã che…) trả nguyên.
    static func phone(_ s: String) -> String {
        guard s.hasPrefix("+84"), s.dropFirst().allSatisfy({ $0.isNumber }) else { return s }
        return "0" + s.dropFirst(3)
    }

    /// Một ô theo `format` server gửi.
    static func cell(_ v: JSON?, _ format: String, labels: [String: String]? = nil) -> String {
        guard let v, !v.isNull else { return "" }
        // nhãn server khai (mã ⇒ chữ) áp cho MỌI kiểu cột — mã nội bộ không lọt ra màn hình (cùng web `cell`)
        if let l = labels?[v.text] { return l }
        switch format {
        case "money", "number": return v.double.map(number) ?? v.text
        case "percent": return v.double.flatMap { percent.string(from: NSNumber(value: $0)) }.map { $0 + "%" } ?? v.text
        case "date": return date(v.text)
        case "datetime": return datetime(v.text)
        case "phone": return phone(v.text)
        case "badge": return labels?[v.text] ?? v.text
        default:
            if case .bool(let b) = v { return b ? "Có" : "Không" }
            return v.text
        }
    }
}
