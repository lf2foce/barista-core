import SwiftUI

/// Nội dung một ô số (``ui.glance``).
struct GlanceData: Codable, Hashable {
    struct Row: Codable, Hashable { let title, note: String; var tone: String? = nil }
    let value: JSON
    let format, label: String
    let rows: [Row]
    let bars: [Double]
}

/// Mặt của một ô số. Một chỗ vẽ cho ô trong màn Tất cả và widget ngoài màn hình chính iPhone.
struct GlanceFace: View {
    let data: GlanceData
    let wide: Bool
    let tint: Color

    var body: some View {
        if wide {
            HStack(alignment: .top, spacing: 16) {
                figure(data).frame(minWidth: 84, alignment: .leading)
                detail(data, rows: 3).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: data.bars.isEmpty ? .topLeading : .bottom)
            }
        } else {
            VStack(alignment: .leading, spacing: 8) {
                figure(data)
                detail(data, rows: 2).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomLeading)
            }
        }
    }

    @ViewBuilder private func figure(_ d: GlanceData) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            if d.format == "day", let day = Day(d.value) {
                Text(day.weekday).font(.system(size: 12, weight: .semibold)).foregroundStyle(Color.bad)
                Text(day.number).font(.system(size: 36, weight: .medium))
            } else {
                Text(d.label).font(.t12m).foregroundStyle(.secondary).lineLimit(1)
                Text(value(d)).font(.system(size: 28, weight: .semibold)).monospacedDigit().lineLimit(1).minimumScaleFactor(0.6).contentTransition(.numericText())
            }
        }
    }

    @ViewBuilder private func detail(_ d: GlanceData, rows: Int) -> some View {
        if d.bars.contains(where: { $0 > 0 }) {
            bars(d.bars)
        } else if d.format == "day" {
            if d.rows.isEmpty { Text(d.label).font(.t12).foregroundStyle(.secondary) } else {
                VStack(alignment: .leading, spacing: 9) { ForEach(d.rows.prefix(wide ? 3 : 1), id: \.self) { event($0) } }
            }
        } else if wide {
            VStack(spacing: 6) {
                ForEach(d.rows.prefix(rows), id: \.self) { r in
                    HStack(spacing: 8) { Text(r.title).frame(maxWidth: .infinity, alignment: .leading); note(r).layoutPriority(1) }.font(.t12).lineLimit(1)
                }
            }
        } else {   // ô nhỏ: tên một dòng, ghi chú dòng dưới; chữ to quá thì bớt dòng chứ không cắt tên
            ViewThatFits(in: .vertical) { ForEach([rows, 1], id: \.self) { n in stacked(d.rows.prefix(n)) } }
        }
    }

    private func note(_ r: GlanceData.Row) -> some View { Text(r.note).foregroundStyle(r.tone == "bad" ? Color.bad : Color.secondary) }

    private func stacked(_ rows: ArraySlice<GlanceData.Row>) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(rows, id: \.self) { r in VStack(alignment: .leading, spacing: 0) { Text(r.title); note(r) }.font(.t12).lineLimit(1) }
        }.fixedSize(horizontal: false, vertical: true)
    }

    private func event(_ r: GlanceData.Row) -> some View {
        HStack(spacing: 10) {
            Capsule().fill(tint).frame(width: 3.5)
            VStack(alignment: .leading, spacing: 1) {
                Text(r.title).font(.t14m).lineLimit(1)
                Text(r.note).font(.t12).foregroundStyle(.secondary).lineLimit(1)
            }
        }.fixedSize(horizontal: false, vertical: true)
    }

    private func bars(_ v: [Double]) -> some View {
        let top = max(v.max() ?? 1, 1)
        return GeometryReader { g in
            HStack(alignment: .bottom, spacing: 5) {
                ForEach(Array(v.enumerated()), id: \.offset) { i, n in
                    RoundedRectangle(cornerRadius: 4, style: .continuous).fill(tint.opacity(i == v.count - 1 ? 1 : 0.35)).frame(height: max(4, g.size.height * n / top))
                }
            }.frame(maxHeight: .infinity, alignment: .bottom)
        }.frame(maxHeight: 72).accessibilityHidden(true)
    }

    private func value(_ d: GlanceData) -> String {
        guard case .number(let n) = d.value else { return "–" }
        return d.format == "money" ? (n == 0 ? "0 đ" : Fmt.compactMoney(n)) : Fmt.number(n)
    }

    /// "2027-01-02" thành thứ và ngày.
    private struct Day {
        let weekday, number: String
        init?(_ v: JSON) {
            guard case .string(let s) = v else { return nil }
            let p = s.split(separator: "-").compactMap { Int($0) }
            guard p.count == 3, let date = Calendar(identifier: .gregorian).date(from: DateComponents(year: p[0], month: p[1], day: p[2])) else { return nil }
            weekday = ["CHỦ NHẬT", "THỨ HAI", "THỨ BA", "THỨ TƯ", "THỨ NĂM", "THỨ SÁU", "THỨ BẢY"][Calendar(identifier: .gregorian).component(.weekday, from: date) - 1]
            number = "\(p[2])"
        }
    }
}
