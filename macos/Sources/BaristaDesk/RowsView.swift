import SwiftUI

/// Danh sách hồ sơ (``ui.rows_view``): gom theo tình hình, mỗi dòng một hồ sơ: tên, một câu tình hình, đã xong bao nhiêu, ai giữ, hạn. Bấm là mở.
struct RowsView: View {
    let page: TablePage
    let spec: TableViews.RowsSpec
    let open: ((Row) -> Void)?

    private struct Group: Identifiable { let id: String; var rows: [Row] }

    private var groups: [Group] {
        page.rows.reduce(into: []) { out, r in
            let key = value(r, spec.group)
            if let i = out.firstIndex(where: { $0.id == key }) { out[i].rows.append(r) } else { out.append(Group(id: key, rows: [r])) }
        }
    }

    private func column(_ key: String) -> Column? { page.columns.first { $0.key == key } }
    private func value(_ r: Row, _ key: String) -> String { key.isEmpty ? "" : r.values[key]?.text ?? "" }

    var body: some View {
        let by = column(spec.group)
        LazyVStack(alignment: .leading, spacing: 24) {
            ForEach(groups) { g in
                VStack(alignment: .leading, spacing: 4) {
                    if !g.id.isEmpty {
                        HStack(spacing: 8) {
                            Circle().fill(Color.card(by?.tones?[g.id])).frame(width: 9, height: 9)
                            Text(by?.labels?[g.id] ?? g.id).font(.t16)
                            Text("\(g.rows.count)").font(.t16).fontWeight(.regular).foregroundStyle(.secondary)
                        }
                        .padding(.bottom, 2)
                    }
                    ForEach(Array(g.rows.enumerated()), id: \.element.id) { i, r in
                        if i > 0 { Divider() }
                        if let open { Button { open(r) } label: { line(r) }.buttonStyle(.plain) } else { line(r) }
                    }
                }
            }
        }
    }

    private func line(_ r: Row) -> some View {
        let note = value(r, spec.note), done = value(r, spec.progress), who = value(r, spec.who)
        let when = column(spec.when).map { Fmt.cell(r.values[$0.key], $0.format, labels: $0.labels) } ?? ""
        return VStack(alignment: .leading, spacing: 8) {
            VStack(alignment: .leading, spacing: 2) {
                Text(value(r, spec.title)).font(.system(size: typeSize(17), weight: .semibold)).lineLimit(2)
                if !note.isEmpty { Text(note).font(.t14).foregroundStyle(.secondary).lineLimit(2) }
            }
            if !(done + who + when).isEmpty {
                HStack(spacing: 10) {
                    if let part = share(done) {
                        ProgressView(value: part).progressViewStyle(.linear).tint(part >= 1 ? .ok : .accent).frame(width: 84)
                    }
                    if !done.isEmpty { Text(done).monospacedDigit() }
                    if !who.isEmpty { Initials(name: who, size: 22); Text(who).lineLimit(1) }
                    Spacer(minLength: 0)
                    if !when.isEmpty { Text(when).monospacedDigit() }
                }
                .font(.t12).foregroundStyle(.secondary)
            }
        }
        .multilineTextAlignment(.leading)
        .padding(.vertical, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
    }

    /// "7/53" ⇒ phần đã xong; không đọc được thì không vẽ thanh.
    private func share(_ s: String) -> Double? {
        let p = s.split(separator: "/").compactMap { Double($0) }
        return p.count == 2 && p[1] > 0 ? min(1, p[0] / p[1]) : nil
    }
}
