import SwiftUI

// HỘP CHIA SẺ của mọi tài liệu và thư mục (ADR 0299, 0303), cùng luật với web `share-dialog.tsx`, `folder-share.tsx`. Quyền và lý do từ chối do máy chủ nói.

private struct DocumentPeople: Decodable {
    struct Document: Decodable { let title: String; let mine: Bool; let folder_id, folder_name: String? }
    struct Inside: Decodable, Identifiable { let id, name: String; let email: String? }
    struct Colleague: Decodable, Hashable { let name, email: String }
    struct Sent: Decodable, Identifiable {
        let id, email, label, expires_at, mail_state, hold: String
        let anyone, expired, old, gone, paused: Bool
        let opens, downloads: Int
        let last_opened_at: String?

        var who: String { !email.isEmpty ? email : !label.isEmpty ? label : "Ai có link cũng xem được" }
        /// Link còn dùng được, chưa bị dừng vì lý do nào.
        var live: Bool { !gone && !paused && hold.isEmpty }
        var status: String {
            let day = Fmt.datetime(expires_at).prefix(10)
            if expired { return "Hết hạn \(day)." }
            return "\(opens > 0 ? "Mở \(opens) lần, gần nhất \(Fmt.datetime(last_opened_at ?? ""))" : "Chưa mở")\(downloads > 0 ? ", tải \(downloads) lần" : ""). Link dùng tới \(day)."
        }
        var warning: String? {
            if gone { return "Tài liệu gốc không còn nên link đã dừng." }
            if !hold.isEmpty { return "\(hold). Link tạm ngừng." }
            if paused { return "Công ty đang tắt loại link này nên người nhận chưa mở được." }
            return mail_state == "failed" ? "Thư mời gửi không thành công." : nil
        }
    }
    let document: Document
    let inside: [Inside]
    let outside: [Sent]
    let colleagues: [Colleague]
    let may_send: Bool
    let why_not, no_open_link, seen_by: String
}

/// Email người ngoài công ty gõ vào.
private func isEmail(_ s: String) -> Bool { s.range(of: #"^[^\s@,;]+@[^\s@,;]+\.[^\s@,;]+$"#, options: .regularExpression) != nil }

/// Khung của hộp chia sẻ: tên ở trên, nút làm ở góc phải khi đã chọn người, không thì "Xong".
private struct ShareFrame<Content: View>: View {
    let title: String
    var action: (title: String, ready: Bool, run: () -> Void)? = nil
    let busy: Bool
    let error: String?
    @ViewBuilder let content: () -> Content
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            Form {
                if let error { Section { Label(error, systemImage: "exclamationmark.triangle").foregroundStyle(Color.bad) } }
                content()
            }
            .formStyle(.grouped)
            .navigationTitle(title)
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { if action != nil { Button("Huỷ") { dismiss() } } }
                ToolbarItem(placement: .confirmationAction) {
                    if busy { ProgressView().controlSize(.small) }
                    else if let action { Button(action.title, action: action.run).disabled(!action.ready).fontWeight(.semibold) }
                    else { Button("Xong") { dismiss() } }
                }
            }
        }
        .sheetFrame(minWidth: 520, idealWidth: 560, minHeight: 520, idealHeight: 640)
    }
}

private struct PersonRow<Trailing: View>: View {
    let name: String
    let note: String
    var symbol: String? = nil
    @ViewBuilder let trailing: () -> Trailing

    var body: some View {
        HStack(spacing: 12) {
            if let symbol {
                Image(systemName: symbol).foregroundStyle(Color.accent).frame(width: 34, height: 34).background(Circle().fill(Color.accent.opacity(0.12)))
            } else { Initials(name: name, size: 34) }
            VStack(alignment: .leading, spacing: 1) {
                Text(name).lineLimit(1)
                if !note.isEmpty { Text(note).font(.t12).foregroundStyle(.secondary) }
            }
            Spacer(minLength: 8)
            trailing()
        }
    }
}

/// Ô thêm người: gõ tên hoặc email, người đã chọn đứng bên dưới.
private struct PeopleField: View {
    @Binding var text: String
    let prompt: String
    let submit: () -> Void

    var body: some View {
        TextField(prompt, text: $text)
            .autocorrectionDisabled()
            #if os(iOS)
            .textInputAutocapitalization(.never).keyboardType(.emailAddress)
            #endif
            .onSubmit(submit)
    }
}

struct DocumentShareSheet: View {
    let api: API
    let kind, document: String
    /// Mở thẳng phần đưa vào Kho công ty.
    var shelfOnly = false
    let onChanged: () -> Void
    @Environment(Desk.self) private var desk: Desk?
    @State private var people: DocumentPeople?
    @State private var error: String?
    @State private var busy = false
    @State private var to: [String] = []
    @State private var text = ""
    @State private var note = ""
    @State private var take = "none"
    @State private var days = 14
    @State private var linkFor = ""
    @State private var linking = false
    @State private var made: (title: String, links: [(to: String, url: String)])?
    @State private var leaving = false

    private var typed: String { text.trimmingCharacters(in: .whitespaces).lowercased() }
    private var all: [String] { isEmail(typed) && !to.contains(typed) ? to + [typed] : to }   // gõ xong email rồi bấm gửi luôn cũng được
    private func colleague(_ email: String) -> DocumentPeople.Colleague? { people?.colleagues.first { $0.email.lowercased() == email } }
    private var outsiders: [String] { all.filter { colleague($0) == nil } }

    private var near: [DocumentPeople.Colleague] {
        guard let people, people.seen_by.isEmpty, !typed.isEmpty else { return [] }
        // tên có chữ bắt đầu bằng phần đã gõ đứng trước, rồi tới chữ nằm giữa tên, rồi tới email (không tính tên miền: cả công ty giống nhau)
        let rank = { (c: DocumentPeople.Colleague) -> Int? in
            if c.name.split(separator: " ").contains(where: { $0.range(of: typed, options: [.caseInsensitive, .diacriticInsensitive, .anchored]) != nil }) { return 0 }
            if c.name.localizedStandardContains(typed) { return 1 }
            return c.email.prefix { $0 != "@" }.localizedStandardContains(typed) || c.email.lowercased() == typed ? 2 : nil
        }
        let found = people.colleagues.compactMap { c in to.contains(c.email.lowercased()) ? nil : rank(c).map { ($0, c) } }
        return found.sorted { ($0.0, $0.1.name) < ($1.0, $1.1.name) }.prefix(5).map(\.1)
    }

    var body: some View {
        ShareFrame(title: shelfOnly ? "Đưa vào Kho công ty" : "Chia sẻ",
                   action: shelfOnly || all.isEmpty ? nil : (outsiders.isEmpty ? "Chia sẻ" : "Gửi", outsiders.isEmpty || people?.may_send == true, { Task { await share() } }),
                   busy: busy, error: error) {
            if let people {
                if shelfOnly { ShelfSection(api: api, kind: kind, document: document, filling: true, onChanged: onChanged) } else { form(people) }
            } else if error == nil { Section { ProgressView().frame(maxWidth: .infinity) } }
        }
        .task { await load() }
    }

    @ViewBuilder private func form(_ p: DocumentPeople) -> some View {
        if let made {
            Section(made.title) { ForEach(made.links, id: \.url) { l in LinkRow(to: l.to, url: l.url) } }
        }
        Section {
            PeopleField(text: $text, prompt: p.seen_by.isEmpty ? "Tên đồng nghiệp hoặc email khách" : "Email khách, đối tác") {
                if typed.contains("@") { add(typed) } else if let first = near.first { add(first.email) }
            }
            ForEach(near, id: \.self) { c in
                Button { add(c.email) } label: { PersonRow(name: c.name, note: c.email) { Image(systemName: "plus.circle") } }.buttonStyle(.plain)
            }
            ForEach(to, id: \.self) { e in
                PersonRow(name: colleague(e)?.name ?? e, note: colleague(e) == nil ? "Ngoài công ty" : "Cùng công ty") {
                    Button { to.removeAll { $0 == e } } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary) }.buttonStyle(.plain).accessibilityLabel("Bỏ \(e)")
                }
            }
        } header: { Text(p.document.title).textCase(nil) } footer: { explain(p) }
        if all.isEmpty { access(p); openLink(p); if p.document.mine { ShelfSection(api: api, kind: kind, document: document, onChanged: onChanged) } }
        else {
            if !outsiders.isEmpty, p.may_send { Section { options } }
            Section { TextField("Lời nhắn (không bắt buộc)", text: $note, axis: .vertical).lineLimit(2...5) }
        }
    }

    @ViewBuilder private func explain(_ p: DocumentPeople) -> some View {
        if !outsiders.isEmpty {
            if p.may_send { Text("Người ngoài công ty nhận một bản cố định, mở bằng mã 6 số gửi vào chính email đó.") }
            else { Text((p.why_not.isEmpty ? "Bạn chưa có quyền gửi tài liệu này ra ngoài công ty" : p.why_not) + ".").foregroundStyle(Color.bad) }
        } else if !all.isEmpty { Text("Đồng nghiệp xem bản bạn đang làm, bạn sửa tới đâu thấy tới đó.") }
    }

    @ViewBuilder private var options: some View {
        Picker("Người xem được tải", selection: $take) { Text("Chỉ xem").tag("none"); Text("Bản PDF").tag("pdf"); Text("Bản sửa được").tag("original") }
        Picker("Mở được trong", selection: $days) { ForEach([7, 14, 30, 60], id: \.self) { Text("\($0) ngày").tag($0) } }
    }

    @ViewBuilder private func access(_ p: DocumentPeople) -> some View {
        Section("Người có quyền") {
            if p.document.mine { PersonRow(name: "Bạn", note: "") { Text("Chủ tài liệu").foregroundStyle(.secondary) } }
            if !p.seen_by.isEmpty { Text("Trong công ty, \(p.seen_by). Ở đây chỉ gửi cho người ngoài công ty.").font(.t14).foregroundStyle(.secondary) }
            if let folder = p.document.folder_id, !folder.isEmpty {
                PersonRow(name: p.document.folder_name ?? "Thư mục đã chia sẻ", note: "Người có quyền vào thư mục xem được bản mới nhất.", symbol: "folder") {
                    Button("Gỡ", role: .destructive) { leaving = true }.buttonStyle(.borderless)
                }
                .confirmationDialog("Gỡ khỏi thư mục?", isPresented: $leaving, titleVisibility: .visible) {
                    Button("Gỡ khỏi thư mục", role: .destructive) { run("core.place_document", ["kind": .string(kind), "id": .string(document), "folder_id": .string(folder), "remove": .bool(true)]) }
                } message: { Text("Quyền qua thư mục sẽ ngắt và luồng nhận xét đóng lại. Bản gốc vẫn còn.") }
            }
            ForEach(p.inside) { person in
                PersonRow(name: person.name, note: person.email ?? "") {
                    Menu("Người xem") { Button("Gỡ quyền", role: .destructive) { run("core.unshare_document", ["share_id": .string(person.id)]) } }.fixedSize()
                }
            }
            ForEach(p.outside) { s in sent(s) }
        }
    }

    private func sent(_ s: DocumentPeople.Sent) -> some View {
        PersonRow(name: s.who, note: [s.status, s.warning].compactMap { $0 }.joined(separator: " "), symbol: s.anyone ? "link" : "envelope") {
            Menu {
                if s.old, s.live { Button("Gửi bản mới") { run("core.refresh_send", ["send_id": .string(s.id)]) } }
                if s.live { Button("Tạo link mới") { Task { await renew(s) } } }
                Button("Thu hồi", role: .destructive) { run("core.revoke_send", ["send_id": .string(s.id)]) }
            } label: { Image(systemName: "ellipsis") }
            .fixedSize().accessibilityLabel("Thao tác với \(s.who)")
        }
    }

    @ViewBuilder private func openLink(_ p: DocumentPeople) -> some View {
        Section {
            if p.no_open_link.isEmpty {
                if linking {
                    TextField("Gửi cho ai? Chỉ để bạn nhớ", text: $linkFor)
                    options
                }
                Button("Tạo link") { if linking { Task { await makeLink() } } else { linking = true } }
            }
        } header: { Text("Link ai có cũng xem được").textCase(nil) } footer: {
            Text(p.no_open_link.isEmpty ? "Không cần email hay mã, hợp gửi khách qua Zalo. Ai được chuyển tiếp link cũng xem được." : p.no_open_link + ".")
        }
    }

    // MARK: việc

    private func add(_ raw: String) {
        for e in raw.lowercased().split(whereSeparator: { " ,;".contains($0) }).map(String.init) where isEmail(e) && !to.contains(e) { to.append(e) }
        text = ""
    }

    private func load() async {
        do { people = try await api.data("core.document_people", ["kind": .string(kind), "id": .string(document)]); error = nil } catch { self.error = error.localizedDescription }
    }

    private func perform(_ command: String, _ input: Input) async -> CommandResult? {
        guard !busy else { return nil }
        busy = true
        defer { busy = false }
        do {
            let r = try await api.command(command, input, key: UUID().uuidString)
            guard r.status == "ok" else { error = r.error.isEmpty ? "Chưa thực hiện được" : r.error; return nil }
            onChanged()
            await load()
            return r
        } catch { self.error = error.localizedDescription; return nil }
    }

    private func run(_ command: String, _ input: Input) {
        Task { if let said = await perform(command, input)?.summary { desk?.show(said) } }
    }

    private func share() async {
        struct Out: Decodable { struct One: Decodable { let email, url: String }; let sent: [One]; let mailed: Bool }
        let r = await perform("core.share_document", ["kind": .string(kind), "id": .string(document), "emails": .array(all.map(JSON.string)), "note": .string(note),
                                                      "take": .string(take), "days": .number(Double(days))])
        guard let r, let out: Out = r.output?.decoded() else { return }
        to = []; text = ""; note = ""
        if out.sent.isEmpty { desk?.show(r.summary ?? "Đã chia sẻ") }
        else { made = (out.mailed ? "Đã gửi thư mời. Link chỉ hiện lần này" : "Hệ thống chưa bật gửi email. Chép link và tự gửi, link chỉ hiện lần này", out.sent.map { ($0.email, $0.url) }) }
    }

    private func makeLink() async {
        struct Out: Decodable { let url: String }
        let r = await perform("core.make_open_link", ["kind": .string(kind), "id": .string(document), "label": .string(linkFor), "take": .string(take), "days": .number(Double(days))])
        guard let out: Out = r?.output?.decoded() else { return }
        made = ("Link chỉ hiện lần này, chép và gửi cho khách", [(linkFor.isEmpty ? "Ai có link cũng xem được" : linkFor, out.url)])
        linking = false; linkFor = ""
    }

    private func renew(_ s: DocumentPeople.Sent) async {
        struct Out: Decodable { let url: String; let mailed: Bool }
        guard let out: Out = await perform("core.renew_send", ["send_id": .string(s.id)])?.output?.decoded() else { return }
        made = (out.mailed ? "Đã gửi thư mời với link mới. Link cũ ngừng ngay" : "Link cũ ngừng ngay. Chép link mới gửi cho người nhận", [(s.who, out.url)])
    }
}

private struct LinkRow: View {
    let to, url: String
    @State private var copied = false
    var body: some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(to).font(.t12).foregroundStyle(.secondary)
                Text(url).font(.t14).lineLimit(1).truncationMode(.middle).textSelection(.enabled)
            }
            Spacer(minLength: 8)
            Button(copied ? "Đã chép" : "Chép") { copyToPasteboard(url); copied = true }.buttonStyle(.bordered)
        }
    }
}

/// Tài liệu này trong Kho công ty: đang ở kệ nào, hoặc đưa vào một kệ.
private struct ShelfSection: View {
    struct Publication: Decodable {
        struct Shelf: Decodable, Hashable { let value, label, audience: String; let everyone: Bool }
        struct Now: Decodable { let shelf_name, state_label: String; let changed: Bool }
        let may: Bool
        let why_not: String
        let shelves: [Shelf]
        let kinds: [Option]
        let now: Now?
    }
    let api: API
    let kind, document: String
    /// Đang điền để đưa vào kệ; trong hộp Chia sẻ thì bấm mới mở ra.
    @State var filling = false
    let onChanged: () -> Void
    @Environment(Desk.self) private var desk: Desk?
    @State private var got: Publication?
    @State private var shelf = ""
    @State private var type = "policy"
    @State private var from: String?
    @State private var until: String?
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        Section {
            if let got {
                if let now = got.now { LabeledContent("Kệ \(now.shelf_name)", value: now.state_label) }
                if got.may, !got.shelves.isEmpty, got.now == nil || got.now?.changed == true {
                    if filling { fields(got) } else { Button(got.now == nil ? "Đưa vào Kho công ty" : "Cập nhật bản trong Kho") { filling = true } }
                }
            } else if error == nil { ProgressView() }
        } header: { Text("Kho công ty").textCase(nil) } footer: {
            if let error { Text(error).foregroundStyle(Color.bad) } else if let note { Text(note) }
        }
        .task { await load() }
    }

    @ViewBuilder private func fields(_ got: Publication) -> some View {
        if got.now == nil {
            Picker("Kệ", selection: $shelf) { Text("Chọn kệ").tag(""); ForEach(got.shelves, id: \.self) { Text($0.label).tag($0.value) } }
            Picker("Loại tài liệu", selection: $type) { ForEach(got.kinds, id: \.value) { Text($0.label).tag($0.value) } }
        }
        LabeledContent("Áp dụng từ") { DayField(value: from ?? "", placeholder: "Hôm nay", plain: true) { from = $0 } }
        LabeledContent("Hết hiệu lực") { DayField(value: until ?? "", placeholder: "Khi có bản thay", plain: true) { until = $0 } }
        Button(got.now == nil ? "Đưa vào Kho" : "Cập nhật") { Task { await publish() } }.disabled(busy || (got.now == nil && shelf.isEmpty))
    }

    private var note: String? {
        guard let got else { return nil }
        if got.now?.changed == true { return "Bạn đã sửa thêm sau bản này, Kho vẫn giữ bản cũ." }
        if got.now != nil { return nil }
        if !got.may { return got.why_not + "." }
        if got.shelves.isEmpty { return "Công ty chưa có kệ nào. Quản trị tạo kệ ở Cài đặt." }
        guard let s = got.shelves.first(where: { $0.value == shelf }) else { return "Tài liệu đã xong thì đưa vào kệ để mọi người đọc và trợ lý trích dẫn." }
        return s.everyone ? "Cả công ty đọc được." : "Người đọc được: \(s.audience)."
    }

    private func load() async {
        do {
            let p: Publication = try await api.data("kb.publication", ["kind": .string(kind), "id": .string(document)])
            got = p
            if p.shelves.count == 1 { shelf = p.shelves[0].value }
        } catch { self.error = error.localizedDescription }
    }

    private func publish() async {
        busy = true
        defer { busy = false }
        var input: Input = ["kind": .string(kind), "id": .string(document), "shelf": .string(got?.now == nil ? shelf : ""), "doc_kind": .string(type)]
        input["effective_from"] = from.map(JSON.string)
        input["effective_to"] = until.map(JSON.string)
        do {
            let r = try await api.command("kb.publish_document", input, key: UUID().uuidString)
            guard r.status == "ok" else { error = r.error.isEmpty ? "Chưa đưa vào Kho được" : r.error; return }
            error = nil; filling = false
            desk?.show(r.summary ?? "Đã đưa vào Kho công ty")
            onChanged()
            await load()
        } catch { self.error = error.localizedDescription }
    }
}

/// Chia sẻ một thư mục: người hoặc đội, ba mức quyền, tính cả thư mục con.
struct FolderShareSheet: View {
    private struct Who: Decodable, Hashable {
        let name: String
        let email, team_id: String?
        var key: String { team_id ?? email?.lowercased() ?? name }
        var input: Input { team_id.map { ["team_id": .string($0)] } ?? ["email": .string(email ?? "")] }
    }
    private struct Grant: Decodable { let name: String; let email, team_id: String?; let role, folder: String; let `self`: Bool?; let inherited: Bool
        var key: String { folder + (team_id ?? email ?? name) }
    }
    private struct Folder: Decodable { let name: String; let grants: [Grant]; let matches: [Who]? }

    private static let roles = [("viewer", "Người xem"), ("editor", "Người chỉnh sửa"), ("manager", "Người quản lý")]
    private static let may = ["viewer": "Xem tài liệu và nhận xét.", "editor": "Thêm tài liệu, nhận xét, tải và cập nhật tệp tải lên. Bản soạn của người khác thì chỉ xem.",
                              "manager": "Như người chỉnh sửa, và chia sẻ tiếp được."]
    private static func title(_ role: String) -> String { roles.first { $0.0 == role }?.1 ?? role }

    let api: API
    let folder: String
    let onChanged: () -> Void
    @Environment(Desk.self) private var desk: Desk?
    @State private var now: Folder?
    @State private var error: String?
    @State private var busy = false
    @State private var to: [Who] = []
    @State private var text = ""
    @State private var found: [Who] = []
    @State private var role = "viewer"

    private var q: String { text.trimmingCharacters(in: .whitespaces) }

    var body: some View {
        ShareFrame(title: now.map { "Chia sẻ “\($0.name)”" } ?? "Chia sẻ", action: to.isEmpty ? nil : ("Chia sẻ", true, { Task { await share() } }), busy: busy, error: error) {
            Section {
                PeopleField(text: $text, prompt: "Thêm người hoặc đội") {
                    if let first = found.first { add(first) } else if isEmail(q) { add(Who(name: q, email: q, team_id: nil)) }
                }
                ForEach(found.filter { m in !to.contains { $0.key == m.key } }, id: \.key) { w in
                    Button { add(w) } label: { row(w) { Image(systemName: "plus.circle") } }.buttonStyle(.plain)
                }
                ForEach(to, id: \.key) { w in
                    row(w) { Button { to.removeAll { $0.key == w.key } } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary) }.buttonStyle(.plain).accessibilityLabel("Bỏ \(w.name)") }
                }
                if !to.isEmpty {
                    Picker("Quyền", selection: $role) { ForEach(Self.roles.filter { $0.0 != "manager" || !to.contains { $0.team_id != nil } }, id: \.0) { Text($0.1).tag($0.0) } }
                }
            } footer: { if !to.isEmpty { Text("\(Self.may[role] ?? "") Tính cả thư mục con và tài liệu thêm sau.") } }
            if to.isEmpty, let now {
                Section("Người có quyền") {
                    ForEach(now.grants.sorted { rank($0.role) > rank($1.role) }, id: \.key) { g in
                        row(Who(name: g.name + (g.`self` == true ? " (bạn)" : ""), email: g.inherited ? "Từ thư mục “\(g.folder)”" : g.email, team_id: g.team_id)) { level(g) }
                    }
                }
            } else if now == nil, error == nil { ProgressView().frame(maxWidth: .infinity) }
        }
        .task { await load() }
        .task(id: q) {
            guard q.count >= 2 else { found = []; return }
            try? await Task.sleep(for: .milliseconds(200))
            guard !Task.isCancelled else { return }
            let r: Folder? = try? await api.data("core.folder_people", ["folder_id": .string(folder), "q": .string(q)])
            if !Task.isCancelled { found = r?.matches ?? [] }
        }
    }

    private func row<V: View>(_ w: Who, @ViewBuilder _ trailing: @escaping () -> V) -> some View {
        PersonRow(name: w.name, note: w.email ?? "Đội", symbol: w.team_id == nil ? nil : "person.2.fill", trailing: trailing)
    }

    @ViewBuilder private func level(_ g: Grant) -> some View {
        if g.inherited || g.`self` == true { Text(Self.title(g.role)).foregroundStyle(.secondary) } else {
            Menu(Self.title(g.role)) {
                ForEach(Self.roles.filter { $0.0 != g.role && ($0.0 != "manager" || g.team_id == nil) }, id: \.0) { r in Button(r.1) { change(g, r.0) } }
                Button("Gỡ quyền", role: .destructive) { change(g, "remove") }
            }
            .fixedSize().disabled(busy)
        }
    }

    private func rank(_ role: String) -> Int { Self.roles.firstIndex { $0.0 == role } ?? 0 }

    private func add(_ w: Who) {
        if !to.contains(where: { $0.key == w.key }) { to.append(w) }
        if w.team_id != nil, role == "manager" { role = "editor" }
        text = ""
    }

    private func load() async {
        do { now = try await api.data("core.folder_people", ["folder_id": .string(folder)]) } catch { self.error = error.localizedDescription }
    }

    private func grant(_ w: Who, _ level: String) async throws {
        let r = try await api.command("core.share_folder", w.input.merging(["folder_id": .string(folder), "role": .string(level)]) { $1 }, key: UUID().uuidString)
        guard r.status == "ok" else { throw APIError(message: r.error.isEmpty ? "Chưa thực hiện được" : r.error) }
        onChanged()
    }

    private func change(_ g: Grant, _ level: String) {
        Task {
            busy = true
            defer { busy = false }
            do {
                try await grant(Who(name: g.name, email: g.email, team_id: g.team_id), level)
                error = nil
                desk?.show(level == "remove" ? "Đã gỡ quyền của \(g.name)" : "\(g.name) giờ là \(Self.title(level).lowercased())")
                await load()
            } catch { self.error = error.localizedDescription }
        }
    }

    private func share() async {
        busy = true
        defer { busy = false }
        error = nil
        var left: [Who] = []
        for w in to { do { try await grant(w, role) } catch { left.append(w); self.error = "\(w.name): \(error.localizedDescription)" } }
        if left.isEmpty { desk?.show(to.count == 1 ? "Đã chia sẻ với \(to[0].name)" : "Đã chia sẻ với \(to.count) người và đội") }
        to = left
        let why = error
        await load()
        error = why ?? error
    }
}
