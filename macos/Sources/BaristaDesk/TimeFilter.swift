import SwiftUI

/// Khoảng thời gian của một màn (``span`` của ô ngày — máy chủ khai): ô Kỳ nếu có, và hai ô ngày. App vẽ thành MỘT chỗ chọn.
struct TimeFields: Equatable {
    let pick: FieldSpec?
    let from, to: FieldSpec

    var title: String { pick?.label ?? "Thời gian" }
    var keys: Set<String> { Set([pick?.key, from.key, to.key].compactMap { $0 }) }

    static func of(_ fields: [FieldSpec]) -> TimeFields? {
        guard let a = fields.first(where: { $0.span == "from" }), let b = fields.first(where: { $0.span == "to" }) else { return nil }
        return TimeFields(pick: fields.first { $0.options?.contains { $0.value == "custom" } == true }, from: a, to: b)
    }

    func picked(_ v: Input) -> String { pick.map { v[$0.key]?.text ?? $0.default?.text ?? "" } ?? "" }

    /// Đang xem theo khoảng ngày riêng.
    func isCustom(_ v: Input) -> Bool { pick == nil ? !(day(from, v).isEmpty && day(to, v).isEmpty) : picked(v) == "custom" }

    /// Chữ trên nút: "Tháng trước", hoặc "01/11/2026 – 15/12/2026". Đầu nào trống thì nói máy chủ hiểu là gì ("Đầu năm").
    func shown(_ v: Input) -> String {
        if let pick, !isCustom(v) { return pick.options?.first { $0.value == picked(v) }?.label ?? "Tất cả" }
        return [from, to].map { day($0, v).isEmpty ? $0.placeholder ?? "…" : Fmt.date(day($0, v)) }.joined(separator: " – ")
    }

    func day(_ f: FieldSpec, _ v: Input) -> String { v[f.key]?.text ?? "" }

    /// Chọn kỳ có sẵn ⇒ bỏ hai ngày; chọn ngày ⇒ kỳ là "custom".
    func set(pick value: String) -> [String: JSON?] { [pick!.key: .string(value), from.key: nil, to.key: nil] }
    func set(from a: String?, to b: String?) -> [String: JSON?] {
        var out: [String: JSON?] = [from.key: a.map(JSON.string), to.key: b.map(JSON.string)]
        if let pick { out[pick.key] = .string("custom") }
        return out
    }

    /// Màn chỉ có hai ô ngày: vài khoảng hay dùng để khỏi bấm lịch.
    static func shortcuts(_ today: Date = Date(), calendar: Calendar = .current) -> [(title: String, from: String, to: String)] {
        func span(_ title: String, _ part: Calendar.Component, _ at: Date) -> (String, String, String)? {
            guard let i = calendar.dateInterval(of: part, for: at), let last = calendar.date(byAdding: .day, value: -1, to: i.end) else { return nil }
            return (title, FormUI.isoDay.string(from: i.start), FormUI.isoDay.string(from: last))
        }
        let before = calendar.date(byAdding: .month, value: -1, to: today) ?? today
        return [span("Tháng này", .month, today), span("Tháng trước", .month, before), span("Quý này", .quarter, today), span("Năm nay", .year, today)].compactMap { $0 }
    }
}

/// MỘT nút chọn thời gian cho mọi màn: kỳ có sẵn chạm là xem; "Chọn ngày…" mở hai ô ngày ngay tại chỗ.
struct TimeFilter: View {
    let fields: TimeFields
    let values: Input
    let apply: ([String: JSON?]) -> Void
    @State private var open = false

    var body: some View {
        Button { open = true } label: {
            HStack(spacing: 4) {
                Text(fields.title + ":").foregroundStyle(.secondary)
                Text(fields.shown(values)).foregroundStyle(Color.primary).lineLimit(1)
                Image(systemName: "chevron.down").font(.system(size: 10, weight: .semibold)).foregroundStyle(.secondary)
            }
            .font(.t12m)
            .padding(.horizontal, 10).frame(height: Platform.phone ? 32 : 28)
            .background(Capsule().fill(Color.surface2))
        }
        .buttonStyle(.plain)
        .fixedSize()
        .popover(isPresented: $open, arrowEdge: .bottom) {
            TimePanel(fields: fields, values: values) { next in open = false; if let next { apply(next) } }
        }
    }

    private enum Platform {
        #if os(iOS)
        static let phone = true
        #else
        static let phone = false
        #endif
    }
}

private struct TimePanel: View {
    let fields: TimeFields
    let values: Input
    let done: ([String: JSON?]?) -> Void
    @State private var dates: Bool
    @State private var from: String
    @State private var to: String

    init(fields: TimeFields, values: Input, done: @escaping ([String: JSON?]?) -> Void) {
        self.fields = fields
        self.values = values
        self.done = done
        let a = fields.day(fields.from, values), b = fields.day(fields.to, values)
        _from = State(initialValue: a)
        _to = State(initialValue: b)
        // khoảng trùng một lối tắt ("Tháng trước") thì lối tắt đó sáng, không mở hai ô ngày
        let quick = fields.pick == nil && TimeFields.shortcuts().contains { $0.from == a && $0.to == b }
        _dates = State(initialValue: fields.isCustom(values) && !quick)
    }

    private struct Choice: Identifiable {
        let title: String
        let on: Bool
        let next: [String: JSON?]
        var id: String { title }
    }

    private var choices: [Choice] {
        if let pick = fields.pick {
            return (pick.options ?? []).filter { $0.value != "custom" }.map { o in
                Choice(title: o.label, on: !dates && fields.picked(values) == o.value, next: fields.set(pick: o.value))
            }
        }
        let usual = [fields.from, fields.to].compactMap(\.placeholder).joined(separator: " – ")
        return [Choice(title: usual.isEmpty ? "Tất cả" : usual, on: !dates && !fields.isCustom(values), next: fields.set(from: nil, to: nil))]
            + TimeFields.shortcuts().map { s in
                Choice(title: s.title, on: !dates && from == s.from && to == s.to, next: fields.set(from: s.from, to: s.to))
            }
    }

    private var backwards: Bool { !from.isEmpty && !to.isEmpty && to < from }
    private var ready: Bool { dates && !(from.isEmpty && to.isEmpty) && !backwards }
    private func commit() { done(fields.set(from: from.isEmpty ? nil : from, to: to.isEmpty ? nil : to)) }

    @ViewBuilder private var rows: some View {
        ForEach(choices) { c in
            Button { done(c.next) } label: { row(c.title, on: c.on) }.buttonStyle(.plain)
        }
        Button { withAnimation(.snappy) { dates = true } } label: { row("Chọn ngày…", on: dates) }.buttonStyle(.plain)
        if dates {
            dayRow(fields.from, $from)
            dayRow(fields.to, $to)
            if backwards { Text("Đến ngày phải sau từ ngày").font(.t12).foregroundStyle(Color.bad) }
        }
    }

    private func row(_ title: String, on: Bool) -> some View {
        HStack {
            Text(title).foregroundStyle(Color.primary)
            Spacer()
            if on { Image(systemName: "checkmark").font(.system(size: 14, weight: .semibold)).foregroundStyle(Color.accent) }
        }
        .contentShape(Rectangle())
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private func dayRow(_ f: FieldSpec, _ value: Binding<String>) -> some View {
        LabeledContent(f.label) {
            DayField(value: value.wrappedValue, placeholder: f.placeholder ?? "Chọn ngày", plain: true) { value.wrappedValue = $0 ?? "" }
        }
    }

    #if os(iOS)
    var body: some View {
        NavigationStack {
            Form { rows }
                .font(.t16)
                .navigationTitle(fields.title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) { CloseButton { done(nil) } }
                    if dates { ToolbarItem(placement: .topBarTrailing) { Button("Xem", action: commit).fontWeight(.semibold).disabled(!ready) } }
                }
        }
        .presentationDetents([.height(130 + 52 * CGFloat(choices.count + (dates ? 3 : 1))), .large])
        .presentationDragIndicator(.visible)
    }
    #else
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            rows
            if dates {
                HStack { Spacer(); Button("Xem", action: commit).buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction).disabled(!ready) }
            }
        }
        .font(.t14)
        .padding(14)
        .frame(width: 260)
    }
    #endif
}
