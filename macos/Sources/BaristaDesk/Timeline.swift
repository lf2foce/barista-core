import SwiftUI

// DÒNG THỜI GIAN (0222) — khối "timeline" của thẻ + góc nhìn "Dòng thời gian" của bảng (kernel/ui.py ``b_timeline``). Server dựng nhóm / dòng / mốc / chữ ngày.
// Màn hẹp không đủ chỗ cho lưới Gantt như web: mỗi nhóm một khối, mỗi việc là tên rồi tới thanh của chính nó trên cùng một trục ngày, vạch đỏ là hôm nay.
// Chỉ-thêm: trường lạ bỏ qua, thiếu ⇒ mặc định.

struct TimelineData: Decodable, Hashable {
    struct Item: Decodable, Hashable, Identifiable {
        let id, title: String
        let start: String
        let end: String?
        let kind, tone, status, who, dates, flag: String
        let open: CardPage.Open?
        let after: [String]

        private enum K: String, CodingKey { case id, title, start, end, kind, tone, status, who, dates, flag, open, after }
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: K.self)
            id = try c.decode(String.self, forKey: .id)
            title = try c.decode(String.self, forKey: .title)
            start = (try? c.decode(String.self, forKey: .start)) ?? ""
            end = try? c.decodeIfPresent(String.self, forKey: .end)
            kind = (try? c.decode(String.self, forKey: .kind)) ?? "bar"
            tone = (try? c.decode(String.self, forKey: .tone)) ?? "muted"
            status = (try? c.decode(String.self, forKey: .status)) ?? ""
            who = (try? c.decode(String.self, forKey: .who)) ?? ""
            dates = (try? c.decode(String.self, forKey: .dates)) ?? ""
            flag = (try? c.decode(String.self, forKey: .flag)) ?? ""
            open = try? c.decodeIfPresent(CardPage.Open.self, forKey: .open)
            after = (try? c.decode([String].self, forKey: .after)) ?? []
        }
    }
    struct Milestone: Decodable, Hashable { let on, title: String; let tone: String? }
    struct Group: Decodable, Hashable, Identifiable {
        let key, title, subtitle: String
        let start, end: String?
        let milestones: [Milestone]
        let items: [Item]
        let open: CardPage.Open?
        let done: Int?
        var id: String { key }

        private enum K: String, CodingKey { case key, title, subtitle, start, end, milestones, items, open, done }
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: K.self)
            key = try c.decode(String.self, forKey: .key)
            title = try c.decode(String.self, forKey: .title)
            subtitle = (try? c.decode(String.self, forKey: .subtitle)) ?? ""
            start = try? c.decodeIfPresent(String.self, forKey: .start)
            end = try? c.decodeIfPresent(String.self, forKey: .end)
            milestones = (try? c.decode([Milestone].self, forKey: .milestones)) ?? []
            items = (try? c.decode([Item].self, forKey: .items)) ?? []
            done = try? c.decodeIfPresent(Int.self, forKey: .done)
            open = try? c.decodeIfPresent(CardPage.Open.self, forKey: .open)
        }
    }
    let title, today, start, end, note: String
    let groups: [Group]
    let milestones: [Milestone]

    private enum K: String, CodingKey { case title, today, start, end, note, groups, milestones }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: K.self)
        title = (try? c.decode(String.self, forKey: .title)) ?? ""
        today = (try? c.decode(String.self, forKey: .today)) ?? ""
        start = (try? c.decode(String.self, forKey: .start)) ?? ""
        end = (try? c.decode(String.self, forKey: .end)) ?? ""
        note = (try? c.decode(String.self, forKey: .note)) ?? ""
        groups = try c.decode([Group].self, forKey: .groups)
        milestones = (try? c.decode([Milestone].self, forKey: .milestones)) ?? []
    }

    /// "2026-12-04" ⇒ "04/12" (chỉ cắt chữ — không tính ngày).
    static func short(_ iso: String) -> String {
        let p = iso.split(separator: "-")
        return p.count == 3 ? "\(p[2])/\(p[1])" : iso
    }
}

/// Trục ngày của một nhóm: đổi ngày thành chỗ đứng 0…1.
private struct TimelineAxis {
    let first, last: Int

    init(_ g: TimelineData.Group, _ data: TimelineData) {
        let days = ([g.start, g.end].compactMap { $0 } + g.items.flatMap { [$0.start, $0.end ?? $0.start] } + g.milestones.map(\.on)).compactMap(Self.day)
        first = days.min() ?? Self.day(data.start) ?? 0
        last = max(days.max() ?? Self.day(data.end) ?? 1, first + 1)
    }

    /// Số ngày kể từ một mốc cố định — chỉ để so hai ngày.
    static func day(_ iso: String) -> Int? {
        let p = iso.prefix(10).split(separator: "-").compactMap { Int($0) }
        guard p.count == 3, let d = Calendar(identifier: .gregorian).date(from: DateComponents(timeZone: .gmt, year: p[0], month: p[1], day: p[2])) else { return nil }
        return Int((d.timeIntervalSince1970 / 86_400).rounded())
    }

    func at(_ iso: String, endOfDay: Bool = false) -> Double? {
        Self.day(iso).map { min(1, max(0, Double($0 - first + (endOfDay ? 1 : 0)) / Double(last - first + 1))) }
    }

    /// Hôm nay, nếu còn trong khoảng của nhóm.
    func today(_ iso: String) -> Double? {
        guard let d = Self.day(iso), (first...last).contains(d) else { return nil }
        return (Double(d - first) + 0.5) / Double(last - first + 1)
    }
}

struct TimelineList: View {
    let data: TimelineData
    var open: (CardPage.Open) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            ForEach(data.milestones, id: \.self) { MilestoneLine(m: $0) }
            ForEach(data.groups) { TimelineGroup(group: $0, data: data, open: open) }
            if !data.note.isEmpty { Text(data.note).font(.t12).foregroundStyle(.secondary) }
        }
    }
}

private struct MilestoneLine: View {
    let m: TimelineData.Milestone
    var body: some View {
        Label("\(m.title) \(TimelineData.short(m.on))", systemImage: "diamond.fill").font(.t12m).foregroundStyle(Color.card(m.tone))
    }
}

private struct TimelineGroup: View {
    let group: TimelineData.Group
    let data: TimelineData
    let open: (CardPage.Open) -> Void
    @State private var all = false
    private static let few = 5

    var body: some View {
        let axis = TimelineAxis(group, data), today = axis.today(data.today)
        VStack(alignment: .leading, spacing: 14) {
            tap(group.open) { head(axis, today) }
            ForEach(all ? group.items : Array(group.items.prefix(Self.few))) { it in tap(it.open) { row(it, axis, today) } }
            if group.items.count > Self.few {
                Button(all ? "Thu gọn" : "Xem cả \(group.items.count) việc") { withAnimation(.snappy) { all.toggle() } }
                    .buttonStyle(.plain).font(.t14m).foregroundStyle(Color.accent)
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Color.surface2))
    }

    @ViewBuilder private func tap(_ target: CardPage.Open?, @ViewBuilder _ label: () -> some View) -> some View {
        if let target { Button { open(target) } label: { label().contentShape(Rectangle()) }.buttonStyle(.plain) } else { label() }
    }

    private func head(_ axis: TimelineAxis, _ today: Double?) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(group.title).font(.t16).multilineTextAlignment(.leading).frame(maxWidth: .infinity, alignment: .leading)
                if group.open != nil { Image(systemName: "chevron.right").font(.system(size: 13, weight: .semibold)).foregroundStyle(.tertiary) }
            }
            if !group.subtitle.isEmpty { Text(group.subtitle).font(.t12).foregroundStyle(.secondary).multilineTextAlignment(.leading) }
            ForEach(group.milestones, id: \.self) { MilestoneLine(m: $0) }
            if let s = group.start, let e = group.end {
                let share = group.items.isEmpty ? 0 : Double(group.done ?? 0) / Double(group.items.count)
                Track(height: 8, bars: [.init(from: 0, to: 1, color: .accent.opacity(0.22)), .init(from: 0, to: share, color: .accent)], diamond: nil, today: today).padding(.top, 4)
                HStack { Text(TimelineData.short(s)); Spacer(); Text(TimelineData.short(e)) }
                    .overlay {   // chữ đứng ngay dưới vạch, nhường chỗ cho hai ngày ở hai đầu
                        if let today { GeometryReader { g in Text("Hôm nay").foregroundStyle(Color.bad).position(x: min(max(g.size.width * today, 70), g.size.width - 70), y: g.size.height / 2) } }
                    }
                    .font(.t12).monospacedDigit().foregroundStyle(.secondary)
            }
        }
    }

    private func row(_ it: TimelineData.Item, _ axis: TimelineAxis, _ today: Double?) -> some View {
        let color = Color.card(it.tone), from = axis.at(it.start) ?? 0, to = axis.at(it.end ?? it.start, endOfDay: true) ?? 0
        return VStack(alignment: .leading, spacing: 5) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text(it.title).font(.t14m).lineLimit(2).multilineTextAlignment(.leading).frame(maxWidth: .infinity, alignment: .leading)
                if !it.status.isEmpty { Text(it.status).font(.t12m).foregroundStyle(color) }
            }
            Track(height: 5, bars: it.kind == "milestone" ? [] : [.init(from: from, to: to, color: color)], diamond: it.kind == "milestone" ? (to, color) : nil, today: today)
            HStack(spacing: 10) {
                Text(it.dates).monospacedDigit()
                Spacer(minLength: 0)
                Text(it.who).lineLimit(1)
            }.font(.t12).foregroundStyle(.secondary)
            if !it.flag.isEmpty { Label(it.flag, systemImage: "exclamationmark.triangle.fill").font(.t12).foregroundStyle(Color.warn) }
        }
    }
}

/// Một thanh trên trục ngày: nền mảnh, đoạn màu, hình thoi cho cột mốc, vạch đỏ hôm nay.
private struct Track: View {
    struct Bar { let from, to: Double; let color: Color }
    let height: CGFloat
    let bars: [Bar]
    let diamond: (at: Double, color: Color)?
    let today: Double?

    var body: some View {
        GeometryReader { g in
            let w = g.size.width
            ZStack(alignment: .leading) {
                Capsule().fill(Color.primary.opacity(0.08)).frame(height: height)
                ForEach(Array(bars.enumerated()), id: \.offset) { _, b in
                    if b.to > b.from { Capsule().fill(b.color).frame(width: max(height, w * (b.to - b.from)), height: height).offset(x: min(w * b.from, w - height)) }
                }
                if let diamond { Image(systemName: "diamond.fill").font(.system(size: 11)).foregroundStyle(diamond.color).offset(x: min(max(w * diamond.at - 6, 0), w - 12)) }
                if let today { Rectangle().fill(Color.bad).frame(width: 1.5, height: height + 8).offset(x: w * today) }
            }.frame(maxHeight: .infinity)
        }
        .frame(height: height + 8).accessibilityHidden(true)
    }
}
