import SwiftUI
import WebKit

// HAI MÀN SOẠN VỚI TRỢ LÝ: "Văn bản" (khối ``studio``: nói cần gì, văn bản Word mới mở ra ngay) và "Studio" (khối ``composer``: ấn phẩm từ dữ liệu của công ty).

struct StudioBlock: Decodable {
    struct Doc: Decodable { let create, view, home: String }
    struct Form: Decodable, Hashable { let key, label: String }
    struct Kind: Decodable { struct Open: Decodable { let query: String; let input: Input? }; let label: String; let subtitle: String?; let open: Open? }
    let title: String
    let subtitle: String?
    let examples: [String]
    let doc: Doc
    let forms: [Form]
    let kinds: [Kind]
}

/// Câu mẫu để bấm: điền vào ô viết, người dùng sửa rồi gửi.
private struct Examples: View {
    let all: [String]
    @Binding var text: String
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Gợi ý").font(.t14).foregroundStyle(.secondary)
            ForEach(all.prefix(4), id: \.self) { e in
                Button { text = e } label: {
                    Text(e).font(.t14).lineLimit(2).multilineTextAlignment(.leading).frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 14).padding(.vertical, 10).background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.surface2))
                }
                .buttonStyle(.plain)
            }
        }
    }
}

struct StudioView: View {
    let block: StudioBlock
    let open: (OpenRequest) -> Void
    @Environment(Desk.self) private var desk: Desk?
    @State private var ask = ""
    @State private var form = ""
    @State private var busy = false
    @State private var error: String?
    @State private var made: (doc: WordBlock, brief: String)?

    var body: some View {
        if let made { WordView(block: made.doc, back: ("Văn bản", { self.made = nil }), brief: made.brief) } else { start }
    }

    private var start: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                StageTitle(title: "Văn bản")
                Text(block.title).font(.t20).fontWeight(.semibold)
                WriteBox(text: $ask, placeholder: "Nói cần soạn gì, trợ lý viết ra văn bản Word", ready: !ask.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, busy: busy) { Task { await create() } }
                if !block.forms.isEmpty {
                    LabeledContent("Loại văn bản") {
                        Picker("Loại văn bản", selection: $form) { Text("Tự chọn").tag(""); ForEach(block.forms, id: \.key) { Text($0.label).tag($0.key) } }.labelsHidden()
                    }
                }
                if let error { Label(error, systemImage: "exclamationmark.triangle").font(.t14).foregroundStyle(Color.bad) }
                if ask.isEmpty { Examples(all: block.examples, text: $ask) }
                VStack(spacing: 0) {
                    ForEach(block.kinds.filter { $0.open != nil }, id: \.label) { k in
                        Button { if let to = k.open { open(OpenRequest(title: k.label, query: to.query, input: to.input ?? [:])) } } label: {
                            StageRow(symbol: k.open?.query == block.doc.home ? "folder" : "doc.badge.plus", title: k.label, note: k.subtitle ?? "")
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .scrollDismissesKeyboard(.interactively)
    }

    private func create() async {
        let brief = ask.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let desk, !busy, !brief.isEmpty else { return }
        busy = true; error = nil
        defer { busy = false }
        do {
            struct Made: Decodable { let document_id: String }
            let r = try await desk.api.command(block.doc.create, ["title": .string(String(brief.prefix(80))), "form": .string(form), "brief": .string(form.isEmpty ? brief : "")], key: UUID().uuidString)
            guard r.status == "ok", let id = (r.output?.decoded() as Made?)?.document_id else { throw APIError(message: r.error.isEmpty ? "Chưa tạo được văn bản" : r.error) }
            made = (try await WordBlock.load(id, view: block.doc.view, api: desk.api), brief)
            ask = ""
        } catch { self.error = error.localizedDescription }
    }
}

// MARK: - Studio (ấn phẩm)

struct ComposerBlock: Decodable {
    struct Kind: Decodable { let key, label: String; let example: String? }
    struct Format: Decodable { let key, label: String }
    struct Listed: Decodable, Identifiable { let id, title, kind_label, status_label, at: String }
    struct Turn: Decodable { let role, text: String; let status: String? }
    struct Layout: Decodable { let html: String? }
    struct Commands: Decodable { let export, download, delete, view, stop: String }
    let session_id, title, kind_label, status, status_label, error, document_kind, stream: String
    let kinds: [Kind]
    let formats: [Format]
    let history: [Listed]
    let turns: [Turn]
    let layout: Layout
    let commands: Commands
}

/// Một dòng của luồng soạn (``/v1/compose/stream``).
struct ComposeEvent: Decodable { let type: String; let session_id, text, title, message, status, error: String? }

struct ComposerView: View {
    let first: ComposerBlock
    let firstText: String
    @Environment(Desk.self) private var desk: Desk?
    @State private var now: (block: ComposerBlock, text: String)?
    @State private var ask = ""
    @State private var kind = ""
    /// Câu đang làm gì; nil = trợ lý không chạy.
    @State private var step: String?
    @State private var running = ""
    @State private var said: String?
    @State private var work: Task<Void, Never>?
    @State private var sharing = false
    @State private var dropping = false
    @State private var exporting = false
    @State private var shown: OriginalFile?

    private var c: ComposerBlock { now?.block ?? first }
    private var drafting: Bool { step != nil || c.status == "drafting" }

    var body: some View {
        Group { if c.session_id.isEmpty && step == nil { start } else { piece } }
            .sheet(isPresented: $sharing) { DocumentShareSheet(api: desk!.api, kind: c.document_kind, document: c.session_id) {} }
            .sheet(item: $shown) { PDFSheet(file: $0) }
            .task(id: c.status + c.session_id) {
                while !Task.isCancelled, step == nil, c.status == "drafting" {   // lượt đang chạy ở nơi khác: tự xem lại tới khi xong
                    try? await Task.sleep(for: .seconds(4))
                    await show(c.session_id)
                }
            }
    }

    private var start: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                StageTitle(title: "Studio")
                Text("Bạn muốn làm gì?").font(.t20).fontWeight(.semibold)
                box("Tờ giới thiệu, slide, bài đăng từ dữ liệu của công ty", lines: 3...8)
                LabeledContent("Loại ấn phẩm") {
                    Picker("Loại ấn phẩm", selection: $kind) { Text("Tự chọn").tag(""); ForEach(c.kinds, id: \.key) { Text($0.label).tag($0.key) } }.labelsHidden()
                }
                if let said { Text(said).font(.t14).foregroundStyle(Color.bad) }
                if ask.isEmpty { Examples(all: c.kinds.compactMap(\.example).filter { !$0.isEmpty }, text: $ask) }
                if !c.history.isEmpty {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Đã làm").font(.t16).fontWeight(.semibold)
                        ForEach(c.history) { h in
                            Button { Task { await show(h.id) } } label: {
                                StageRow(symbol: "doc.richtext", title: h.title, note: [h.kind_label, h.status_label, Fmt.datetime(h.at)].filter { !$0.isEmpty }.joined(separator: " · "))
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .scrollDismissesKeyboard(.interactively)
    }

    private var piece: some View {
        VStack(spacing: 12) {
            StageHead(title: c.session_id.isEmpty ? "Ấn phẩm mới" : c.title, note: c.kind_label, back: ("Studio", leave)) {
                if c.status == "ready", !drafting {
                    if exporting { ProgressView().controlSize(.small) } else {
                        Menu { ForEach(c.formats, id: \.key) { f in Button(f.label) { Task { await export(f) } } } } label: { Image(systemName: "square.and.arrow.down") }
                            .menuIndicator(.hidden).fixedSize().accessibilityLabel("Xuất tệp")
                    }
                    Button { sharing = true } label: { Image(systemName: "person.badge.plus") }.accessibilityLabel("Chia sẻ")
                }
                if !c.session_id.isEmpty, !drafting { Button { dropping = true } label: { Image(systemName: "trash") }.accessibilityLabel("Đưa vào thùng rác") }
            }
            preview.frame(maxWidth: .infinity, maxHeight: .infinity)
            VStack(alignment: .leading, spacing: 8) {
                if drafting {
                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small)
                        Text(step ?? "Trợ lý đang soạn…").font(.t14).foregroundStyle(.secondary).lineLimit(2)
                        Spacer(minLength: 8)
                        Button("Dừng") { Task { await stop() } }.disabled(running.isEmpty && c.session_id.isEmpty)
                    }
                } else if let line = said ?? (c.status == "failed" ? c.error : c.turns.last { $0.role == "assistant" }?.text), !line.isEmpty {
                    Text(line).font(.t14).foregroundStyle(c.status == "failed" || said != nil ? Color.bad : .secondary).lineLimit(3)
                }
                box("Muốn đổi gì?", lines: 1...5)
            }
        }
        .confirmationDialog("Đưa vào thùng rác?", isPresented: $dropping, titleVisibility: .visible) {
            Button("Đưa vào thùng rác", role: .destructive) { Task { await drop() } }
        } message: { Text("Có thể lấy lại trong 30 ngày. Các lượt chia sẻ cũ sẽ bị thu hồi.") }
    }

    @ViewBuilder private var preview: some View {
        if let html = c.layout.html, !html.isEmpty { StaticPage(html: html).clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous)) }
        else if let text = now?.text ?? (first.session_id.isEmpty ? nil : firstText), !text.isEmpty { ScrollView { MarkdownText(text: text).frame(maxWidth: .infinity, alignment: .leading) } }
        else { EmptyState(drafting ? "Ấn phẩm hiện ở đây khi trợ lý viết xong" : "Chưa có nội dung") }
    }

    private func box(_ hint: String, lines: ClosedRange<Int>) -> some View {
        WriteBox(text: $ask, placeholder: hint, ready: !ask.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, lines: lines, busy: drafting, submit: send)
    }

    // MARK: việc

    private func send() {
        guard let desk, !drafting else { return }
        let text = ask.trimmingCharacters(in: .whitespacesAndNewlines), old = c.session_id
        var body: [String: JSON] = old.isEmpty ? ["brief": .string(text)] : ["session_id": .string(old), "instruction": .string(text)]
        if old.isEmpty, !kind.isEmpty { body["kind"] = .string(kind) }
        step = "Đang bắt đầu…"; said = nil; running = old
        work = Task {
            var why: String?
            do {
                for try await ev in desk.api.lines(c.stream, body) as AsyncThrowingStream<ComposeEvent, Error> {
                    switch ev.type {
                    case "session": running = ev.session_id ?? running; ask = ""
                    case "status": step = ev.text ?? step
                    case "step": if ev.status == "running", let t = ev.title { step = "Đang lấy số liệu: \(t)" }
                    case "question": why = ev.text
                    case "error": why = ev.message
                    default: break
                    }
                }
            } catch { if !Task.isCancelled { why = error.localizedDescription } }
            guard !Task.isCancelled else { return }
            if !running.isEmpty { await show(running) }
            step = nil; said = why
        }
    }

    private func show(_ id: String) async {
        guard let desk else { return }
        do {
            guard case .card(let page) = try await desk.api.query(first.commands.view, ["session_id": .string(id)]), let block = page.composer else { return }
            now = (block, page.plain)
            said = nil
        } catch { said = error.localizedDescription }
    }

    /// Về màn đầu: lượt đang chạy vẫn chạy tiếp ở máy chủ và nằm trong "Đã làm".
    private func leave() {
        work?.cancel()
        step = nil; said = nil; ask = ""; running = ""
        Task {
            guard let desk, case .card(let page)? = try? await desk.api.query("compose.studio"), let block = page.composer else { return }
            now = (block, "")
        }
    }

    private func stop() async {
        _ = await run(c.commands.stop, ["session_id": .string(running.isEmpty ? c.session_id : running)])
    }

    private func drop() async {
        if await run(c.commands.delete, ["session_id": .string(c.session_id)]) != nil { leave() }
    }

    private func export(_ f: ComposerBlock.Format) async {
        struct Made: Decodable { let export_id: String }
        struct File: Decodable { let filename, data_b64: String }
        exporting = true
        defer { exporting = false }
        guard let desk, let made: Made = await run(c.commands.export, ["session_id": .string(c.session_id), "format": .string(f.key)])?.output?.decoded() else { return }
        do {
            let file: File = try await desk.api.data(c.commands.download, ["export_id": .string(made.export_id)])
            guard let data = Data(base64Encoded: file.data_b64) else { return }
            if f.key == "pdf" { shown = OriginalFile(title: c.title, filename: file.filename, data: data, page: nil) } else { _ = saveFile(data, suggestedName: file.filename) }
        } catch { desk.show(error.localizedDescription, isError: true) }
    }

    private func run(_ command: String, _ input: Input) async -> CommandResult? {
        do {
            guard let r = try await desk?.api.command(command, input, key: UUID().uuidString, timeout: 180) else { return nil }
            guard r.status == "ok" else { said = r.error; return nil }
            return r
        } catch { said = error.localizedDescription; return nil }
    }
}

extension CardPage {
    var composer: ComposerBlock? { blocks.lazy.compactMap { if case .composer(let c) = $0 { c } else { nil } }.first }
    /// Bản chữ máy chủ gửi kèm thẻ.
    var plain: String { blocks.compactMap { if case .text(_, let md, _) = $0 { md } else { nil } }.joined(separator: "\n\n") }
}

/// Trang HTML tĩnh máy chủ đã dựng (chính trang của bản gửi, bản PDF): không chạy mã, không đi đâu được.
private struct StaticPage {
    let html: String

    final class Guard: NSObject, WKNavigationDelegate {
        var shown = ""
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy { action.navigationType == .other ? .allow : .cancel }
    }

    func makeCoordinator() -> Guard { Guard() }

    @MainActor private func make(_ owner: Guard) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.defaultWebpagePreferences.allowsContentJavaScript = false
        config.websiteDataStore = .nonPersistent()
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = owner
        return web
    }

    @MainActor private func update(_ web: WKWebView, _ owner: Guard) {
        guard owner.shown != html else { return }
        owner.shown = html
        web.loadHTMLString(html, baseURL: nil)
    }
}

#if os(macOS)
extension StaticPage: NSViewRepresentable {
    func makeNSView(context: Context) -> WKWebView { make(context.coordinator) }
    func updateNSView(_ view: WKWebView, context: Context) { update(view, context.coordinator) }
}
#else
extension StaticPage: UIViewRepresentable {
    func makeUIView(context: Context) -> WKWebView { make(context.coordinator) }
    func updateUIView(_ view: WKWebView, context: Context) { update(view, context.coordinator) }
}
#endif
