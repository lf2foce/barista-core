import SwiftUI
import WebKit

/// KHUNG GIAO DIỆN RIÊNG của một gói (``ui.b_frame``, ADR 0283): trang tĩnh của gói chạy trong iframe khoá nguồn, không có danh tính người dùng.
/// Mọi lời nhờ của khung đi qua ``FrameBridge``: chỉ gọi được thao tác của chính gói (hoặc thao tác của lõi gói đã khai), lệnh đổi dữ liệu do app hỏi lại.
struct FrameBlock: Decodable {
    let module, src, title: String
    let uses, visits: [String]?
    let start: JSON?
}

extension CardPage {
    var framed: Bool { if case .frame? = stage { true } else { false } }
    /// Khối chiếm trọn thẻ (khung của gói, màn soạn): các khối khác của thẻ chỉ là bản thay thế cho nơi không vẽ được nó.
    var stage: Block? {
        blocks.first { switch $0 { case .frame, .word, .studio, .composer: true; default: false } }
    }
}

@MainActor @Observable final class FrameBridge: NSObject {
    struct Confirmation { let title, effect: String; let destructive: Bool; let answer: (Bool) -> Void }
    struct Sharing: Identifiable { let id, kind, document: String; let shelf: Bool }
    struct Shelving: Identifiable { let id: String }

    var confirming: Confirmation?
    var sharing: Sharing?
    var shelving: Shelving?
    var opening: OpenRequest?
    var failed: String?
    /// Người dùng vừa đổi gì đó trong hộp chia sẻ / hộp thêm vào Kho: trả lời khung khi hộp đóng.
    @ObservationIgnored var changed = false

    @ObservationIgnored private let frame: FrameBlock
    @ObservationIgnored private let api: API
    @ObservationIgnored var onChanged: () -> Void = {}
    @ObservationIgnored var visit: (URL) -> Void = { _ in }
    /// App đặt nút ✕ / ‹ ở góc trên bên TRÁI của khung: khung chừa chỗ và cất nút quay lại của nó.
    @ObservationIgnored var lead = false
    /// Khung đang ở sâu hơn màn đầu: nút của app thành ‹, bấm thì khung tự lùi một bước.
    private(set) var deep = false
    @ObservationIgnored var dark = false { didSet { if dark != oldValue { tellTheme() } } }
    @ObservationIgnored private var html = ""
    @ObservationIgnored private var consent = FrameConsent()

    static let world = WKContentWorld.defaultClient

    init(frame: FrameBlock, api: API) { self.frame = frame; self.api = api }

    /// Trang bọc: cầu nối nằm ở thế giới mã riêng của app nên mã trong khung không chạm tới được, chỉ gửi được tin nhắn.
    /// Địa chỉ của trang chứa khung, không bao giờ được tải: trình duyệt chỉ cho gói dùng ``crypto.randomUUID`` khi trang đứng ở https.
    private static let home = URL(string: "https://frame.invalid/")!
    private static let host = """
    <!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover">
    <style>html,body{margin:0;height:100%;overflow:hidden;background:transparent}iframe{display:block;border:0;width:100%;height:100%}</style>
    <iframe id="f" sandbox="allow-scripts allow-forms" allow="fullscreen"></iframe>
    """
    private static let listen = """
    (() => {
      const f = document.getElementById("f"), say = (m) => webkit.messageHandlers.barista.postMessage(JSON.stringify(m));
      f.addEventListener("load", () => { if (f.srcdoc) say({ host: "loaded" }); });
      addEventListener("message", (e) => { if (e.source === f.contentWindow && e.data && typeof e.data === "object") say({ frame: e.data }); });
      say({ host: "ready" });
    })();
    """

    /// Màu mép khung giáp phần máy chiếm: cầm dọc là mép trên (đồng hồ, pin), cầm ngang là mép bên (tai thỏ). App tô tiếp màu đó ra ngoài.
    var edge: Color?
    /// Nội dung của gói đã vào khung.
    private(set) var shown = false
    private static let edgeColor = """
        if (window !== top) {
          let last, due;
          const look = () => {
            due = 0;
            const flat = innerWidth > innerHeight;
            let e = flat ? document.elementFromPoint(1, innerHeight / 2) : document.elementFromPoint(innerWidth / 2, 1), c = "";
            for (; e; e = e.parentElement) { c = getComputedStyle(e).backgroundColor; if (!/^rgba.*, 0\\)$|transparent/.test(c)) break; }
            if (e && c !== last) webkit.messageHandlers.edge.postMessage(last = c);
          };
          const soon = () => { due ||= requestAnimationFrame(look); };
          new MutationObserver(soon).observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ["class", "style", "hidden"] });
          addEventListener("transitionend", soon); addEventListener("resize", soon); soon();
        }
        """

    /// ``rgb(217, 214, 255)`` hoặc ``color(srgb 0.85 0.84 1)``, hai dạng trình duyệt trả về.
    private static func color(_ css: String) -> Color? {
        let n = css.replacing("srgb", with: "").matches(of: #/[0-9.]+/#).compactMap { Double($0.output) }, full = css.hasPrefix("rgb") ? 255.0 : 1
        return n.count < 3 ? nil : Color(red: n[0] / full, green: n[1] / full, blue: n[2] / full)
    }

    @ObservationIgnored private(set) lazy var web: WKWebView = {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.preferences.isElementFullscreenEnabled = true
        #if os(iOS)
        config.allowsInlineMediaPlayback = true
        #endif
        config.userContentController.addUserScript(WKUserScript(source: Self.listen, injectionTime: .atDocumentEnd, forMainFrameOnly: true, in: Self.world))
        config.userContentController.add(Weak(self), contentWorld: Self.world, name: "barista")
        #if os(iOS)
        config.userContentController.addUserScript(WKUserScript(source: Self.edgeColor, injectionTime: .atDocumentEnd, forMainFrameOnly: false, in: Self.world))
        config.userContentController.add(Weak(self), contentWorld: Self.world, name: "edge")
        #endif
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        #if os(iOS)
        web.isOpaque = false
        web.backgroundColor = .clear
        web.scrollView.isScrollEnabled = false   // khung tự cuộn bên trong
        web.scrollView.contentInsetAdjustmentBehavior = .never
        #endif
        #if DEBUG
        web.isInspectable = true
        #endif
        return web
    }()

    func load() async {
        failed = nil
        do {
            html = String(decoding: try await api.download(frame.src), as: UTF8.self)
            web.loadHTMLString(Self.host, baseURL: Self.home)
        } catch { failed = error.localizedDescription }
    }

    // MARK: nói với khung

    private func post(_ message: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: message) else { return }
        web.callAsyncJavaScript("document.getElementById('f').contentWindow.postMessage(JSON.parse(m), '*')", arguments: ["m": String(decoding: data, as: UTF8.self)],
                                in: nil, in: Self.world)
    }

    private func reply(_ id: String, output: Any) { post(["type": "barista.reply", "id": id, "ok": true, "output": output]) }
    private func refuse(_ id: String, _ why: String) { post(["type": "barista.reply", "id": id, "ok": false, "error": why]) }
    private func tellTheme() { post(["type": "barista.theme", "dark": dark, "corner": lead ? LeadButton.reach : 14, "lead": lead]) }
    func back() { post(["type": "barista.back"]) }

    /// Hộp chia sẻ / thêm vào Kho vừa đóng.
    func closed(_ id: String) {
        if changed { consent.forget() }
        reply(id, output: ["changed": changed])
        changed = false
    }

    func answer(_ ok: Bool) {
        let c = confirming
        confirming = nil
        c?.answer(ok)
    }

    // MARK: nghe khung

    fileprivate func receive(_ body: Any) {
        guard let raw = body as? String, let message = try? JSONSerialization.jsonObject(with: Data(raw.utf8)) as? [String: Any] else { return }
        switch message["host"] as? String {
        case "ready":
            web.callAsyncJavaScript("document.getElementById('f').srcdoc = html", arguments: ["html": html], in: nil, in: Self.world)
            return
        case "loaded":
            shown = true
            deep = false
            tellTheme()
            if let start = frame.start, let value = start.plain { post(["type": "barista.start", "start": value]) }
            return
        default: break
        }
        guard let m = message["frame"] as? [String: Any], let type = m["type"] as? String else { return }
        let id = m["id"] as? String ?? "", input = m["input"] as? [String: Any] ?? [:]
        switch type {
        case "barista.depth": deep = m["deep"] as? Bool == true
        case "barista.query": Task { await query(id, m["name"] as? String ?? "", input) }
        case "barista.command": Task { await command(id, m["name"] as? String ?? "", input) }
        case "barista.open":
            guard let query = m["query"] as? String, Self.isOperation(query) else { return }
            opening = OpenRequest(title: String((m["title"] as? String ?? "").prefix(120)), query: query, input: input.mapValues(JSON.init(plain:)))
        case "barista.visit":
            guard let s = m["url"] as? String, let url = URLComponents(string: s), url.scheme == "https", url.user == nil, url.port == nil,
                  let host = url.host, frame.visits?.contains(host) == true, let to = url.url else { return }
            visit(to)
        case "barista.share":
            guard let kind = m["kind"] as? String, Self.isOperation(kind), let document = m["document_id"] as? String, !document.isEmpty else { return }
            sharing = Sharing(id: id, kind: kind, document: document, shelf: m["shelf"] as? Bool == true)
        case "barista.shelve_files": shelving = Shelving(id: id)
        case "barista.download":
            guard let data = Data(base64Encoded: m["base64"] as? String ?? "") else { return refuse(id, "Không tải được tệp") }
            let name = (m["filename"] as? String ?? "").components(separatedBy: CharacterSet(charactersIn: "/\\:").union(.controlCharacters)).joined(separator: "-")
            _ = saveFile(data, suggestedName: name.isEmpty ? "tep" : name)
            if !id.isEmpty { reply(id, output: ["downloaded": true]) }
        default: break
        }
    }

    static func isOperation(_ s: String) -> Bool { s.range(of: #"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$"#, options: .regularExpression) != nil }

    private func allowed(_ name: String) -> Bool { Self.isOperation(name) && (name.hasPrefix(frame.module + ".") || frame.uses?.contains(name) == true) }

    private func query(_ id: String, _ name: String, _ input: [String: Any]) async {
        guard allowed(name) else { return refuse(id, "Khung \(frame.module) chỉ được gọi thao tác của chính \(frame.module)") }
        do {
            let output = try await api.bridge(frame.module, "queries", name, input)
            consent.learn(name, output)
            reply(id, output: output)
        } catch { refuse(id, error.localizedDescription) }
    }

    private func command(_ id: String, _ name: String, _ input: [String: Any]) async {
        guard allowed(name) else { return refuse(id, "Khung \(frame.module) chỉ được gọi thao tác của chính \(frame.module)") }
        do {
            let question = consent.question(name, input, form: try await api.form(name))
            if let question {
                guard await ask(question) else { return refuse(id, "Người dùng đã huỷ xác nhận") }
            }
            consent.ran(name, input, asked: question != nil)
            reply(id, output: try await api.bridge(frame.module, "commands", name, input, key: UUID().uuidString))
            onChanged()
        } catch { refuse(id, error.localizedDescription) }
    }

    /// Hỏi một việc một lúc: khung nhờ thêm khi hộp đang mở thì bị từ chối.
    private func ask(_ q: FrameConsent.Question) async -> Bool {
        guard confirming == nil else { return false }
        return await withCheckedContinuation { go in
            confirming = Confirmation(title: q.title, effect: q.effect, destructive: q.destructive) { go.resume(returning: $0) }
        }
    }

    /// ``WKUserContentController`` giữ chặt nơi nhận tin: qua lớp này để khung đóng là bỏ được.
    private final class Weak: NSObject, WKScriptMessageHandler {
        weak var bridge: FrameBridge?
        init(_ bridge: FrameBridge) { self.bridge = bridge }
        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            if message.name == "edge" { bridge?.edge = (message.body as? String).flatMap(FrameBridge.color) } else if message.frameInfo.isMainFrame { bridge?.receive(message.body) }
        }
    }
}

extension FrameBridge: WKNavigationDelegate, WKUIDelegate {
    /// Khung không tự đi đâu được: chỉ trang bọc và nội dung nhúng sẵn.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        let url = action.request.url
        return url?.scheme == "about" || (url == Self.home && action.targetFrame?.isMainFrame == true) ? .allow : .cancel
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { Task { await load() } }

    #if os(macOS)
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo) async -> [URL]? {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        return await panel.begin() == .OK ? panel.urls : nil
    }
    #endif
}

/// Khi nào phải hỏi người dùng trước khi khung đổi dữ liệu (cùng luật web `frame-confirm.ts`). Câu hỏi lấy từ lời máy chủ và từ điều app tự đọc được, không lấy từ lời gói.
struct FrameConsent {
    struct Question { let title, effect: String; var destructive = false }
    private struct Folder { let name: String; let shared: Bool }

    private var folders: [String: Folder] = [:]
    private var bin: [String: String] = [:]
    private var agreed: Set<String> = []   // thư mục đã đồng ý thêm tài liệu trong lượt mở này: thêm nhiều tệp chỉ hỏi một lần

    mutating func learn(_ query: String, _ output: Any) {
        let list = { (key: String) in (output as? [String: Any])?[key] as? [[String: Any]] ?? [] }
        if query == "core.folders" {
            folders = list("folders").reduce(into: [:]) { out, f in
                if let id = f["id"] as? String { out[id] = Folder(name: f["name"] as? String ?? "", shared: f["shared"] as? Bool != false) }
            }
        }
        if query == "core.document_bin" {
            bin = list("items").reduce(into: [:]) { out, t in out["\(t["kind"] as? String ?? "")/\(t["id"] as? String ?? "")"] = t["title"] as? String }
        }
    }

    mutating func forget() { folders = [:]; agreed = [] }

    mutating func ran(_ command: String, _ input: [String: Any], asked: Bool) {
        if command == "core.place_document", asked, input["remove"] as? Bool != true, let id = input["folder_id"] as? String { agreed.insert(id) }
        if command == "core.move_folder" { agreed = [] }   // cả nhánh đổi người xem: lần thêm tài liệu tới phải hỏi lại
    }

    func question(_ command: String, _ input: [String: Any], form: FormSpec) -> Question? {
        let id = input["folder_id"] as? String ?? "", folder = folders[id], alone = folder?.shared == false
        let about = { (effect: String) in folder.map { "“\($0.name)”. \(effect)" } ?? effect }
        switch command {
        case "core.create_folder", "core.rename_folder", "talk.comment_document": return nil
        case "core.place_document":
            if input["remove"] as? Bool == true {
                return Question(title: "Gỡ khỏi thư mục?", effect: about("Mọi người sẽ mất quyền qua thư mục này và không còn mở được các nhận xét tại đây."), destructive: true)
            }
            return alone || agreed.contains(id) ? nil
                : Question(title: "Thêm vào thư mục?", effect: about("Những người có quyền vào thư mục sẽ thấy cả các phiên bản bạn cập nhật sau này."))
        case "core.move_folder":
            let parent = input["parent_id"] as? String ?? ""
            return alone && (parent.isEmpty || folders[parent]?.shared == false) ? nil
                : Question(title: "Chuyển thư mục?", effect: about("Người xem được nơi mới sẽ xem được cả thư mục này. Ai chỉ có quyền qua nơi cũ sẽ không mở được nữa."))
        case "core.drop_folder":
            return Question(title: "Xoá thư mục?", effect: about("Các thư mục con cũng bị xoá. Tài liệu bên trong không mất, vẫn ở chỗ người giữ."
                            + (alone ? "" : " Những người xem qua thư mục này sẽ không mở được nữa.") + " Không hoàn tác được."), destructive: true)
        case "core.document_life":
            switch input["action"] as? String {
            case "trash", "recover": return nil   // khung tự cho Hoàn tác
            case "purge":
                let title = bin["\(input["kind"] as? String ?? "")/\(input["id"] as? String ?? "")"].map { "“\($0)”. " } ?? ""
                return Question(title: "Xoá hẳn tài liệu?", effect: title + "Tài liệu và toàn bộ lịch sử phiên bản sẽ bị xoá khỏi Tệp. Không thể khôi phục.", destructive: true)
            case "handover":
                return Question(title: "Bàn giao tài liệu?", effect: "Người nhận: \(input["email"] as? String ?? ""). Người nhận sẽ giữ cả lịch sử và dữ liệu soạn thảo. "
                                + "Bạn sẽ mất quyền chủ tài liệu. Chia sẻ trực tiếp và liên kết gửi ngoài sẽ dừng.")
            default: break
            }
        default: break
        }
        if form.confirm == "none", form.irreversible != true { return nil }
        return Question(title: form.title, effect: form.effect?.isEmpty == false ? form.effect! : "Thao tác này có thể làm thay đổi dữ liệu.")
    }
}

extension API {
    /// Lời gọi thay cho khung của một gói: máy chủ kiểm lại thao tác đó thuộc gói.
    func bridge(_ module: String, _ kind: String, _ name: String, _ input: [String: Any], key: String? = nil) async throws -> Any {
        let (data, code) = try await request("/v1/app-bridge/\(module)/\(kind)/\(name)", method: "POST", body: JSONSerialization.data(withJSONObject: input),
                                             headers: ["Content-Type": "application/json"].merging(key.map { ["Idempotency-Key": $0] } ?? [:]) { $1 }, timeout: 300)
        let answer = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
        guard code == 200, answer["status"] as? String == "ok" else {
            let why = [answer["error"], answer["detail"]].compactMap { $0 as? String }.first { !$0.isEmpty }
            throw APIError(message: why ?? "Máy chủ chưa trả lời được (\(code))", status: code)
        }
        return answer["output"] ?? NSNull()
    }
}

extension JSON {
    /// Giá trị kiểu Foundation (để đưa qua trang web).
    var plain: Any? { (try? JSONEncoder().encode([self])).flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [Any] }?.first }
    init(plain value: Any) {
        self = (try? JSONSerialization.data(withJSONObject: [value])).flatMap { try? JSONDecoder().decode([JSON].self, from: $0) }?.first ?? .null
    }
}

// MARK: - Vẽ

extension EnvironmentValues {
    /// iPhone: màn đang chiếm trọn khung làm việc, bấm để cất. ``nil`` = đang nằm trong thẻ hoặc hộp đã có đầu riêng.
    @Entry var stageClose: (() -> Void)?
    /// Màn đó nằm trong khung làm việc: giữ lâu ✕ thì sang được thứ khác đang mở.
    @Entry var stageShelf = false
    /// Đang là màn riêng phủ kín iPhone (``Desk.isPlace``) mà app tự vẽ: không thẻ bọc, các ô lọc của màn đi chung hàng công cụ của khối bên trong.
    @Entry var inPlace = false
    @Entry var screenChips: (() -> AnyView)?
}

/// Việc thêm mới của màn, khối bên trong đưa lên viên nút ở góc phải đầu màn.
struct StageAdd: Equatable {
    let owner: UUID
    let label: String
    let run: () -> Void
    static func == (a: Self, b: Self) -> Bool { a.owner == b.owner && a.label == b.label }

    struct Key: PreferenceKey {
        static let defaultValue: StageAdd? = nil
        static func reduce(value: inout StageAdd?, nextValue: () -> StageAdd?) { value = value ?? nextValue() }
    }
}

/// Góc trên bên TRÁI của mọi màn iPhone, một chỗ cho một nút: vừa mở ra thì ✕ (cất cả màn), đã vào sâu hơn thì ‹ (lùi đúng một bước).
/// Góc phải dành cho việc cần làm.
struct LeadButton: View {
    /// Nút chiếm tới đâu theo bề ngang, tính từ mép trái màn: 12 đệm + 40 nút + 8 hở.
    static let reach = 60

    var back: (() -> Void)?
    @Environment(Desk.self) private var desk: Desk?
    @Environment(\.stageClose) private var close
    @Environment(\.stageShelf) private var shelf

    var body: some View {
        if let back { button("chevron.left", "Quay lại", back) } else if shelf, let desk {
            Menu {
                Button("Tải lại", systemImage: "arrow.clockwise") { desk.canvasRev += 1 }
                if desk.canvas.count > 1 {
                    Section("Đã mở") { ForEach(desk.canvas) { c in Button(c.title, systemImage: SymbolMap.name(c.style.symbol)) { desk.activeId = c.id } } }
                }
            } label: { face("xmark") } primaryAction: { close?() }
            .buttonStyle(.plain).menuIndicator(.hidden).accessibilityLabel("Đóng")
        } else { button("xmark", "Đóng") { close?() } }
    }

    private func button(_ symbol: String, _ label: String, _ act: @escaping () -> Void) -> some View {
        Button(action: act) { face(symbol) }.buttonStyle(.plain).accessibilityLabel(label)
    }

    private func face(_ symbol: String) -> some View {
        Image(systemName: symbol).font(.system(size: 17, weight: .medium)).foregroundStyle(Color.primary).frame(width: 40, height: 40).contentShape(Circle())
            #if os(iOS)
            .modifier(PhoneGlass(shape: Circle()))
            #endif
    }
}

struct AppFrameView: View {
    let frame: FrameBlock
    let onChanged: () -> Void
    @Environment(Desk.self) private var desk: Desk?
    @Environment(\.colorScheme) private var scheme
    @Environment(\.openURL) private var openURL
    @Environment(\.stageClose) private var close
    @State private var bridge: FrameBridge?

    var body: some View {
        Group {
            if let bridge { FrameContent(bridge: bridge, api: desk?.api) } else { ProgressView() }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .ignoresSafeArea(.container, edges: close == nil ? [] : .bottom)
        .background((bridge?.edge ?? .surface).ignoresSafeArea())
        .overlay(alignment: .topLeading) {
            if close != nil { LeadButton(back: bridge?.deep == true ? { bridge?.back() } : nil).padding(.leading, 12).padding(.top, 10) }
        }
        .task(id: frame.src) {
            guard let desk else { return }
            let made = FrameBridge(frame: frame, api: desk.api)
            made.onChanged = onChanged
            made.visit = { openURL($0) }
            made.lead = close != nil
            made.dark = scheme == .dark
            bridge = made
            await made.load()
        }
        .onChange(of: scheme) { bridge?.dark = scheme == .dark }
        .onDisappear { bridge?.answer(false) }
    }
}

private struct FrameContent: View {
    @Bindable var bridge: FrameBridge
    let api: API?
    @Environment(Desk.self) private var desk: Desk?

    var body: some View {
        WebSurface(web: bridge.web)
            .overlay { if !bridge.shown, bridge.failed == nil { ProgressView() } }
            .overlay {
                if let why = bridge.failed {
                    LoadError(message: why, at: .now) { Task { await bridge.load() } }.padding(20)
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top).background(Color.surface)
                }
            }
            .alert(bridge.confirming?.title ?? "", isPresented: Binding(get: { bridge.confirming != nil }, set: { if !$0 { bridge.answer(false) } })) {
                Button("Huỷ", role: .cancel) { bridge.answer(false) }
                Button("Đồng ý", role: bridge.confirming?.destructive == true ? .destructive : nil) { bridge.answer(true) }
            } message: { Text(bridge.confirming?.effect ?? "") }
            .sheet(item: $bridge.opening) { req in if let api { OpenSheet(api: api, request: req) } }
            .sheet(item: $bridge.sharing) { s in
                if let api {
                    Group {
                        if s.kind == "core.folder" { FolderShareSheet(api: api, folder: s.document) { bridge.changed = true } }
                        else { DocumentShareSheet(api: api, kind: s.kind, document: s.document, shelfOnly: s.shelf) { bridge.changed = true } }
                    }
                    .onDisappear { bridge.closed(s.id) }
                }
            }
            .sheet(item: $bridge.shelving) { s in
                if let api { KBUploadSheet(api: api) { desk?.show($0); bridge.changed = true }.onDisappear { bridge.closed(s.id) } }
            }
    }
}

#if os(macOS)
private struct WebSurface: NSViewRepresentable {
    let web: WKWebView
    func makeNSView(context: Context) -> WKWebView { web }
    func updateNSView(_ view: WKWebView, context: Context) {}
}
#else
private struct WebSurface: UIViewRepresentable {
    let web: WKWebView
    func makeUIView(context: Context) -> WKWebView { web }
    func updateUIView(_ view: WKWebView, context: Context) {}
}
#endif
