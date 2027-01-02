import SwiftUI

// KHỐI LỊCH (kind "calendar" — 0240, cùng hợp đồng với web/src/lib/types.ts ``CalendarData``): server khai mọi thứ (ngày, người, mục, màu, cách tạo, đi ngày);
// app chỉ vẽ. Bố cục như web (kiểu iPhone Duo, 23/12/2026): khung rộng ⇒ ngăn tháng bên trái (CalendarMonth.swift), ngày / tuần / danh sách bên phải; khung hẹp
// (iPhone dọc, máy gập đang gập) ⇒ tháng gập thành dải tuần ở trên. Lưới giờ: Ngày mỗi người một cột, Tuần mỗi ngày một cột (thiếu chỗ ⇒ cuộn ngang, cột giờ đứng yên).
// Đi ngày / đổi chế độ xem / "lịch của ai" = đặt bộ lọc của màn (``screenPick``) rồi tải lại — như web. Thêm lịch: gõ một câu ⇒ máy điền form tạo lịch (ô ✨),
// hoặc mở form trống. Kéo thả dời lịch chỉ có trên web (bản này: bấm mục ⇒ mở hồ sơ / xem chi tiết).

struct CalendarData: Decodable, Hashable {
    struct Option: Decodable, Hashable { let key, title: String }
    struct Pick: Decodable, Hashable { let param, current: String; let options: [Option] }
    struct Nav: Decodable, Hashable {
        let param_view, param_on, prev, next: String
        let views: [Option]
        let who: Pick?
        let unit: Pick?
        let month: MonthLink?
    }
    struct Day: Decodable, Hashable { let on, label: String; let off: String?; let note: Note? }
    struct Lane: Decodable, Hashable { let key, title: String; let subtitle: String?; let me: Bool? }
    struct Kind: Decodable, Hashable { let key, label, tone: String }
    struct Item: Decodable, Hashable, Identifiable {
        let id, lane, title, start, end: String
        let subtitle: String?
        let all_day: Bool?
        let kind, tone, status: String?
        let busy: Bool?
        let open: CardPage.Open?
        var day: String { String(start.prefix(10)) }
        var last: String { String(end.prefix(10)) }
        var allDay: Bool { all_day ?? (start.count <= 10) }
    }
    struct Creator: Decodable, Hashable {
        let key, label, command: String
        let tone: String?
        let preset: [String: JSON]?
        let fields: [String: String]?
    }
    struct Create: Decodable, Hashable { let creators: [Creator]; let understand: String? }

    let title, view, start, end, today, now: String
    let hours: [Int]
    let days: [Day]
    let lanes: [Lane]
    let kinds: [Kind]
    let items: [Item]
    let nav: Nav?
    let create: Create?
    let empty, note: String

    private enum K: String, CodingKey { case title, view, start, end, today, now, hours, days, lanes, kinds, items, nav, create, empty, note }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: K.self)
        title = (try? c.decode(String.self, forKey: .title)) ?? ""
        view = (try? c.decode(String.self, forKey: .view)) ?? "day"
        start = try c.decode(String.self, forKey: .start)
        end = (try? c.decode(String.self, forKey: .end)) ?? start
        today = (try? c.decode(String.self, forKey: .today)) ?? ""
        now = (try? c.decode(String.self, forKey: .now)) ?? ""
        let h = (try? c.decode([Int].self, forKey: .hours)) ?? []
        hours = h.count == 2 && h[0] < h[1] ? h : [7, 21]
        days = (try? c.decode([Day].self, forKey: .days)) ?? []
        lanes = (try? c.decode([Lane].self, forKey: .lanes)) ?? []
        kinds = (try? c.decode([Kind].self, forKey: .kinds)) ?? []
        items = (try? c.decode([Item].self, forKey: .items)) ?? []
        nav = try? c.decodeIfPresent(Nav.self, forKey: .nav)
        create = try? c.decodeIfPresent(Create.self, forKey: .create)
        empty = (try? c.decode(String.self, forKey: .empty)) ?? "Chưa có lịch."
        note = (try? c.decode(String.self, forKey: .note)) ?? ""
    }

    /// Phút trong ngày của "yyyy-mm-ddTHH:MM…" (giờ công ty server đã đổi sẵn — không đọc đồng hồ / múi máy).
    static func minutes(_ iso: String) -> Int {
        let s = Array(iso)
        guard s.count >= 16, let h = Int(String(s[11...12])), let m = Int(String(s[14...15])) else { return 0 }
        return h * 60 + m
    }

    static func hhmm(_ m: Int) -> String { String(format: "%02d:%02d", max(0, m) / 60, max(0, m) % 60) }

    /// Khoảng phút của mục trong ``day`` (mục qua đêm bị cắt ở 24:00).
    func span(_ i: Item, on day: String) -> (Int, Int) {
        let s = i.day < day ? 0 : Self.minutes(i.start)
        let e = String(i.end.prefix(10)) > day ? 24 * 60 : Self.minutes(i.end)
        return (s, max(e, s + 15))
    }

    /// Đầu vào lệnh tạo lịch từ ngày / giờ / tiêu đề (như web ``createPayload``): tên trường do server khai ở ``fields`` của cách tạo.
    static func payload(_ c: Creator, day: String, start: Int, end: Int, title: String) -> [String: JSON] {
        let f = c.fields ?? [:]
        var out: [String: JSON] = [:]
        if let k = f["day"] { out[k] = .string(day) }
        if let k = f["start"] { out[k] = .string(hhmm(start)) }
        if let k = f["end"] { out[k] = .string(hhmm(end)) }
        if let k = f["minutes"] { out[k] = .number(Double(max(0, end - start))) }
        if let k = f["title"], !title.trimmingCharacters(in: .whitespaces).isEmpty { out[k] = .string(title) }
        return out
    }
}

struct CalendarBlockView: View {
    let block: CalendarData
    let onOpen: (CardPage.Open) -> Void
    /// Mở form tạo lịch (ô máy đoán là chip ✨ — ``ActionSpec.values``).
    let onCreate: (ActionSpec) -> Void
    @Environment(\.screenPick) private var pick
    @Environment(\.inPlace) private var inPlace
    @Environment(\.rowEdge) private var around
    @Environment(\.screenChips) private var chips
    @State private var me = UUID()
    @Environment(Desk.self) private var desk: Desk?
    @State private var width: CGFloat = 0
    @State private var adding = false
    @State private var shown: CalendarData.Item?
    @State private var folded = true
    /// Tháng đang lật xem ("" = tháng của ngày đang xem) và dữ liệu tháng máy chủ vừa trả.
    @State private var browsing = ""
    @State private var got: (link: CalendarData.MonthLink, month: CalendarData.Month)?

    private static let split: CGFloat = 700   // từ đây ngăn tháng đứng hẳn bên trái (đo bề rộng KHỐI, không theo loại máy)
    private static let roomy: CGFloat = 900   // từ đây ngăn phải đủ chỗ cho cụm ‹ Hôm nay ›; hẹp hơn: "Hôm nay" ở ngăn tháng
    private static let side: CGFloat = 304

    private var nav: CalendarData.Nav? { pick == nil ? nil : block.nav }
    private var creators: [CalendarData.Creator] { block.create?.creators ?? [] }
    private var hasMonth: Bool { nav?.month != nil }
    private var two: Bool { width >= Self.split && hasMonth }

    private var on: String { browsing.isEmpty ? block.start : browsing }
    private var month: CalendarData.Month {
        if let got, got.link == nav?.month, got.month.month == on.prefix(7) { return got.month }
        return CalendarDates.bareMonth(on)
    }

    var body: some View {
        Group {
            if width == 0 {
                Color.clear.frame(height: 420)   // chưa đo được bề rộng: chờ một nhịp, khỏi nháy từ khổ hẹp sang khổ rộng
            } else if two {
                HStack(alignment: .top, spacing: 0) {
                    VStack(alignment: .leading, spacing: 18) {
                        monthPane(folded: false, onFold: nil)
                        VStack(alignment: .leading, spacing: 8) { legend; note }.padding(.leading, 4)
                    }
                    .padding(16).frame(width: Self.side)
                    VStack(spacing: 0) {
                        VStack(alignment: .leading, spacing: 10) { toolbar(wide: width >= Self.roomy); scopes }.padding(.horizontal, 16).padding(.top, 14).padding(.bottom, 12)
                        Rectangle().fill(Color.hairline).frame(height: 1)
                        content(width - Self.side - 1, scrolls: true)
                    }
                    .overlay(alignment: .leading) { Rectangle().fill(Color.hairline).frame(width: 1) }
                }
                .containerRelativeFrame(.vertical, alignment: .top) { h, _ in max(520, h) }   // vừa đúng phần nhìn thấy của thẻ: giờ cuộn trong khối, tháng đứng yên
            } else {
                VStack(spacing: 0) {
                    VStack(alignment: .leading, spacing: 10) {
                        if hasMonth {
                            monthPane(folded: folded) { withAnimation(.snappy(duration: 0.22)) { folded.toggle() }; browsing = "" }
                            if !inPlace || block.view == "day" { dayTitle(small: true) }   // tuần / danh sách: dải ngày đã tô ở trên
                        } else { toolbar(wide: width >= BlockLayout.wide) }
                        if inPlace { scopeRow } else { scopes }
                        if !hasMonth || !folded { legend }
                        note
                    }
                    .padding(inPlace ? .bottom : .all, 12)
                    Group {
                        Rectangle().fill(Color.hairline).frame(height: 1)
                        content(width + 2 * bleed, scrolls: false)
                    }
                    .padding(.horizontal, -bleed)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(Color.surface)
        .modifier(Boxed(on: !inPlace || two))
        .preference(key: StageAdd.Key.self, value: inPlace && !two && !creators.isEmpty ? StageAdd(owner: me, label: "Thêm lịch") { adding = true } : nil)
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
        .onChange(of: block.start) { browsing = "" }
        .task(id: MonthKey(link: nav?.month, first: CalendarDates.first(ofMonth: on), block: block)) { await loadMonth() }
        .sheet(isPresented: $adding) { CalendarAddSheet(block: block) { adding = false; if let a = $0 { onCreate(a) } } }
        .sheet(item: $shown) { i in CalendarItemSheet(block: block, item: i) }
    }

    /// Màn riêng: danh sách và lưới giờ chạy ra sát hai mép màn.
    private var bleed: CGFloat { inPlace ? around : 0 }

    private struct Boxed: ViewModifier {
        let on: Bool
        func body(content: Content) -> some View {
            let shape = RoundedRectangle(cornerRadius: 18, style: .continuous)
            if on { content.clipShape(shape).overlay(shape.strokeBorder(Color.hairline)) } else { content }
        }
    }

    /// Khối đổi (vừa thêm / dời lịch) ⇒ hỏi lại tháng; hỏng ⇒ vẫn còn lịch trơn.
    private struct MonthKey: Hashable { let link: CalendarData.MonthLink?; let first: String; let block: CalendarData }

    private func loadMonth() async {
        guard let desk, let link = nav?.month else { return }
        var input = link.input ?? [:]
        input["on"] = .string(CalendarDates.first(ofMonth: on))
        guard let m: CalendarData.Month = try? await desk.api.data(link.query, input), m.usable, !Task.isCancelled else { return }
        got = (link, m)
    }

    private func tap(_ i: CalendarData.Item) { if let o = i.open { onOpen(o) } else { shown = i } }

    private func go(_ day: String?) { if let nav { pick?.set(nav.param_on, day == block.today ? nil : day) } }

    @ViewBuilder private func content(_ w: CGFloat, scrolls: Bool) -> some View {
        if block.view == "agenda" {
            if scrolls { ScrollView(.vertical) { CalendarList(block: block, tap: tap) }.frame(maxHeight: .infinity) } else { CalendarList(block: block, tap: tap) }
        } else {
            CalendarGrid(block: block, columns: columns, width: w, scrolls: scrolls, tap: tap).id(block.view)
        }
    }

    // MARK: đầu lịch

    private func monthPane(folded: Bool, onFold: (() -> Void)?) -> some View {
        CalendarMonthPane(month: month, block: block, folded: folded, onFold: onFold,
                          onPick: { d in go(d); if !two { withAnimation(.snappy(duration: 0.22)) { self.folded = true } } }, onShow: { browsing = $0 }) {
            if two {
                if width < Self.roomy { todayButton }
            } else {
                if folded { navPill }
                if !inPlace { addButton(wide: false) }
            }
        }
    }

    private func dayTitle(small: Bool) -> some View {
        let n = block.view == "day" ? block.days.first?.note : nil
        return VStack(alignment: .leading, spacing: 1) {
            Text(block.title).font(small ? .t16 : .t20).lineLimit(1).minimumScaleFactor(0.8)
            if let n {
                HStack(spacing: 4) {
                    if let name = n.name, !name.isEmpty { Text(name).fontWeight(.medium).foregroundStyle(Color.bad); Text("·").foregroundStyle(.secondary) }
                    Text(n.label).foregroundStyle(.secondary)
                }
                .font(.t14).lineLimit(1)
            }
        }
        .padding(.leading, small ? 4 : 0)
    }

    private func toolbar(wide: Bool) -> some View {
        HStack(alignment: .top, spacing: 8) {
            dayTitle(small: false)
            Spacer(minLength: 8)
            if wide || !hasMonth { navPill }
            addButton(wide: wide)
        }
    }

    @ViewBuilder private var todayButton: some View {
        if nav != nil {
            let here = block.today >= block.start && block.today <= block.end && block.view != "agenda"
            Button("Hôm nay") { go(nil); browsing = "" }.buttonStyle(.plain).font(.t14m).foregroundStyle(here ? Color.secondary : Color.accent).disabled(here).fixedSize()
        }
    }

    @ViewBuilder private var navPill: some View {
        if let nav {
            HStack(spacing: 0) {
                CalendarRoundButton(symbol: "chevron.left", label: "Trước") { go(nav.prev) }
                todayButton
                CalendarRoundButton(symbol: "chevron.right", label: "Sau") { go(nav.next) }
            }
            .background(Capsule().fill(Color.surface2))
        }
    }

    @ViewBuilder private func addButton(wide: Bool) -> some View {
        if !creators.isEmpty {
            Button { adding = true } label: {
                HStack(spacing: 6) {
                    Image(systemName: "plus").font(.system(size: 15, weight: .semibold))
                    if wide { Text("Thêm lịch").font(.t14m) }
                }
                .foregroundStyle(.white).padding(.horizontal, wide ? 14 : 0).frame(minWidth: 34, minHeight: 34).background(Capsule().fill(Color.accent)).contentShape(Capsule())
            }
            .buttonStyle(.plain).fixedSize().accessibilityLabel("Thêm lịch").help("Thêm lịch")
        }
    }

    private func viewPicker(_ nav: CalendarData.Nav) -> some View {
        Picker("Xem theo", selection: Binding(get: { block.view }, set: { pick?.set(nav.param_view, $0) })) {
            ForEach(nav.views, id: \.key) { Text($0.title).tag($0.key) }
        }
        .pickerStyle(.segmented).labelsHidden().segmentedFit()
    }

    /// Màn riêng trên iPhone: MỘT hàng vuốt ngang cho chế độ xem, lịch của ai và ô lọc của màn.
    @ViewBuilder private var scopeRow: some View {
        if let nav {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    viewPicker(nav)
                    if let who = nav.who {
                        chip(who, label: "Lịch của") { pick?.set(who.param, $0) }
                        if who.current != "me", let unit = nav.unit { chip(unit, label: "Đơn vị") { pick?.set(unit.param, $0.isEmpty ? nil : $0) } }
                    }
                    chips?()
                }
            }
            .modifier(EdgeToEdge())
        }
    }

    private func chip(_ p: CalendarData.Pick, label: String, set: @escaping (String) -> Void) -> some View {
        Menu {
            Picker(label, selection: Binding(get: { p.current }, set: set)) { ForEach(p.options, id: \.key) { Text($0.title).tag($0.key) } }
        } label: {
            HStack(spacing: 4) {
                Text(p.options.first { $0.key == p.current }?.title ?? label).foregroundStyle(Color.primary).lineLimit(1)
                Image(systemName: "chevron.down").font(.system(size: 10, weight: .semibold)).foregroundStyle(.secondary)
            }
            .font(.t12m).padding(.horizontal, 10).frame(height: 32).background(Capsule().fill(Color.surface2))
        }
        .buttonStyle(.plain).accessibilityLabel(label)
    }

    /// Chế độ xem · lịch của ai.
    @ViewBuilder private var scopes: some View {
        if let nav {
            FlowRow(spacing: 8) {
                viewPicker(nav)
                if let who = nav.who {
                    Picker("Lịch của", selection: Binding(get: { who.current }, set: { pick?.set(who.param, $0) })) {
                        ForEach(who.options, id: \.key) { Text($0.title).tag($0.key) }
                    }
                    .pickerStyle(.segmented).labelsHidden().segmentedFit()
                    if who.current != "me", let unit = nav.unit {
                        Picker("Đơn vị", selection: Binding(get: { unit.current }, set: { pick?.set(unit.param, $0.isEmpty ? nil : $0) })) {
                            ForEach(unit.options, id: \.key) { Text($0.title).tag($0.key) }
                        }
                        .pickerStyle(.menu).labelsHidden().fixedSize()
                    }
                }
            }
        }
    }

    private var usedKinds: [CalendarData.Kind] {
        let used = Set(block.items.compactMap(\.kind))
        return block.kinds.filter { used.contains($0.key) }
    }

    @ViewBuilder private var legend: some View {
        if !usedKinds.isEmpty {
            let row = ForEach(usedKinds, id: \.key) { k in
                HStack(spacing: 7) { Circle().fill(Color.named(k.tone) ?? .accentColor).frame(width: 9, height: 9); Text(k.label) }.font(.t12).foregroundStyle(.secondary)
            }
            if two { VStack(alignment: .leading, spacing: 8) { row } } else { FlowRow(spacing: 12) { row }.padding(.leading, 4) }
        }
    }

    @ViewBuilder private var note: some View {
        if !block.note.isEmpty { Text(block.note).font(.t12).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true).padding(.leading, two ? 0 : 4) }
    }

    /// Cột lưới: Ngày có người ⇒ mỗi người một cột; còn lại mỗi ngày một cột.
    private var columns: [CalendarGrid.Column] {
        if block.view == "day", !block.lanes.isEmpty {
            return block.lanes.map { .init(id: $0.key, day: block.start, lane: $0, info: nil) }
        }
        return block.days.map { .init(id: $0.on, day: $0.on, lane: nil, info: $0) }
    }
}

// MARK: - Lưới giờ

struct CalendarGrid: View {
    struct Column: Identifiable { let id, day: String; let lane: CalendarData.Lane?; let info: CalendarData.Day? }
    let block: CalendarData
    let columns: [Column]
    let width: CGFloat
    /// Khung rộng: lưới tự cuộn dọc trong khối, mở ra ở giờ có việc. Khung hẹp: lưới cao hết cỡ, cả trang cuộn.
    let scrolls: Bool
    let tap: (CalendarData.Item) -> Void
    private let hour: CGFloat = 56
    private let gutter: CGFloat = 56
    private let narrowest: CGFloat = 88

    private var h0: Int { block.hours[0] }
    private var h1: Int { block.hours[1] }
    private func y(_ m: Int) -> CGFloat { CGFloat(m - h0 * 60) * hour / 60 }
    private var column: CGFloat { max(columns.count > 1 ? narrowest : 0, (width - gutter) / CGFloat(max(1, columns.count))) }
    /// Cột không vừa ⇒ cuộn ngang; cột giờ đứng yên bên trái.
    private var slides: Bool { gutter + column * CGFloat(columns.count) > width + 1 }
    /// Một cột của chính mình / của ngày đang xem: tên đã ở tiêu đề, không lặp ở đầu cột.
    private var heads: Bool { columns.count > 1 || (columns.first?.lane).map { $0.me != true } ?? false }
    private var now: Int { CalendarData.minutes(block.now) }
    private var nowOn: Bool { block.days.contains { $0.on == block.today } && now >= h0 * 60 && now <= h1 * 60 }

    private func items(_ c: Column) -> [CalendarData.Item] {
        block.items.filter { i in (c.lane == nil || i.lane == c.lane?.key) && i.day <= c.day && i.last >= c.day }.uniqued()
    }

    var body: some View {
        ScrollViewReader { reader in
            Group {
                if slides {
                    ScrollView(.horizontal) { table.frame(width: gutter + column * CGFloat(columns.count)) }.scrollIndicators(.hidden)
                } else { table }
            }
            .onAppear {
                if scrolls { reader.scrollTo("h\(firstHour)", anchor: .top) }
                if slides, columns.contains(where: { $0.day == block.today }) { reader.scrollTo("c\(block.today)", anchor: .center) }
            }
        }
        .overlay(alignment: .top) {
            if block.items.isEmpty {
                // câu trống của máy chủ nói thao tác trên lưới giờ của web (nhấn đúp, kéo) — app thêm bằng nút "+"
                Text("Chưa có lịch.").font(.t14).foregroundStyle(.secondary).padding(.horizontal, 14).padding(.vertical, 10)
                    .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.surface)).padding(.top, 120)
            }
        }
    }

    /// Hôm nay: trước giờ hiện tại một tiếng (hoặc mục sớm nhất); ngày khác: mục sớm nhất, không có thì 8 giờ.
    private var firstHour: Int {
        let first = block.items.filter { !$0.allDay }.map { CalendarData.minutes($0.start) }.min()
        let m = nowOn ? min(now - 60, first ?? now) : first ?? 8 * 60
        return min(max(h0, m / 60), h1 - 1)
    }

    private var table: some View {
        VStack(spacing: 0) {
            if heads { headRow; line }
            allDayRow
            if scrolls { ScrollView(.vertical) { hours }.frame(maxHeight: .infinity) } else { hours }
        }
    }

    private var line: some View { Rectangle().fill(Color.hairline).frame(height: 1) }
    private func rule(_ on: Bool) -> some View { Rectangle().fill(on ? Color.hairline : .clear).frame(width: 1) }

    /// Ô ở cột giờ: nền đặc, đứng yên khi cuộn ngang.
    private func pinned<V: View>(@ViewBuilder _ v: () -> V) -> some View {
        let slides = slides
        return v().background(Color.surface)
            .visualEffect { c, g in c.offset(x: slides ? max(0, -g.frame(in: .scrollView(axis: .horizontal)).minX) : 0) }
            .zIndex(3)
    }

    private var headRow: some View {
        HStack(spacing: 0) {
            pinned { Color.clear.frame(width: gutter) }
            ForEach(columns) { c in
                head(c).padding(.vertical, 7).padding(.horizontal, 6).frame(width: column, alignment: c.lane == nil ? .center : .leading)
                    .overlay(alignment: .leading) { rule(true) }.id("c\(c.id)")
            }
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private func head(_ c: Column) -> some View {
        if let lane = c.lane {
            HStack(spacing: 8) {
                Initials(name: (lane.subtitle ?? "").isEmpty ? lane.title : lane.subtitle!, size: 24)
                VStack(alignment: .leading, spacing: 0) {
                    Text(lane.title).font(.t12m).foregroundStyle(lane.me == true ? Color.accent : .primary)
                    if let s = lane.subtitle, !s.isEmpty { Text(s).font(.system(size: 11)).foregroundStyle(.secondary) }
                }
                .lineLimit(1)
            }
        } else if let d = c.info {
            let today = d.on == block.today
            VStack(spacing: 1) {
                Text(d.label.split(separator: " ").dropLast().joined(separator: " ")).font(.system(size: 11)).foregroundStyle(today ? Color.bad : .secondary)
                Text("\(CalendarDates.dayNumber(d.on))").font(.system(size: 17, weight: today ? .semibold : .regular)).monospacedDigit()
                    .foregroundStyle(today ? Color.white : (d.off ?? "").isEmpty ? Color.primary : Color.secondary)
                    .frame(width: 29, height: 29).background(Circle().fill(today ? Color.bad : .clear))
                if let n = d.note {
                    let feast = !(n.name ?? "").isEmpty
                    Text(n.short).font(.system(size: 10, weight: feast || n.strong == true ? .semibold : .regular)).monospacedDigit()
                        .foregroundStyle(feast ? Color.bad : n.strong == true ? Color.primary : Color.secondary)
                }
            }
        }
    }

    @ViewBuilder private var allDayRow: some View {
        if block.items.contains(where: \.allDay) {
            HStack(alignment: .top, spacing: 0) {
                pinned { Text("Cả ngày").font(.system(size: 11)).foregroundStyle(.secondary).padding(.trailing, 8).frame(width: gutter, alignment: .trailing).padding(.vertical, 6) }
                ForEach(columns) { c in
                    VStack(alignment: .leading, spacing: 3) {
                        ForEach(items(c).filter(\.allDay)) { i in Button { tap(i) } label: { chip(i) }.buttonStyle(.plain) }
                    }
                    .padding(4).frame(width: column, alignment: .topLeading)
                }
            }
            line
        }
    }

    private func chip(_ i: CalendarData.Item) -> some View {
        Text(i.title).font(.t12m).lineLimit(1).padding(.horizontal, 8).padding(.vertical, 3).frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 7, style: .continuous).fill(CalendarList.color(i).opacity(0.18)))
    }

    private var hours: some View {
        HStack(alignment: .top, spacing: 0) {
            pinned {
                ZStack(alignment: .topTrailing) {
                    Color.clear
                    VStack(spacing: 0) { ForEach(h0..<h1, id: \.self) { h in Color.clear.frame(height: hour).id("h\(h)") } }
                    ForEach(h0..<h1, id: \.self) { h in
                        // giờ sát vạch "bây giờ" nhường chỗ cho viên giờ hiện tại
                        if h > h0, !(nowOn && abs(now - h * 60) < 14) {
                            Text(String(format: "%02d:00", h)).font(.system(size: 11)).monospacedDigit().foregroundStyle(.secondary)
                                .frame(height: 14).offset(x: -8, y: y(h * 60) - 7)
                        }
                    }
                    if nowOn {
                        Text(CalendarData.hhmm(now)).font(.system(size: 11, weight: .semibold)).monospacedDigit().foregroundStyle(.white)
                            .padding(.horizontal, 6).frame(height: 18).background(Capsule().fill(Color.bad)).offset(x: -4, y: y(now) - 9)
                    }
                }
                .frame(width: gutter, height: CGFloat(h1 - h0) * hour)
            }
            ForEach(columns) { c in lane(c) }
        }
        .padding(.bottom, 10)
    }

    private func lane(_ c: Column) -> some View {
        let timed = items(c).filter { !$0.allDay }
        let slots = Self.slots(timed.map { ($0.id, block.span($0, on: c.day)) })
        let today = c.day == block.today
        return ZStack(alignment: .topLeading) {
            Color.clear
            ForEach((h0 + 1)..<h1, id: \.self) { h in Rectangle().fill(Color.hairline).frame(height: 1).offset(y: y(h * 60)) }
            ForEach(timed) { i in
                let (s, e) = block.span(i, on: c.day)
                let (slot, of) = slots[i.id] ?? (0, 1)
                let w = (column - 4) / CGFloat(of), top = y(max(s, h0 * 60)), tall = max(20, y(e) - top - 2)
                Button { tap(i) } label: { box(i, s, e, w: w - 2, h: tall) }.buttonStyle(.plain).offset(x: 3 + CGFloat(slot) * w, y: top + 1)
            }
            if nowOn {
                // tuần: vạch mờ chạy ngang mọi ngày, đậm ở hôm nay
                Rectangle().fill(Color.bad.opacity(today ? 1 : 0.25)).frame(height: today ? 2 : 1).offset(y: y(now) - (today ? 1 : 0.5)).allowsHitTesting(false)
                if today { Circle().fill(Color.bad).frame(width: 8, height: 8).offset(x: -4, y: y(now) - 4).allowsHitTesting(false) }
            }
        }
        .frame(width: column, height: CGFloat(h1 - h0) * hour)
        .background(!(c.info?.off ?? "").isEmpty && columns.count > 1 ? Color.surface2.opacity(0.6) : .clear)
        .overlay(alignment: .leading) { rule(columns.count > 1) }
    }

    private func box(_ i: CalendarData.Item, _ s: Int, _ e: Int, w: CGFloat, h: CGFloat) -> some View {
        let color = CalendarList.color(i), busy = i.busy == true
        let ink = busy ? Color.secondary : color.mix(with: .primary, by: 0.55)
        let shape = RoundedRectangle(cornerRadius: 9, style: .continuous)
        return Group {
            if h < 32 {
                HStack(spacing: 4) { Text(i.title).font(.t12m).fontWeight(.semibold); if w > 130 { Text(CalendarData.hhmm(s)).font(.t12).monospacedDigit().opacity(0.75) } }
                    .lineLimit(1).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
            } else {
                VStack(alignment: .leading, spacing: 1) {
                    Text(i.title).font(.t12m).fontWeight(.semibold).lineLimit(max(1, min(3, Int((h - 24) / 15))))
                    if w >= 84 {
                        Text("\(CalendarData.hhmm(s)) – \(CalendarData.hhmm(e))").font(.t12).monospacedDigit().opacity(0.75).lineLimit(1)
                        if h > 58, let sub = i.subtitle, !sub.isEmpty { Text(sub).font(.t12).opacity(0.75).lineLimit(1) }
                    }
                }
                .padding(.vertical, 5).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            }
        }
        .foregroundStyle(ink)
        .padding(.leading, 12).padding(.trailing, w < 84 ? 1 : 6)
        .frame(width: max(0, w), height: h)
        .background(shape.fill(color.opacity(busy ? 0.1 : i.status == "tentative" ? 0.08 : 0.17)))
        .background(shape.fill(Color.surface))   // nền đặc: vạch giờ không lộ qua hộp lịch
        .overlay { if i.status == "tentative" { shape.strokeBorder(color, style: StrokeStyle(lineWidth: 1, dash: [4, 3])) } }
        .overlay(alignment: .leading) { Capsule().fill(color.opacity(busy ? 0.4 : 1)).frame(width: 3).padding(.vertical, 4).padding(.leading, 4) }
        .clipShape(shape).contentShape(shape)
        .opacity(i.status == "done" ? 0.6 : 1)
    }

    /// Mục chồng giờ chia nhau bề ngang: cụm mục chồng nhau ⇒ mỗi mục một rãnh (rãnh trống đầu tiên), cả cụm chung số rãnh.
    static func slots(_ xs: [(String, (Int, Int))]) -> [String: (Int, Int)] {
        var out: [String: (Int, Int)] = [:]
        var cluster: [(String, Int)] = []
        var ends: [Int] = []
        var clusterEnd = -1
        func flush() { for (id, s) in cluster { out[id] = (s, max(1, ends.count)) }; cluster = []; ends = [] }
        for (id, (s, e)) in xs.sorted(by: { $0.1.0 < $1.1.0 }) {
            if s >= clusterEnd { flush(); clusterEnd = e } else { clusterEnd = max(clusterEnd, e) }
            if let k = ends.firstIndex(where: { $0 <= s }) { ends[k] = e; cluster.append((id, k)) } else { ends.append(e); cluster.append((id, ends.count - 1)) }
        }
        flush()
        return out
    }
}

private extension Array where Element == CalendarData.Item {
    /// Lịch chung nhiều người: máy chủ gửi mỗi người một dòng ⇒ xem gộp (tuần, danh sách) chỉ giữ một.
    func uniqued() -> [CalendarData.Item] {
        var seen = Set<String>()
        return filter { seen.insert($0.id).inserted }
    }
}

// MARK: - Danh sách theo ngày

struct CalendarList: View {
    let block: CalendarData
    let tap: (CalendarData.Item) -> Void

    static func color(_ i: CalendarData.Item) -> Color { i.busy == true ? .gray : (Color.named(i.tone) ?? .accentColor) }

    private var groups: [(CalendarData.Day, [CalendarData.Item])] {
        block.days.map { d in
            (d, block.items.filter { $0.day <= d.on && $0.last >= d.on }.uniqued()
                .sorted { ($0.allDay ? -1 : CalendarData.minutes($0.start)) < ($1.allDay ? -1 : CalendarData.minutes($1.start)) })
        }
        .filter { !$0.1.isEmpty || $0.0.on == block.today }
    }

    var body: some View {
        if block.items.isEmpty {
            Text("Chưa có lịch.").font(.t14).foregroundStyle(.secondary).frame(maxWidth: .infinity).padding(.vertical, 32)
        } else {
            VStack(alignment: .leading, spacing: 0) {
                ForEach(groups, id: \.0.on) { d, xs in
                    head(d)
                    Rectangle().fill(Color.hairline).frame(height: 1)
                    if xs.isEmpty {
                        Text("Hôm nay chưa có lịch.").font(.t14).foregroundStyle(.secondary).padding(.horizontal, 16).padding(.vertical, 12)
                    } else {
                        VStack(spacing: 0) { ForEach(xs) { i in Button { tap(i) } label: { row(i, on: d.on) }.buttonStyle(.plain) } }.padding(.vertical, 4)
                    }
                }
            }
            .padding(.bottom, 12)
        }
    }

    private func head(_ d: CalendarData.Day) -> some View {
        let today = d.on == block.today
        return FlowRow(spacing: 6) {
            Text(today ? "Hôm nay · \(d.label)" : d.label).font(.t14m).fontWeight(.semibold).foregroundStyle(today ? Color.bad : .primary)
            if let n = d.note { Text([n.name, n.label].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")).font(.t12).foregroundStyle(.secondary) }
        }
        .padding(.horizontal, 16).padding(.top, 16).padding(.bottom, 7)
    }

    private func row(_ i: CalendarData.Item, on day: String) -> some View {
        let (s, e) = block.span(i, on: day)
        return HStack(spacing: 12) {
            VStack(alignment: .trailing, spacing: 1) {
                if i.allDay { Text("Cả ngày").foregroundStyle(.secondary) } else {
                    Text(CalendarData.hhmm(s))
                    Text(CalendarData.hhmm(e)).foregroundStyle(.secondary)
                }
            }
            .font(.t12).monospacedDigit().frame(width: 52, alignment: .trailing)
            Capsule().fill(Self.color(i)).frame(width: 4).frame(minHeight: 34)
            VStack(alignment: .leading, spacing: 1) {
                Text(i.title).font(.t14m).foregroundStyle(i.busy == true ? .secondary : .primary).lineLimit(2)
                let lane = block.lanes.count > 1 ? block.lanes.first { $0.key == i.lane }?.title : nil
                let sub = [i.subtitle, lane].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
                if !sub.isEmpty { Text(sub).font(.t12).foregroundStyle(.secondary).lineLimit(2) }
            }
            Spacer(minLength: 0)
            if i.open != nil { Image(systemName: "chevron.right").font(.t12).foregroundStyle(.tertiary) }
        }
        .padding(.horizontal, 12).padding(.vertical, 7)
        .fixedSize(horizontal: false, vertical: true).contentShape(Rectangle())
    }
}

// MARK: - Thêm lịch: gõ một câu ⇒ máy điền form; hoặc mở form trống

private struct CalendarAddSheet: View {
    let block: CalendarData
    let done: (ActionSpec?) -> Void
    @Environment(Desk.self) private var desk: Desk?
    @State private var said = ""
    @State private var thinking = false
    @State private var error = ""

    private var creators: [CalendarData.Creator] { block.create?.creators ?? [] }

    var body: some View {
        NavigationStack {
            Form {
                if let understand = block.create?.understand, !understand.isEmpty {
                    Section {
                        TextField("Thứ 5 2h chiều gặp khách", text: $said)
                            .onSubmit { Task { await fill(understand) } }
                        Button { Task { await fill(understand) } } label: {
                            HStack { if thinking { ProgressView().controlSize(.small) }; Text("Điền hộ") }
                        }
                        .disabled(said.trimmingCharacters(in: .whitespaces).isEmpty || thinking)
                        if !error.isEmpty { Text(error).font(.t12).foregroundStyle(Color.bad) }
                    } header: { Text("Gõ một câu, máy điền hộ") } footer: { Text("Máy điền ngày, giờ, tiêu đề vào form — anh/chị xem lại rồi Lưu.") }
                }
                Section("Hoặc tự điền") {
                    ForEach(creators, id: \.key) { c in
                        Button {
                            let s = defaultStart
                            done(spec(c, values: CalendarData.payload(c, day: defaultDay, start: s, end: s + 60, title: "")))
                        } label: {
                            HStack { Circle().fill(Color.named(c.tone) ?? .accentColor).frame(width: 8, height: 8); Text(c.label) }
                        }
                    }
                }
            }
            .formStyle(.grouped)
            .navigationTitle("Thêm lịch")
            .toolbar { ToolbarItem(placement: .cancellationAction) { CloseButton { done(nil) } } }
        }
        #if os(macOS)
        .frame(minWidth: 420, minHeight: 340)
        #endif
    }

    private var defaultDay: String { block.today >= block.start && block.today <= block.end ? block.today : block.start }
    /// Hôm nay ⇒ giờ tròn kế tiếp (≤ 22:00 để giờ kết thúc còn trong ngày); ngày khác ⇒ 9:00.
    private var defaultStart: Int {
        defaultDay == block.today ? min(22 * 60, (CalendarData.minutes(block.now) / 60 + 1) * 60) : 9 * 60
    }

    private func spec(_ c: CalendarData.Creator, values: [String: JSON]) -> ActionSpec {
        ActionSpec(command: c.command, title: c.label, style: "primary", bind: [:], preset: c.preset ?? [:], when: [:], importable: false, values: values)
    }

    private func fill(_ understand: String) async {
        guard let desk, !said.trimmingCharacters(in: .whitespaces).isEmpty else { return }
        thinking = true; error = ""
        defer { thinking = false }
        do {
            let g: [String: JSON] = try await desk.api.data(understand, ["text": .string(said), "on": .string(block.start)])
            let c = creators.first { $0.key == g["creator"]?.text } ?? creators.first
            guard let c else { return }
            let (h, m) = { () -> (Int, Int) in
                let p = (g["start"]?.text ?? "09:00").split(separator: ":").compactMap { Int($0) }
                return (p.first ?? 9, p.count > 1 ? p[1] : 0)
            }()
            let s = h * 60 + m
            let len: Int = { if case .number(let n) = g["minutes"] ?? .null, n > 0 { return Int(n) }; return 60 }()
            done(spec(c, values: CalendarData.payload(c, day: g["day"]?.text ?? defaultDay, start: s, end: s + len, title: g["title"]?.text ?? "")))
        } catch {
            self.error = error.localizedDescription
        }
    }
}

/// Mục không có hồ sơ để mở (lịch riêng, "Bận"): xem nhanh giờ + ghi chú.
private struct CalendarItemSheet: View {
    let block: CalendarData
    let item: CalendarData.Item
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        let (s, e) = block.span(item, on: item.day)
        NavigationStack {
            Form {
                Section {
                    LabeledContent("Ngày", value: block.days.first { $0.on == item.day }?.label ?? item.day)
                    LabeledContent("Giờ", value: item.allDay ? "Cả ngày" : "\(CalendarData.hhmm(s))–\(CalendarData.hhmm(e))")
                    if let lane = block.lanes.first(where: { $0.key == item.lane }) { LabeledContent("Của", value: lane.title) }
                    if let sub = item.subtitle, !sub.isEmpty { Text(sub).font(.t14).foregroundStyle(.secondary) }
                }
            }
            .formStyle(.grouped)
            .navigationTitle(item.busy == true ? "Bận" : item.title)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Xong") { dismiss() } } }
        }
        #if os(macOS)
        .frame(minWidth: 360, minHeight: 240)
        #endif
    }
}
