import SwiftUI

// NGĂN THÁNG của màn Lịch (kiểu iPhone Duo — cùng bố cục web/src/components/blocks/calendar-month.tsx): khung rộng đứng hẳn bên trái, đủ tháng;
// khung hẹp gập còn tuần đang xem, bấm tên tháng để mở. Lịch trơn hiện ngay; chấm màu + ghi chú ngày (vd ngày âm) tới sau từ ``nav.month``.

extension CalendarData {
    /// Ghi chú ngày do gói cắm vào (vd ngày âm): ``short`` dưới số ngày, ``name`` tên dịp lễ, ``strong`` = in đậm (mùng 1, rằm).
    struct Note: Decodable, Hashable { let short, label: String; let name: String?; let strong: Bool? }
    struct MonthLink: Decodable, Hashable { let query: String; let input: [String: JSON]? }

    struct Month: Decodable, Hashable {
        struct Day: Decodable, Hashable {
            let on: String
            var off = ""
            var note: Note?
            var count = 0
            var tones: [String] = []

            private enum K: String, CodingKey { case on, off, note, count, tones }
            init(on: String, off: String) { self.on = on; self.off = off }
            init(from decoder: Decoder) throws {
                let c = try decoder.container(keyedBy: K.self)
                on = try c.decode(String.self, forKey: .on)
                off = (try? c.decode(String.self, forKey: .off)) ?? ""
                note = try? c.decode(Note.self, forKey: .note)
                count = (try? c.decode(Int.self, forKey: .count)) ?? 0
                tones = (try? c.decode([String].self, forKey: .tones)) ?? []
            }
        }
        let month, title, prev, next: String
        let days: [Day]
        var weeks: [[Day]] { stride(from: 0, to: days.count, by: 7).map { Array(days[$0..<min($0 + 7, days.count)]) } }
        /// Đủ tuần, đúng tháng ⇒ vẽ được; sai ⇒ app vẽ lịch tháng trơn.
        var usable: Bool { !days.isEmpty && days.count % 7 == 0 && month.count == 7 }
    }
}

/// Phép tính ngày của lịch trên chuỗi "yyyy-mm-dd" máy chủ gửi (giờ công ty) — không đọc đồng hồ / múi máy; tuần bắt đầu thứ Hai.
enum CalendarDates {
    static let weekdays = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
    private static let cal: Calendar = {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "UTC")!
        return c
    }()
    private static func parts(_ s: String) -> [Int] { s.prefix(10).split(separator: "-").compactMap { Int($0) } }
    private static func date(_ s: String) -> Date? {
        let p = parts(s)
        return p.count == 3 ? cal.date(from: DateComponents(year: p[0], month: p[1], day: p[2])) : nil
    }
    private static func iso(_ d: Date) -> String {
        let c = cal.dateComponents([.year, .month, .day], from: d)
        return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
    }
    static func dayNumber(_ s: String) -> Int { parts(s).last ?? 0 }
    static func first(ofMonth s: String) -> String { "\(s.prefix(7))-01" }

    /// Lịch tháng trơn (thứ hai – chủ nhật phủ hết tháng) — vẽ ngay khi chưa có / không lấy được dữ liệu tháng của máy chủ.
    static func bareMonth(_ on: String) -> CalendarData.Month {
        let start = first(ofMonth: on), p = parts(start)
        guard let d = date(start), let size = cal.range(of: .day, in: .month, for: d)?.count,
              let prev = cal.date(byAdding: .month, value: -1, to: d), let next = cal.date(byAdding: .month, value: 1, to: d)
        else { return .init(month: String(on.prefix(7)), title: on, prev: on, next: on, days: []) }
        let lead = (cal.component(.weekday, from: d) + 5) % 7
        let days = (0..<((lead + size + 6) / 7 * 7)).compactMap { i in
            cal.date(byAdding: .day, value: i - lead, to: d).map { CalendarData.Month.Day(on: iso($0), off: i % 7 > 4 ? "weekend" : "") }
        }
        return .init(month: String(start.prefix(7)), title: "Tháng \(p[1]), \(p[0])", prev: iso(prev), next: iso(next), days: days)
    }
}

struct CalendarMonthPane<Tools: View>: View {
    let month: CalendarData.Month
    let block: CalendarData
    /// Khung hẹp: chỉ còn tuần đang xem; ``onFold`` có ⇒ tên tháng là nút gập / mở.
    var folded = false
    var onFold: (() -> Void)?
    let onPick: (String) -> Void
    let onShow: (String) -> Void
    @ViewBuilder let tools: () -> Tools

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                if let onFold {
                    Button(action: onFold) {
                        HStack(spacing: 4) {
                            ViewThatFits(in: .horizontal) {   // chật thì bỏ năm: hàng này không được đẩy cả trang rộng ra
                                Text(month.title).lineLimit(1).fixedSize()
                                Text(month.title.prefix { $0 != "," }).lineLimit(1).fixedSize()
                            }
                            .font(.t16)
                            Image(systemName: "chevron.down").font(.system(size: 11, weight: .semibold)).foregroundStyle(.secondary).rotationEffect(.degrees(folded ? 0 : 180))
                        }
                        .frame(height: 36).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain).layoutPriority(1)
                    .accessibilityLabel("\(month.title), \(folded ? "mở cả tháng" : "gập còn một tuần")")
                } else {
                    Text(month.title).font(.t16).lineLimit(1).fixedSize()
                }
                Spacer(minLength: 0)
                if !folded {
                    HStack(spacing: 0) {
                        CalendarRoundButton(symbol: "chevron.left", label: "Tháng trước") { onShow(month.prev) }
                        CalendarRoundButton(symbol: "chevron.right", label: "Tháng sau") { onShow(month.next) }
                    }
                }
                tools()
            }
            .padding(.leading, 4)
            HStack(spacing: 0) {
                ForEach(Array(CalendarDates.weekdays.enumerated()), id: \.offset) { n, w in
                    Text(w).font(.system(size: 11, weight: .medium)).foregroundStyle(n > 4 ? .tertiary : .secondary).frame(maxWidth: .infinity)
                }
            }
            .accessibilityHidden(true)
            VStack(spacing: 2) {
                ForEach(weeks, id: \.first?.on) { w in
                    HStack(spacing: 0) { ForEach(Array(w.enumerated()), id: \.element.on) { n, d in cell(d, n) } }
                }
            }
        }
        .accessibilityElement(children: .contain).accessibilityLabel("Lịch tháng")
    }

    private var weeks: [[CalendarData.Month.Day]] { month.weeks.filter { w in !folded || w.contains { $0.on == block.start } } }

    private func cell(_ d: CalendarData.Month.Day, _ n: Int) -> some View {
        let today = d.on == block.today
        let picked = block.view == "day" && d.on == block.start
        let band = block.view != "day" && block.start <= d.on && d.on <= block.end   // tuần / danh sách: một dải các ngày đang xem
        let feast = !(d.note?.name ?? "").isEmpty
        return Button { onPick(d.on) } label: {
            VStack(spacing: 2) {
                VStack(spacing: -1) {
                    Text("\(CalendarDates.dayNumber(d.on))").font(.system(size: 16, weight: picked || today ? .semibold : .regular)).monospacedDigit()
                        .foregroundStyle(picked ? (today ? Color.white : Color.surface) : today ? Color.bad : d.off.isEmpty ? Color.primary : Color.secondary)
                    if let note = d.note {
                        Text(note.short).font(.system(size: 10, weight: feast || note.strong == true ? .semibold : .regular)).monospacedDigit().lineLimit(1)
                            .foregroundStyle(picked ? (today ? Color.white : Color.surface).opacity(0.85) : feast ? Color.bad : note.strong == true ? Color.primary : Color.secondary)
                    }
                }
                .frame(width: 40, height: 40)
                .background(Circle().fill(picked ? (today ? Color.bad : Color.primary) : Color.clear))
                HStack(spacing: 3) {
                    ForEach(d.tones.prefix(3), id: \.self) { t in Circle().fill(Color.named(t) ?? .accentColor).frame(width: 5, height: 5) }
                }
                .frame(height: 5)
            }
            .frame(maxWidth: .infinity).frame(height: 50, alignment: .top)
            .background {
                if band {
                    let l: CGFloat = n == 0 || d.on == block.start ? 16 : 0, r: CGFloat = n == 6 || d.on == block.end ? 16 : 0
                    UnevenRoundedRectangle(topLeadingRadius: l, bottomLeadingRadius: l, bottomTrailingRadius: r, topTrailingRadius: r, style: .continuous)
                        .fill(Color.accent.opacity(0.09))
                }
            }
            .opacity(!folded && !d.on.hasPrefix(month.month) ? 0.35 : 1)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help([d.note?.name, d.note?.label].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
        .accessibilityLabel(say(d))
        .accessibilityAddTraits(picked ? .isSelected : [])
    }

    private func say(_ d: CalendarData.Month.Day) -> String {
        let p = d.on.split(separator: "-").compactMap { Int($0) }
        return ["Ngày \(p.last ?? 0) tháng \(p.count > 1 ? p[1] : 0)", d.count > 0 ? "\(d.count) mục" : "", (d.note?.name).flatMap { $0.isEmpty ? nil : $0 } ?? d.note?.label ?? ""]
            .filter { !$0.isEmpty }.joined(separator: ", ")
    }
}

struct CalendarRoundButton: View {
    let symbol, label: String
    let run: () -> Void
    var body: some View {
        Button(action: run) {
            Image(systemName: symbol).font(.system(size: 14, weight: .semibold)).foregroundStyle(Color.accent).frame(width: 34, height: 34).contentShape(Circle())
        }
        .buttonStyle(.plain).accessibilityLabel(label).help(label)
    }
}
