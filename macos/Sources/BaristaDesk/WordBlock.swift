import SwiftUI
import UniformTypeIdentifiers

// VĂN BẢN WORD trên app (ADR 0225, 0251): trang giấy chạm vào đoạn nào sửa đoạn đó, và ô nhờ trợ lý viết ngay bên dưới. File gốc ở máy chủ;
// app chỉ gửi thay đổi theo đoạn (``word.autosave``: luôn là TOÀN BỘ thay đổi của lượt mở này so với phiên bản gốc).

struct WordRun: Codable, Hashable {
    var src: JSON?
    var text: String
    var b, i, u: Bool?
    var sz: Double?
    var color: String?

    /// Chữ gửi lên: kiểu chữ khác (cỡ, màu, phông) giữ như lượt gốc ``src``.
    var op: JSON {
        .object(["src": src ?? .null, "text": .string(text), "b": .bool(b == true), "i": .bool(i == true), "u": .bool(u == true)])
    }
}

struct WordPara: Decodable, Hashable {
    struct Style: Decodable, Hashable { var align: String?; var ind_first, ind_l, sp_after: Double?; var rule: Bool? }
    struct Mark: Decodable, Hashable { let label: String; let level: Int? }
    var id: String
    var style: Style?
    var runs: [WordRun]
    var locked: String?
    var list: Mark?
    /// Đoạn mới: đứng sau đoạn nào của file gốc.
    var after: String? = nil

    private enum CodingKeys: String, CodingKey { case id, style, runs, locked, list }

    var text: String { runs.map(\.text).joined() }

    /// Đổi chữ mà giữ kiểu của phần không đổi: chữ thêm vào theo kiểu của chỗ nó đứng.
    mutating func write(_ new: String) {
        let old = Array(text), to = Array(new)
        guard old != to else { return }
        let most = min(old.count, to.count)
        var head = 0, tail = 0
        while head < most, old[head] == to[head] { head += 1 }
        while tail < most - head, old[old.count - 1 - tail] == to[to.count - 1 - tail] { tail += 1 }
        let gone = head..<(old.count - tail), fresh = String(to[head..<(to.count - tail)])
        var out: [WordRun] = [], at = 0, put = false
        for run in runs {
            let letters = Array(run.text), range = at..<(at + letters.count)
            at = range.upperBound
            var keep = run
            let before = letters.prefix(max(0, min(letters.count, gone.lowerBound - range.lowerBound)))
            let after = letters.suffix(max(0, min(letters.count, range.upperBound - gone.upperBound)))
            let here = !put && gone.lowerBound <= range.upperBound
            if here { put = true }
            keep.text = String(before) + (here ? fresh : "") + String(after)
            if !keep.text.isEmpty { out.append(keep) }
        }
        if !put { out.append(WordRun(src: runs.first?.src, text: fresh)) }
        runs = out.isEmpty ? [WordRun(src: runs.first?.src, text: "", b: runs.first?.b, i: runs.first?.i, u: runs.first?.u)] : out
    }

    /// Chữ trợ lý viết vào chỗ trống: định dạng theo LOẠI DÒNG, không theo đoạn được chép.
    mutating func dress(_ line: String, page: Bool) {
        let look = WordLook(line, page: page)
        runs = [WordRun(src: runs.first?.src, text: line, b: look.bold, i: look.italic, u: false)]
        if look.center { style = style ?? Style(); style?.align = "center" }
    }
}

/// Dáng của một dòng theo thể thức văn bản Việt Nam (cùng luật web ``lineLook``).
struct WordLook: Equatable {
    var bold = false, italic = false, center = false

    init(_ raw: String, page: Bool) {
        let t = raw.trimmingCharacters(in: .whitespacesAndNewlines), short = t.count <= 120
        let has = { (pattern: String) in t.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil }
        let capitals = t.count >= 6 && t.contains(where: \.isLetter) && t == t.uppercased() && !";,:.…".contains(t.last ?? " ")
        center = page && short && (has(#"^Độc lập\s*[-–]\s*Tự do\s*[-–]\s*Hạnh phúc$"#) || capitals)
        bold = center || (short && has(#"^(?:(?:Phần|Chương|Mục|Điều)\s+(?:\d+|[IVXLC]+)(?=[\s.:]|$)|[IVXLC]+\.\s)"#))
        italic = has(#"^Căn cứ\s.*[;.]$"#)
    }
}

indirect enum WordNode: Decodable {
    struct Cell: Decodable { let blocks: [WordNode]; let span, rowspan: Int?; let borders: Bool? }
    struct Table: Decodable {
        struct Row: Decodable { let cells: [Cell] }
        let id: String
        let cols: [Double]
        let rows: [Row]
        let borders: Bool?

        /// Ô theo đúng cột của nó (ô gộp dọc ở hàng trên chiếm chỗ hàng dưới). ``nil`` = chỗ trống.
        var placed: [[(weight: Double, cell: Cell?)]] {
            var busy = Array(repeating: 0, count: cols.count)
            return rows.map { row in
                var out: [(Double, Cell?)] = [], left = row.cells[...], c = 0
                while c < cols.count {
                    if busy[c] > 0 { busy[c] -= 1; out.append((cols[c], nil)); c += 1; continue }
                    guard let cell = left.popFirst() else { out.append((cols[c], nil)); c += 1; continue }
                    let end = min(cols.count, c + max(1, cell.span ?? 1))
                    for k in c..<end { busy[k] = max(0, (cell.rowspan ?? 1) - 1) }
                    out.append((cols[c..<end].reduce(0, +), cell))
                    c = end
                }
                return out
            }
        }
    }
    case para(String, WordPara?), table(Table), other(String)

    private enum K: String, CodingKey { case t, id }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: K.self), id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        switch try? c.decode(String.self, forKey: .t) {
        case "p": self = .para(id, try WordPara(from: decoder))
        case "table": self = .table(try Table(from: decoder))
        default: self = .other(id)
        }
    }

    var id: String { switch self { case .para(let id, _), .other(let id): id; case .table(let t): t.id } }

    fileprivate var paras: [WordPara] {
        switch self {
        case .para(_, let p): p.map { [$0] } ?? []
        case .table(let t): t.rows.flatMap { $0.cells.flatMap { $0.blocks.flatMap(\.paras) } }
        case .other: []
        }
    }
}

struct WordBlock: Decodable {
    struct Ops: Decodable { let home, view, autosave, archive, rename, assist, create: String }
    struct Listed: Decodable, Identifiable { let id, title, updated_at: String; let version: Int }
    let document_id, title: String
    let document_kind: String?
    let version: Int
    let editable: Bool
    let blocks: [WordNode]
    let draft, docx_url, pdf_url: String?
    let upload_url: String
    let ops: Ops
    let documents: [Listed]?
}

/// Một lượt mở văn bản: nội dung đang thấy, thay đổi so với file gốc, và việc cất lên máy chủ.
@MainActor @Observable final class WordSession {
    struct Content { var nodes: [WordNode]; var paras: [String: WordPara]; var removed: [String] = [] }
    struct Answer: Decodable {
        struct Edit: Decodable { let id, before, text: String }
        struct Addition: Decodable { let after, text: String }
        let reply: String
        let edits: [Edit]
        let additions: [Addition]
    }
    enum Saving: Equatable { case saved, saving, failed(String) }

    let block: WordBlock
    private let api: API
    private let base: [String: WordPara]
    private let id = UUID().uuidString
    /// Phiên bản trang này được vẽ từ đó, phiên bản mới nhất đã biết, và bản sửa dở của lượt khác đang hiện trong trang.
    @ObservationIgnored private var at: Int
    @ObservationIgnored private var head: Int
    @ObservationIgnored private var over: String
    private(set) var content: Content
    private(set) var past: [Content] = []
    private(set) var saving = Saving.saved
    private var again = false
    private var born = 0
    /// Chưa có khung thể thức: trợ lý tự viết cả tên văn bản.
    private let blank: Bool

    init(_ block: WordBlock, api: API) {
        self.block = block
        self.api = api
        base = Dictionary(block.blocks.flatMap(\.paras).map { ($0.id, $0) }) { a, _ in a }
        content = Content(nodes: block.blocks, paras: base)
        at = block.version; head = block.version; over = block.draft ?? ""
        blank = !block.blocks.contains { if case .table = $0 { true } else { false } }
    }

    private func change(_ edit: (inout Content) -> Void) {
        past.append(content)
        edit(&content)
        Task { await save() }
    }

    func undo() {
        guard let last = past.popLast() else { return }
        content = last
        Task { await save() }
    }

    /// Chữ người vừa gõ cho một đoạn; xoá hết chữ của một đoạn ngoài bảng là bỏ đoạn đó.
    func write(_ id: String, _ text: String) {
        guard var p = content.paras[id], p.text != text else { return }
        let top = content.nodes.firstIndex { $0.id == id }
        change { c in
            if text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, let top, c.nodes.count > 1 {
                c.nodes.remove(at: top)
                c.paras[id] = nil
                if p.after == nil { c.removed.append(id) }
            } else {
                p.write(text)
                c.paras[id] = p
            }
        }
    }

    /// Gửi trợ lý: cả văn bản, hoặc đúng một đoạn. Trợ lý chỉ đề xuất; app đặt chữ lên trang, người dùng hoàn tác được.
    func assist(_ ask: String, only: String?) async throws -> String {
        let order = content.nodes.flatMap(ids).compactMap { content.paras[$0] }.filter { $0.locked == nil }
        let filled = order.filter { !$0.text.trimmingCharacters(in: .whitespaces).isEmpty }
        let sent = only.map { id in order.filter { $0.id == id } } ?? (filled.isEmpty ? Array(order.prefix(1)) : filled)
        let paragraphs = try JSONEncoder().encode(sent.map { ["id": $0.id, "text": $0.text] })
        let r = try await api.command(block.ops.assist, ["document_id": .string(block.document_id), "instruction": .string(ask), "scope": .string(only == nil ? "document" : "selection"),
                                                        "paragraphs_json": .string(String(decoding: paragraphs, as: UTF8.self))], key: UUID().uuidString, timeout: 240)
        guard r.status == "ok", let answer: Answer = r.output?.decoded() else { throw APIError(message: r.error.isEmpty ? "Trợ lý chưa viết được, thử lại nhé" : r.error) }
        if !answer.edits.isEmpty || !answer.additions.isEmpty { change { place(answer, &$0) } }
        return answer.reply
    }

    func place(_ answer: Answer, _ c: inout Content) {
        var tail: [String: String] = [:]   // nhiều đoạn thêm ở cùng một chỗ: đoạn sau đứng sau đoạn trước
        for e in answer.edits {
            guard var p = c.paras[e.id] else { continue }
            let lines = Self.lines(e.text), was = e.before.trimmingCharacters(in: .whitespacesAndNewlines)
            let fresh = was.isEmpty || was == "[Nội dung]"   // chỗ trống của khung thể thức; đoạn đã có chữ thì giữ định dạng của người viết
            let model = p
            if fresh { p.dress(lines[0], page: blank) } else { p.write(lines[0]) }
            c.paras[e.id] = p
            tail[e.id] = insert(lines.dropFirst(), after: e.id, like: model, dressed: fresh, &c)
        }
        for a in answer.additions { if let model = c.paras[a.after] { tail[a.after] = insert(Self.lines(a.text)[...], after: tail[a.after] ?? a.after, like: model, dressed: true, &c) } }
    }

    /// Thêm đoạn ngay sau đoạn ``spot``, trả đoạn cuối vừa thêm. Chỉ thêm ở thân văn bản, trong ô bảng thì nối vào chính đoạn đó.
    private func insert(_ lines: ArraySlice<String>, after spot: String, like model: WordPara, dressed: Bool, _ c: inout Content) -> String {
        guard !lines.isEmpty else { return spot }
        guard var i = c.nodes.firstIndex(where: { $0.id == spot }) else {
            if var p = c.paras[spot] { p.write(([p.text] + lines).joined(separator: "\n")); c.paras[spot] = p }
            return spot
        }
        for line in lines {
            born += 1
            var p = model
            p.id = "moi-\(born)"; p.after = model.after ?? model.id; p.list = nil
            if dressed { p.dress(line, page: blank) } else { p.write(line) }
            i += 1
            c.nodes.insert(.para(p.id, nil), at: i)
            c.paras[p.id] = p
        }
        return "moi-\(born)"
    }

    static func lines(_ text: String) -> [String] {
        let parts = text.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        return parts.isEmpty ? [text.trimmingCharacters(in: .whitespacesAndNewlines)] : parts
    }

    private func ids(_ n: WordNode) -> [String] {
        switch n {
        case .para(let id, _): [id]
        case .table(let t): t.rows.flatMap { $0.cells.flatMap { $0.blocks.flatMap(ids) } }
        case .other: []
        }
    }

    /// Mọi thay đổi của lượt mở này so với file gốc, theo thứ tự trên trang; bỏ đoạn đứng cuối để mốc của đoạn mới còn đó.
    var changes: [JSON] { changes(content) }

    func changes(_ content: Content) -> [JSON] {
        var out: [JSON] = []
        for p in content.nodes.flatMap(ids).compactMap({ content.paras[$0] }) {
            let runs = JSON.array(p.runs.map(\.op))
            if let after = p.after {
                var op: [String: JSON] = ["op": .string("insert"), "after": .string(after), "runs": runs]
                if let align = p.style?.align, align != base[after]?.style?.align { op["align"] = .string(align) }
                out.append(.object(op))
            } else if let was = base[p.id], was != p {
                if was.runs != p.runs { out.append(.object(["op": .string("set"), "id": .string(p.id), "runs": runs])) }
                if let align = p.style?.align, align != was.style?.align { out.append(.object(["op": .string("para"), "id": .string(p.id), "align": .string(align)])) }
            }
        }
        return out + content.removed.map { .object(["op": .string("delete"), "id": .string($0)]) }
    }

    /// Cất một lần một lượt; đổi tiếp trong lúc đang cất thì cất lại ngay sau đó.
    func save() async {
        guard saving != .saving else { again = true; return }
        saving = .saving
        repeat {
            again = false
            do {
                let ops = changes
                let body = ops.isEmpty && at == head ? "" : String(decoding: try JSONEncoder().encode(ops), as: UTF8.self)
                let r = try await api.command(block.ops.autosave, ["document_id": .string(block.document_id), "base_version": .number(Double(at)), "head_version": .number(Double(head)),
                                                                  "ops_json": .string(body), "session": .string(id), "over": .string(over)], key: UUID().uuidString)
                struct Out: Decodable { let base_version, version: Int }
                guard r.status == "ok", let out: Out = r.output?.decoded() else { throw APIError(message: r.error.isEmpty ? "Chưa lưu được" : r.error) }
                at = out.base_version; head = out.version; over = ""
                saving = .saved
            } catch { saving = .failed(error.localizedDescription); return }
        } while again
    }
}

// MARK: - Vẽ

/// Khối ``word``: thư viện khi chưa mở văn bản nào, trang soạn khi đã mở.
struct WordStage: View {
    let block: WordBlock
    @Environment(Desk.self) private var desk: Desk?
    @State private var opened: WordBlock?
    @State private var listed: WordBlock?
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        if let doc = opened ?? (block.document_id.isEmpty ? nil : block) {
            WordView(block: doc, back: opened == nil ? nil : ("Văn bản", { opened = nil; Task { await refresh() } })).id(doc.document_id)
        } else { library(listed ?? block) }
    }

    private func library(_ b: WordBlock) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                StageTitle(title: "Tệp Word")
                HStack(spacing: 10) {
                    Button { Task { await create() } } label: { Label("Văn bản mới", systemImage: "plus") }.buttonStyle(.borderedProminent)
                    AttachButton(types: [UTType("org.openxmlformats.wordprocessingml.document") ?? .data], onPick: { data, name in Task { await upload(data, name) } },
                                 onError: { error = $0 }) { Label("Tải Word lên", systemImage: "square.and.arrow.up") }
                        .buttonStyle(.bordered)
                    if busy { ProgressView().controlSize(.small) }
                }
                .disabled(busy)
                if let error { Label(error, systemImage: "exclamationmark.triangle").font(.t14).foregroundStyle(Color.bad) }
                let docs = b.documents ?? []
                if docs.isEmpty { EmptyState("Chưa có văn bản nào") }
                VStack(spacing: 0) {
                    ForEach(docs) { d in
                        Button { Task { await show(d.id) } } label: {
                            StageRow(symbol: "doc.text", title: d.title, note: "Sửa \(Fmt.datetime(d.updated_at))")
                        }
                        .buttonStyle(.plain)
                        if d.id != docs.last?.id { Divider().padding(.leading, 50) }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func create() async {
        await work { api in
            struct Made: Decodable { let document_id: String }
            let r = try await api.command(block.ops.create, [:], key: UUID().uuidString)
            guard r.status == "ok", let made: Made = r.output?.decoded() else { throw APIError(message: r.error.isEmpty ? "Chưa tạo được văn bản" : r.error) }
            opened = try await WordBlock.load(made.document_id, view: block.ops.view, api: api)
        }
    }

    private func upload(_ data: Data, _ name: String) async {
        await work { api in
            struct Sent: Decodable { let status: String?; let error: String?; let output: Made?; struct Made: Decodable { let document_id: String } }
            let (body, _) = try await api.request(block.upload_url, method: "POST", body: data,
                                                  headers: ["X-Filename": name.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? "van-ban.docx"], timeout: 120)
            let sent = try? JSONDecoder().decode(Sent.self, from: body)
            guard let id = sent?.output?.document_id else { throw APIError(message: sent?.error.flatMap { $0.isEmpty ? nil : $0 } ?? "Chưa tải lên được tệp này") }
            opened = try await WordBlock.load(id, view: block.ops.view, api: api)
        }
    }

    private func show(_ id: String) async { await work { opened = try await WordBlock.load(id, view: block.ops.view, api: $0) } }

    private func refresh() async {
        guard let desk, case .card(let page)? = try? await desk.api.query(block.ops.home) else { return }
        listed = page.word ?? listed
    }

    private func work(_ job: (API) async throws -> Void) async {
        guard let desk, !busy else { return }
        busy = true; error = nil
        defer { busy = false }
        do { try await job(desk.api) } catch { self.error = error.localizedDescription }
    }
}

extension CardPage {
    var word: WordBlock? { blocks.lazy.compactMap { if case .word(let w) = $0 { w } else { nil } }.first }
}

extension WordBlock {
    static func load(_ id: String, view: String, api: API) async throws -> WordBlock {
        guard case .card(let page) = try await api.query(view, ["document_id": .string(id)]), let word = page.word else { throw APIError(message: "Không mở được văn bản") }
        return word
    }
}

/// Một hàng trong danh sách của màn soạn.
struct StageRow: View {
    let symbol, title: String
    var note = ""
    var body: some View {
        HStack(spacing: 14) {
            Image(systemName: symbol).font(.system(size: 18)).foregroundStyle(Color.accent).frame(width: 36, height: 36)
                .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.accent.opacity(0.1)))
            VStack(alignment: .leading, spacing: 2) {
                Text(title).lineLimit(2).multilineTextAlignment(.leading)
                if !note.isEmpty { Text(note).font(.t12).foregroundStyle(.secondary).lineLimit(2).multilineTextAlignment(.leading) }
            }
            Spacer(minLength: 8)
            Image(systemName: "chevron.right").font(.system(size: 12, weight: .semibold)).foregroundStyle(.tertiary)
        }
        .padding(.vertical, 10).contentShape(Rectangle())
    }
}

/// Tên của màn soạn ở màn đầu: chỉ cần khi màn chiếm trọn iPhone, nơi khác thẻ đã ghi tên.
struct StageTitle: View {
    let title: String
    @Environment(\.stageClose) private var close
    var body: some View { if close != nil { StageHead(title: title, back: nil) {} } }
}

/// Đầu của một thứ đang mở trong màn soạn: ``LeadButton`` ở góc trái, tên, rồi các nút của nó ở bên phải. Nằm trong thẻ đã ghi tên thì không lặp tên.
struct StageHead<Actions: View>: View {
    let title: String
    var note = ""
    let back: (title: String, go: () -> Void)?
    @ViewBuilder let actions: () -> Actions
    @Environment(\.stageClose) private var close

    var body: some View {
        HStack(spacing: 12) {
            if back != nil || close != nil { LeadButton(back: back?.go) }
            VStack(alignment: .leading, spacing: 1) {
                if back != nil || close != nil { Text(title).font(.t16).fontWeight(.semibold).lineLimit(1) }
                if !note.isEmpty { Text(note).font(.t12).foregroundStyle(.secondary) }
            }
            Spacer(minLength: 4)
            StageActions { actions() }
        }
    }
}

/// Các việc của màn, góc phải: iPhone gom vào một viên kính như đầu màn chat; không có việc nào thì không có viên.
struct StageActions<Content: View>: View {
    @ViewBuilder let content: () -> Content

    var body: some View {
        #if os(iOS)
        Group(subviews: content().font(.system(size: 17, weight: .medium)).menuStyle(.button).buttonStyle(Slot())) { items in
            if !items.isEmpty {
                HStack(spacing: 0) { items }
                    .frame(minWidth: 40, minHeight: 40).padding(.horizontal, items.count > 1 ? 4 : 0)
                    .modifier(PhoneGlass(shape: Capsule()))
            }
        }
        #else
        HStack(spacing: 14) { content() }.font(.system(size: 17)).buttonStyle(.plain)
        #endif
    }

    private struct Slot: ButtonStyle {
        func makeBody(configuration: Configuration) -> some View {
            configuration.label.padding(.horizontal, 10).frame(minWidth: 40, minHeight: 40).contentShape(Rectangle()).opacity(configuration.isPressed ? 0.5 : 1)
        }
    }
}

struct WordView: View {
    let block: WordBlock
    var back: (title: String, go: () -> Void)?
    /// Câu nhờ gửi ngay khi mở (văn bản vừa tạo từ màn Văn bản).
    var brief = ""
    @Environment(Desk.self) private var desk: Desk?
    @State private var session: WordSession?

    var body: some View {
        Group {
            if let session, let desk { WordEditor(session: session, api: desk.api, back: back, brief: brief) } else { ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity) }
        }
        .onAppear { if session == nil, let desk { session = WordSession(block, api: desk.api) } }
    }
}

private struct WordEditor: View {
    let session: WordSession
    let api: API
    let back: (title: String, go: () -> Void)?
    let brief: String
    @Environment(Desk.self) private var desk: Desk?
    @State private var title = ""
    @State private var chosen: String?
    @State private var ask = ""
    @State private var writing = false
    @State private var started = false
    @State private var said = ""
    @State private var failed = false
    @State private var sharing = false
    @State private var renaming = false
    @State private var name = ""
    @State private var dropping = false
    @State private var shown: OriginalFile?
    @State private var typing: String?   // đoạn đang gõ
    @Environment(\.stageClose) private var close

    private var status: String {
        switch session.saving {
        case .saved: session.past.isEmpty ? "" : "Đã lưu"
        case .saving: "Đang lưu…"
        case .failed: "Chưa lưu được"
        }
    }

    var body: some View {
        VStack(spacing: 12) {
            StageHead(title: title, note: typing != nil ? "" : status, back: back) {
                if typing != nil { Button("Xong") { typing = nil }.fontWeight(.semibold).foregroundStyle(Color.accent) } else {
                if !session.past.isEmpty { Button { chosen = nil; session.undo() } label: { Image(systemName: "arrow.uturn.backward") }.accessibilityLabel("Hoàn tác").disabled(writing) }
                if session.block.document_kind != nil { Button { sharing = true } label: { Image(systemName: "person.badge.plus") }.accessibilityLabel("Chia sẻ") }
                menu
                }
            }
            if case .failed(let why) = session.saving {
                HStack { Text(why).font(.t14).foregroundStyle(Color.bad); Spacer(); Button("Thử lại") { Task { await session.save() } } }
            }
            ScrollView {
                let paper = WordPaper(session: session, chosen: $chosen, typing: $typing).frame(maxWidth: 760).environment(\.colorScheme, .light)   // luôn giấy trắng, chữ đen như bản in
                if close != nil { paper.padding(.horizontal, 16).padding(.vertical, 12) } else {
                    paper.padding(.horizontal, 20).padding(.vertical, 26)
                        .background(RoundedRectangle(cornerRadius: 6).fill(.white).shadow(color: .black.opacity(0.12), radius: 6, y: 2))
                        .padding(.horizontal, 3).padding(.vertical, 6).frame(maxWidth: .infinity)
                }
            }
            .background(close == nil ? Color.clear : .white).padding(.horizontal, close == nil ? 0 : -CardFrame.pad)   // iPhone: cả màn là tờ giấy
            .scrollDismissesKeyboard(.interactively)
            if session.block.editable, typing == nil { assistant }   // đang gõ: nhường chỗ cho tờ giấy
        }
        .onAppear { if title.isEmpty { title = session.block.title } }
        .task {
            guard !brief.isEmpty, !started else { return }
            started = true
            ask = brief
            await send()
        }
        .sheet(isPresented: $sharing) { DocumentShareSheet(api: api, kind: session.block.document_kind ?? "", document: session.block.document_id) {} }
        .sheet(item: $shown) { PDFSheet(file: $0) }
        .alert("Đổi tên văn bản", isPresented: $renaming) {
            TextField("Tên", text: $name)
            Button("Huỷ", role: .cancel) {}
            Button("Đổi tên") { Task { await rename() } }
        }
        .confirmationDialog("Đưa vào thùng rác?", isPresented: $dropping, titleVisibility: .visible) {
            Button("Đưa vào thùng rác", role: .destructive) { Task { await drop() } }
        } message: { Text("Có thể lấy lại trong 30 ngày. Các lượt chia sẻ cũ sẽ bị thu hồi.") }
    }

    private var menu: some View {
        Menu {
            if let pdf = session.block.pdf_url { Button { Task { await openPDF(pdf) } } label: { Label("Xem bản in PDF", systemImage: "doc.richtext") } }
            if let docx = session.block.docx_url { Button { Task { await saveWord(docx) } } label: { Label("Tải file Word", systemImage: "square.and.arrow.down") } }
            if session.block.editable {
                Button { name = title; renaming = true } label: { Label("Đổi tên", systemImage: "pencil") }
                if back != nil { Button(role: .destructive) { dropping = true } label: { Label("Đưa vào thùng rác", systemImage: "trash") } }
            }
        } label: { Image(systemName: "ellipsis") }
        .menuIndicator(.hidden).fixedSize().accessibilityLabel("Thao tác khác")
    }

    @ViewBuilder private var assistant: some View {
        VStack(alignment: .leading, spacing: 8) {
            if writing { HStack(spacing: 8) { ProgressView().controlSize(.small); Text("Trợ lý đang viết…").font(.t14).foregroundStyle(.secondary) } }
            else if !said.isEmpty { Text(said).font(.t14).foregroundStyle(failed ? Color.bad : .secondary).lineLimit(4).textSelection(.enabled) }
            if let chosen, let p = session.content.paras[chosen], !p.text.isEmpty {
                HStack(spacing: 6) {
                    Text("Chỉ sửa đoạn: \(p.text)").font(.t12).lineLimit(1)
                    Button { self.chosen = nil } label: { Image(systemName: "xmark.circle.fill") }.buttonStyle(.plain).accessibilityLabel("Sửa cả văn bản")
                }
                .foregroundStyle(Color.accent)
            }
            WriteBox(text: $ask, placeholder: "Nhờ trợ lý viết hoặc sửa…", ready: !ask.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, lines: 1...5, busy: writing) { Task { await send() } }
        }
    }

    private func send() async {
        let text = ask.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !writing else { return }
        let only = chosen.flatMap { session.content.paras[$0] }.flatMap { $0.text.isEmpty ? nil : $0.id }
        writing = true; failed = false
        defer { writing = false }
        do { said = try await session.assist(text, only: only); ask = ""; chosen = nil } catch { said = error.localizedDescription; failed = true }
    }

    private func rename() async {
        let to = name.trimmingCharacters(in: .whitespaces)
        guard !to.isEmpty, to != title else { return }
        if await run(session.block.ops.rename, ["document_id": .string(session.block.document_id), "title": .string(to)]) { title = to }
    }

    private func drop() async {
        if await run(session.block.ops.archive, ["document_id": .string(session.block.document_id)]) { back?.go() }
    }

    private func run(_ command: String, _ input: Input) async -> Bool {
        do {
            let r = try await api.command(command, input, key: UUID().uuidString)
            desk?.show(r.status == "ok" ? r.summary ?? "Xong" : r.error, isError: r.status != "ok")
            return r.status == "ok"
        } catch { desk?.show(error.localizedDescription, isError: true); return false }
    }

    private func openPDF(_ path: String) async {
        do { shown = OriginalFile(title: title, filename: title + ".pdf", data: try await api.download(path), page: nil) } catch { desk?.show(error.localizedDescription, isError: true) }
    }

    private func saveWord(_ path: String) async {
        do { _ = saveFile(try await api.download(path), suggestedName: title + ".docx") } catch { desk?.show(error.localizedDescription, isError: true) }
    }
}

/// Trang giấy: đọc vừa bề rộng máy (không thu nhỏ cả khổ A4), chạm vào đoạn nào thì gõ ngay ở đoạn đó.
private struct WordPaper: View {
    let session: WordSession
    @Binding var chosen: String?
    @Binding var typing: String?
    @State private var text = ""
    @FocusState private var focus: String?
    @Environment(Desk.self) private var desk: Desk?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) { ForEach(session.content.nodes, id: \.id) { node($0, scale: 1.2) } }
            .onChange(of: focus) { old, new in if new == nil, old == typing { typing = nil } }   // sang đoạn khác thì ô cũ mất con trỏ trước khi ô mới nhận
            .onChange(of: typing) { old, new in if let old, new == nil { session.write(old, text) } }
            .onDisappear { if let typing { session.write(typing, text) } }
    }

    private func node(_ n: WordNode, scale: CGFloat) -> AnyView {
        switch n {
        case .para(let id, _): AnyView(paragraph(id, scale: scale))
        case .table(let t): AnyView(table(t))
        case .other: AnyView(EmptyView())
        }
    }

    @ViewBuilder private func paragraph(_ id: String, scale: CGFloat) -> some View {
        if let p = session.content.paras[id] {
            let align = p.style?.align
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                if let list = p.list { Text(list.label).font(Self.font(p.runs.first, scale)).padding(.leading, CGFloat(list.level ?? 0) * 14) }
                Group {
                    if typing == id {
                        TextField("", text: $text, axis: .vertical).textFieldStyle(.plain).font(Self.font(p.runs.first, scale)).focused($focus, equals: id).task { focus = id }
                    } else { Text(styled(p, scale)).frame(maxWidth: .infinity, minHeight: 12, alignment: align == "center" ? .center : align == "right" ? .trailing : .leading) }
                }
                .multilineTextAlignment(align == "center" ? .center : align == "right" ? .trailing : .leading)
            }
            .foregroundStyle(.black)
            .padding(.horizontal, 4).padding(.vertical, 2)
            .background(RoundedRectangle(cornerRadius: 4).fill(chosen == id ? Color.accent.opacity(0.1) : .clear))
            .overlay(alignment: .bottom) { if p.style?.rule == true { Rectangle().fill(.black).frame(width: 90, height: 0.7) } }
            .padding(.leading, p.list == nil ? min(40, CGFloat(p.style?.ind_l ?? 0)) : 0).padding(.bottom, min(14, CGFloat(p.style?.sp_after ?? 0)))
            .contentShape(Rectangle())
            .onTapGesture { edit(p) }
        }
    }

    @ViewBuilder private func table(_ t: WordNode.Table) -> some View {
        let drawn = VStack(spacing: 0) {
            ForEach(Array(t.placed.enumerated()), id: \.offset) { _, row in
                Columns(weights: row.map(\.weight)) {
                    ForEach(Array(row.enumerated()), id: \.offset) { _, item in
                        VStack(alignment: .leading, spacing: 0) { ForEach(item.cell?.blocks ?? [], id: \.id) { node($0, scale: 0.98) } }
                            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading).padding(2)
                            .border(t.borders == true || item.cell?.borders == true ? Color.black.opacity(0.55) : .clear, width: 0.5)
                    }
                }
            }
        }
        if t.cols.count > 4 { ScrollView(.horizontal) { drawn.frame(width: CGFloat(t.cols.count) * 96) } } else { drawn }
    }

    private func edit(_ p: WordPara) {
        guard session.block.editable, typing != p.id else { return }
        if let typing { session.write(typing, text) }
        if let why = p.locked { typing = nil; desk?.show("Đoạn này chỉ xem ở đây: \(why)"); return }
        chosen = p.id; text = p.text; typing = p.id
    }

    private func styled(_ p: WordPara, _ scale: CGFloat) -> AttributedString {
        let indent = (p.style?.ind_first ?? 0) > 0 && p.style?.align != "center" ? "\u{2003}\u{2003}" : ""
        return p.runs.reduce(into: AttributedString(indent)) { out, r in
            var piece = AttributedString(r.text)
            piece.font = Self.font(r, scale)
            if r.u == true { piece.underlineStyle = .single }
            if let hex = r.color.flatMap({ UInt32($0, radix: 16) }) {
                piece.foregroundColor = Color(red: Double(hex >> 16 & 255) / 255, green: Double(hex >> 8 & 255) / 255, blue: Double(hex & 255) / 255)
            }
            out += piece
        }
    }

    private static func font(_ r: WordRun?, _ scale: CGFloat) -> Font {
        let f = Font.custom("Times New Roman", size: CGFloat(r?.sz ?? 13) * scale).weight(r?.b == true ? .bold : .regular)
        return r?.i == true ? f.italic() : f
    }
}

/// Một hàng của bảng: bề rộng ô theo tỷ lệ cột trong file, các ô cao bằng nhau.
private struct Columns: Layout {
    let weights: [Double]

    private func widths(_ width: CGFloat) -> [CGFloat] {
        let sum = max(weights.reduce(0, +), 1)
        return weights.map { width * $0 / sum }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache _: inout ()) -> CGSize {
        let width = proposal.replacingUnspecifiedDimensions(by: CGSize(width: 320, height: 0)).width
        return CGSize(width: width, height: zip(subviews, widths(width)).map { $0.sizeThatFits(ProposedViewSize(width: $1, height: nil)).height }.max() ?? 0)
    }

    func placeSubviews(in bounds: CGRect, proposal _: ProposedViewSize, subviews: Subviews, cache _: inout ()) {
        var x = bounds.minX
        for (view, w) in zip(subviews, widths(bounds.width)) {
            view.place(at: CGPoint(x: x, y: bounds.minY), proposal: ProposedViewSize(width: w, height: bounds.height))
            x += w
        }
    }
}
