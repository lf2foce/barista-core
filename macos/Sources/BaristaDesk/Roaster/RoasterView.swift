#if ROASTER && os(macOS)
import AppKit
import SwiftUI

/// Một mục trong cuộc trò chuyện Roaster. ``thought`` / ``tool`` / ``plan`` liền nhau gộp thành MỘT khối "quá trình làm" khi vẽ.
struct RoasterItem: Identifiable {
    enum Kind { case user, agent, thought, tool, plan, note, step }
    let id = UUID()
    var kind: Kind
    var text: String
    var toolId = ""
    var status = ""           // pending | in_progress | completed | failed
    var input = ""
    var output = ""
    var plan: [(String, String)] = []   // (việc, trạng thái)
    var tool = ""             // tên công cụ agent gọi (để nhận ra công cụ Barista)
    var chip = ""             // việc Roaster đã làm thêm với kết quả (vd "Đã mở bên phải")
    var started = Date()
    var ended: Date?

    var isWork: Bool { kind == .thought || kind == .tool || kind == .plan }
}

/// Tệp / ảnh đính kèm câu hỏi kế tiếp. Tệp: gửi ĐƯỜNG DẪN (agent tự đọc trên máy, xin phép nếu cần); ảnh dán / kéo vào: gửi nội dung ảnh.
struct RoasterAttachment: Identifiable {
    let id = UUID()
    var name: String
    var url: URL?
    var image: Data?
    var mime = "image/png"

    func block(images: Bool) -> [String: Any]? {
        if let url { return ["type": "resource_link", "uri": url.absoluteString, "name": name] }
        guard images, let image else { return nil }
        return ["type": "image", "data": image.base64EncodedString(), "mimeType": mime]
    }
}

struct RoasterAsk: Identifiable {
    let id = UUID()
    let title: String
    let detail: String
    let options: [(String, String, String)]
    let answer: (String?) -> Void
}

/// Khối vẽ: một mục đơn, hoặc một chuỗi bước làm việc liền nhau.
enum RoasterBlock: Identifiable {
    case single(RoasterItem)
    case work([RoasterItem])
    var id: UUID {
        switch self {
        case .single(let i): i.id
        case .work(let items): items[0].id
        }
    }
}

@MainActor
final class RoasterModel: ObservableObject {
    @Published var items: [RoasterItem] = []
    @Published var kind = AgentKind.all[0]
    @Published var folder: URL = {
        // thư mục riêng cho Roaster, không phải thư mục nhà: agent không kéo theo ghi chú dự án lập trình của người dùng, phiên cũng gom một chỗ
        let dir = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appending(path: "Barista")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }()
    @Published var busy = false
    @Published var booting = false
    @Published var linked = false
    @Published var linking = false
    /// Lời xin phép đang chờ người dùng — HÀNG ĐỢI: agent có thể xin nhiều việc cùng lúc (vd hai lệnh sửa tệp song song); hiện lần lượt từng cái,
    /// cái nào cũng được trả lời. (04/12: chỉ giữ một ⇒ lời xin thứ hai đè lời xin thứ nhất, agent chờ mãi câu trả lời cho cái bị đè.)
    @Published var asks: [RoasterAsk] = []
    /// Agent đang tự làm NGOÀI lượt mình gửi (vd Goose chạy tiếp phần dở khi mở lại phiên): có cập nhật mới trong vài giây gần đây.
    @Published var selfRunning = false
    private var lastActivity = Date.distantPast
    /// Đang làm việc theo bất kỳ cách nào ⇒ hiện nút dừng, chỉ báo "đang làm", câu mới xếp hàng.
    var working: Bool { busy || selfRunning }

    /// Có cập nhật từ agent ngoài lượt của mình ⇒ coi là đang làm; im lặng 10 giây thì coi là xong.
    private func noteActivity() {
        lastActivity = Date()
        guard !busy else { return }
        selfRunning = true
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(10))
            if Date().timeIntervalSince(self.lastActivity) >= 9.5 {
                self.selfRunning = false
                self.closeWork()
                await self.refreshSpend()
                await self.drainQueue()
            }
        }
    }
    var ask: RoasterAsk? { asks.first }

    func request(_ a: RoasterAsk) {
        asks.append(a)
        tick += 1
    }

    /// Trả lời "huỷ" cho MỌI lời xin đang chờ (dừng lượt, tắt agent).
    func cancelAsks() {
        let pending = asks
        asks = []
        pending.forEach { $0.answer(nil) }
    }
    @Published var sessions: [(String, String, String, String)] = []   // (mã, tiêu đề, lần cuối, thư mục)
    @Published var tick = 0   // đổi mỗi lần có nội dung mới ⇒ khung cuộn theo
    @Published var attachments: [RoasterAttachment] = []
    /// Câu hỏi gửi khi agent còn đang làm: hiện ngay trong khung (kèm nhãn chờ), tự gửi khi lượt trước xong — không bao giờ nuốt mất câu hỏi.
    @Published var queued: [(UUID, String, [RoasterAttachment])] = []
    /// Mức dùng ngữ cảnh của phiên do agent báo: (đã dùng, sức chứa, chi phí kèm đơn vị hoặc "").
    @Published var usage: (Int, Int, String)?
    /// Đã tốn bao nhiêu trong phiên này — chữ ngắn cạnh ô nhập ("$0,04" hoặc "46 nghìn token"); rỗng = agent không báo.
    @Published var spend = ""
    /// Chi phí từng phiên trong lịch sử (mã phiên → chữ ngắn) — hiện có số với agent chạy bằng Goose.
    @Published var sessionSpend: [String: String] = [:]
    @Published var spendDetail = ""

    func attach(_ url: URL) {
        guard attachments.count < 10, !attachments.contains(where: { $0.url == url }) else { return }
        attachments.append(RoasterAttachment(name: url.lastPathComponent, url: url))
    }

    func attach(image: NSImage) {
        guard attachments.count < 10, let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
              let png = rep.representation(using: .png, properties: [:]) else { return }
        attachments.append(RoasterAttachment(name: "Ảnh \(attachments.filter { $0.image != nil }.count + 1)", image: png))
    }

    /// Kéo thả vào khung: tệp ⇒ đường dẫn; ảnh không có tệp (kéo từ trình duyệt, ảnh chụp) ⇒ nội dung ảnh.
    func drop(_ providers: [NSItemProvider]) {
        for p in providers {
            if p.canLoadObject(ofClass: URL.self) {
                _ = p.loadObject(ofClass: URL.self) { url, _ in
                    guard let url, url.isFileURL else { return }
                    Task { @MainActor in self.attach(url) }
                }
            } else if p.canLoadObject(ofClass: NSImage.self) {
                _ = p.loadObject(ofClass: NSImage.self) { img, _ in
                    guard let img = img as? NSImage else { return }
                    Task { @MainActor in self.attach(image: img) }
                }
            }
        }
    }

    /// Dán: ảnh trong bộ nhớ tạm (ảnh chụp màn hình) hoặc tệp chép từ Finder. Trả false khi bộ nhớ tạm chỉ có chữ (để ô nhập tự dán).
    func paste() -> Bool {
        let pb = NSPasteboard.general
        if let urls = pb.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL], !urls.isEmpty {
            urls.forEach(attach)
            return true
        }
        if pb.string(forType: .string) == nil, let img = NSImage(pasteboard: pb) { attach(image: img); return true }
        return false
    }
    @Published var modes: [(String, String, String)] = []
    @Published var modeId = ""
    @Published var configs: [ACPConfig] = []   // model, mức suy nghĩ — agent khai, mặc định theo cấu hình của chính agent trên máy
    private var agent: ACPAgent?
    /// Luồng nhiều bước đang chọn (Flows.swift) — nil = một agent như thường. ``crew``: agent của từng bước, chạy lần đầu cần tới.
    @Published var flow: Flow?
    /// Mức tự duyệt khi chạy nhiều agent: ask (hỏi từng việc) · edits (tự đọc + sửa tệp, vẫn hỏi lệnh / mạng / xoá) · all (tự làm hết).
    /// Không nhớ qua lần mở app: luôn bắt đầu ở "ask". Bước "Chỉ đọc" vẫn bị từ chối mọi việc dù mức nào.
    @Published var flowTrust = "ask"
    var crew: [String: ACPAgent] = [:]
    private var starting: Task<Void, Never>?
    private var rawInputs: [String: [String: Any]] = [:]   // tham số thô của lệnh gọi công cụ Barista (theo toolCallId)
    private weak var desk: Desk?

    init() { linked = BaristaLink.saved(base: API.defaultBase) != nil }   // đã nối từ lần mở trước (token ở Keychain)

    var modeName: String { modes.first { $0.0 == modeId }?.1 ?? "" }

    private func syncModes() {
        modes = agent?.modes ?? []
        modeId = agent?.modeId ?? ""
        configs = (agent?.configs ?? []).filter { $0.category == "model" || $0.category == "thought_level" }
    }

    /// Tiền của PHIÊN ĐANG MỞ — gọi mỗi khi đổi phiên / đổi agent / xong một lượt. Agent chạy bằng Goose: tự tính từ token trong sổ phiên của
    /// Goose theo giá của agent (bỏ qua số tiền Goose gửi qua ACP — nó không biết giá model); agent khác: chờ agent tự báo.
    func refreshSpend() async {
        spend = ""; spendDetail = ""
        guard let a = agent, kind.command.contains("goose"), !a.sessionId.isEmpty,
              let s = await Spend.goose(session: a.sessionId, price: kind.price) else { return }
        spend = s.0; spendDetail = s.1
    }

    func priceSessions() async {
        guard kind.command.contains("goose") else { sessionSpend = [:]; return }
        let rows = await Spend.gooseRows(sessions.map(\.0))
        sessionSpend = rows.mapValues { Spend.label($0, price: kind.price).0 }
    }

    func setConfig(_ id: String, _ value: String) async {
        guard let a = agent else { return }
        do {
            try await a.setConfig(id, value)
            if let cat = a.configs.first(where: { $0.id == id })?.category { UserDefaults.standard.set(value, forKey: prefKey(cat)) }   // nhớ cho lần sau
            syncModes()
        } catch { note("Không đổi được: \(error.localizedDescription)") }
    }

    private func prefKey(_ category: String) -> String { "roaster.\(kind.id).\(category)" }

    /// Model + mức suy nghĩ của Roaster TÁCH khỏi cấu hình chung của agent trên máy (đổi model trong VS Code không kéo Roaster theo): dùng lựa chọn
    /// người dùng đã chọn lần trước ở đây; chưa chọn ⇒ mặc định vừa phải (Sonnet, mức vừa) — đủ cho việc văn phòng, đỡ tốn hạn mức.
    private func applyPreferred() async {
        guard let a = agent else { return }
        for (category, fallback) in [("model", "sonnet"), ("thought_level", "medium")] {
            guard let cfg = a.configs.first(where: { $0.category == category }) else { continue }
            let saved = UserDefaults.standard.string(forKey: prefKey(category))
            let want = cfg.choices.first { $0.0 == saved }
                ?? (saved == nil ? cfg.choices.first { $0.0.lowercased().contains(fallback) || $0.1.lowercased().contains(fallback) } : nil)
            if let want, want.0 != cfg.current { try? await a.setConfig(cfg.id, want.0) }
        }
        syncModes()
    }

    func setMode(_ id: String) async {
        guard let a = agent, id != modeId else { return }
        do { try await a.setMode(id); syncModes() } catch { note("Không đổi được chế độ: \(error.localizedDescription)") }
    }

    var running: Bool { agent != nil }
    var canHistory: Bool { agent?.canLoad == true && !sessions.isEmpty }

    var blocks: [RoasterBlock] {
        var out: [RoasterBlock] = []
        var run: [RoasterItem] = []
        for item in items {
            if item.isWork { run.append(item); continue }
            if !run.isEmpty { out.append(.work(run)); run = [] }
            out.append(.single(item))
        }
        if !run.isEmpty { out.append(.work(run)) }
        return out
    }

    func note(_ s: String) {
        items.append(RoasterItem(kind: .note, text: s))
        tick += 1
    }

    /// Nối Barista: người dùng đồng ý trên trình duyệt; agent chạy lại để nhận công cụ Barista.
    func link() async {
        guard !linking else { return }
        linking = true
        defer { linking = false }
        do {
            _ = try await BaristaLink.connect(base: API.defaultBase)
            linked = true
            note("Đã nối Barista. Agent đọc dữ liệu theo quyền của bạn và soạn đề xuất — bạn xác nhận trong Barista thì lệnh mới chạy.")
            if running, !busy { await start() }
        } catch {
            note("Chưa nối được Barista: \(error.localizedDescription)")
        }
    }

    /// Gửi câu hỏi lúc agent còn đang khởi động ⇒ chờ lượt khởi động này xong (phiên chưa mở mà gửi thì agent báo lỗi).
    /// Mở khung ⇒ chạy agent nếu CHƯA chạy. Cờ ``booting`` đặt ngay tại đây (đồng bộ): khung hiện hai lần liền nhau cũng chỉ khởi động một lần.
    func ensureStarted() {
        guard flow == nil, agent == nil, !booting else { return }
        booting = true
        Task { await start() }
    }

    /// Các lần khởi động XẾP HÀNG (lần sau chờ lần trước xong): hai lần chạy chồng nhau thì lần này tắt tiến trình của lần kia (đã gặp 03/12 —
    /// "agent đã dừng (mã 15)" hai lần, không agent nào sống).
    func start() async {
        booting = true
        let previous = starting
        let t = Task {
            await previous?.value
            await self.boot()
        }
        starting = t
        await t.value
        if starting == t { starting = nil; booting = false }   // chỉ lần khởi động CUỐI trong hàng mới tắt cờ
    }

    /// BẤT BIẾN: ``agent === a`` là thẻ của lần khởi động này. Đổi agent / tắt agent / đổi thư mục giữa chừng ⇒ ``agent`` đã khác ⇒ lần này
    /// không ghi gì thêm vào màn hình (kể cả lỗi của tiến trình vừa bị tắt có chủ ý — đã gặp 05/12: lỗi của agent cũ hiện dưới tên agent mới).
    private func boot() async {
        stop()
        spend = ""; spendDetail = ""; usage = nil; sessionSpend = [:]
        let kind = self.kind, folder = self.folder   // chụp lúc bắt đầu: người dùng có thể đổi trong lúc chờ
        let a: ACPAgent
        do { a = try ACPAgent(kind: kind, cwd: folder) } catch { note(startFailure(kind, error)); return }
        agent = a
        func live() -> Bool { agent === a }
        defer {   // lượt này không mở được phiên, hoặc đã bị thay ⇒ dọn agent của CHÍNH nó
            if a.sessionId.isEmpty || !live() { a.stop() }
            if live(), a.sessionId.isEmpty { agent = nil }
        }
        a.onUpdate = { [weak self] u in self?.apply(u) }
        a.onPermission = { [weak self] title, detail, options, answer in
            self?.request(RoasterAsk(title: title, detail: detail, options: options, answer: answer))
            self?.tick += 1
        }
        a.onExit = { [weak self] why in
            guard let self, self.agent === a else { return }   // agent đã bị thay / tắt có chủ ý ⇒ im lặng
            self.agent = nil
            self.busy = false
            self.modes = []
            self.configs = []
            self.note(why)
        }
        do {
            var mcp = await baristaMCP()
            if kind.browser == true, let chrome = AgentStore.playwright { mcp.append(chrome) }
            guard live() else { return }
            do {
                try await a.open(cwd: folder, mcp: mcp)
            } catch let e as ACPError where e.needsLogin {
                guard live() else { return }
                // agent chưa đăng nhập: để agent tự mở trình duyệt đăng nhập (tài khoản của chính người dùng), rồi mở phiên lại
                note("\(kind.name) cần đăng nhập — đang mở trang đăng nhập…")
                if try await a.login() {
                    try await a.newSession()
                } else if let args = a.terminalLoginArgs {
                    loginInTerminal(args)
                    throw ACPError(message: "đăng nhập trong cửa sổ Terminal vừa mở, xong thì gửi lại câu hỏi")
                } else {
                    throw e
                }
            }
            guard live() else { return }
            // luôn khởi động ở chế độ HỎI TỪNG VIỆC, kể cả khi cấu hình agent trên máy để tự duyệt — tự duyệt là lựa chọn của từng phiên
            if a.modes.contains(where: { $0.0 == "default" }), a.modeId != "default" { try? await a.setMode("default") }
            guard live() else { return }
            syncModes()
            await applyPreferred()
            guard live() else { return }
            if linked, !a.mcpHTTP { note("\(kind.name) không nhận máy chủ MCP kiểu http — chưa dùng được công cụ Barista.") }
            let list = await a.sessions()
            guard live() else { return }
            sessions = list
            await priceSessions()
        } catch {
            guard live() else { return }   // bị thay / tắt có chủ ý ⇒ im lặng, cùng luật với onExit
            note(startFailure(kind, error))
        }
    }

    /// Lời báo không chạy được, đúng theo loại agent (agent qua npx cần Node + đăng nhập; agent Goose cần Goose + khoá API / model tại máy).
    private func startFailure(_ k: AgentKind, _ e: Error) -> String {
        let hint: String
        switch k.binary {
        case "npx": hint = "Máy cần có Node (npx) và đã đăng nhập \(k.name)."
        case "goose": hint = k.secretEnv.isEmpty ? "Kiểm tra Goose đã cài và model đang chạy trên máy." : "Kiểm tra Goose đã cài và khoá API của model."
        default: hint = "Kiểm tra lệnh chạy agent “\(k.binary)” có trên máy."
        }
        return "Không chạy được \(k.name): \(e.localizedDescription). \(hint)"
    }

    func stop() {
        cancelAsks()
        queued = []
        agent?.stop()
        agent = nil
        crew.values.forEach { $0.stop() }
        crew = [:]
        busy = false
        modes = []
        configs = []
    }

    /// Agent chỉ đăng nhập được trong cửa sổ dòng lệnh: mở Terminal chạy đúng lệnh agent kèm tham số đăng nhập của nó.
    private func loginInTerminal(_ args: [String]) {
        let cmd = ([kind.command.replacingOccurrences(of: "exec ", with: "")] + args.map { "'" + $0.replacingOccurrences(of: "'", with: "'\\''") + "'" }).joined(separator: " ")
        let script = FileManager.default.temporaryDirectory.appending(path: "roaster-dang-nhap.command")
        try? "#!/bin/zsh -l\n\(cmd)\n".write(to: script, atomically: true, encoding: .utf8)
        try? FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: script.path)
        NSWorkspace.shared.open(script)
    }

    /// Máy chủ MCP của Barista cho agent sắp chạy (token còn hạn, gia hạn nếu cần). Chưa nối / hết hạn ⇒ [].
    func baristaMCP() async -> [[String: Any]] {
        guard linked else { return [] }
        if let grant = await BaristaLink.fresh(base: API.defaultBase) { return [BaristaLink.server(base: API.defaultBase, token: grant.access)] }
        linked = false
        note("Phiên nối Barista đã hết hạn — bấm “Cho xem Barista” để nối lại.")
        return []
    }

    func choose(_ k: AgentKind) {
        guard k != kind || flow != nil else { return }
        stop()
        flow = nil
        kind = k
        items = []
        sessions = []
        spend = ""; usage = nil; sessionSpend = [:]
        Task { await start() }
    }

    func choose(flow f: Flow) {
        stop()
        flow = f
        items = []
        sessions = []
        usage = nil
        spend = ""; sessionSpend = [:]
    }

    func send(_ text: String, desk: Desk? = nil) async {
        if let desk { self.desk = desk }
        var q = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let files = attachments
        if q.isEmpty, !files.isEmpty { q = "Xem giúp \(files.count == 1 ? "tệp" : "các tệp") đính kèm" }
        guard !q.isEmpty else { return }
        attachments = []
        let shown = files.isEmpty ? q : q + "\n📎 " + files.map(\.name).joined(separator: ", ")
        if working {   // agent đang làm (lượt của mình hoặc tự chạy) ⇒ xếp hàng, hiện ngay
            var item = RoasterItem(kind: .user, text: shown)
            item.status = "queued"
            items.append(item)
            queued.append((item.id, q, files))
            tick += 1
            return
        }
        items.append(RoasterItem(kind: .user, text: shown))
        tick += 1
        if !(await run(q, files: files)) { requeue(q, files: files) }
        await drainQueue()
    }

    /// Gửi lần lượt các câu đã xếp hàng khi agent rảnh. Agent từ chối vì đang tự chạy ⇒ để lại hàng chờ, chạy tiếp khi nó im.
    func drainQueue() async {
        while !queued.isEmpty, !working {
            let (id, next, nextFiles) = queued.removeFirst()
            if let i = items.firstIndex(where: { $0.id == id }) { items[i].status = "" }
            if !(await run(next, files: nextFiles)) {
                queued.insert((id, next, nextFiles), at: 0)
                if let i = items.firstIndex(where: { $0.id == id }) { items[i].status = "queued" }
                return
            }
        }
    }

    private func requeue(_ q: String, files: [RoasterAttachment]) {
        guard let last = items.lastIndex(where: { $0.kind == .user && $0.text.hasPrefix(q) }) else { return }
        items[last].status = "queued"
        queued.insert((items[last].id, q, files), at: 0)
    }

    /// Chạy một lượt. Trả false khi agent TỪ CHỐI vì đang có lượt khác chạy (câu hỏi cần xếp hàng lại), true trong mọi trường hợp khác.
    @discardableResult
    private func run(_ q: String, files: [RoasterAttachment]) async -> Bool {
        busy = true
        defer { busy = false; closeWork() }
        if let flow { await run(flow, q, files: files); return true }
        if agent == nil { await start() } else { await starting?.value }
        guard let a = agent, !a.sessionId.isEmpty else { return true }
        do {
            if files.contains(where: { $0.image != nil }), !a.takesImages { note("\(kind.name) không nhận ảnh — chỉ gửi được tệp.") }
            let slash = q.hasPrefix("/") && files.isEmpty   // lệnh của agent (/remote-control, /compact…): không kèm lời dặn, không kèm tệp
            let why = try await a.prompt(q, context: slash ? "" : frame(), attachments: files.compactMap { $0.block(images: a.takesImages) })
            if why == "cancelled" { note("Đã dừng lượt này.") } else if why != "end_turn" { note("Agent dừng: \(why)") }
            sessions = await a.sessions()
            await refreshSpend()
            await priceSessions()
        } catch let e as ACPError where e.message.contains("active run") {
            // agent đang chạy dở một lượt khác (vd tự chạy tiếp khi mở lại phiên) ⇒ không phải lỗi: chờ nó xong rồi gửi
            note("Agent đang làm tiếp phần dở của phiên này — câu của bạn sẽ gửi khi nó xong (hoặc bấm dừng).")
            selfRunning = true
            noteActivity()
            return false
        } catch {
            note("Lỗi: \(error.localizedDescription)")
        }
        return true
    }

    func cancel() {
        cancelAsks()   // giao thức: huỷ lượt ⇒ mọi lời xin phép đang chờ trả "cancelled"
        crew.values.forEach { $0.cancel() }
        agent?.cancel()
        selfRunning = false
    }

    func decide(_ optionId: String?) {
        guard !asks.isEmpty else { return }
        asks.removeFirst().answer(optionId)
    }

    func newSession() async {
        guard !busy else { return }
        items = []
        guard let a = agent else { return }
        usage = nil
        spend = ""
        do { try await a.newSession(); await applyPreferred(); await refreshSpend() } catch { note("Không mở được phiên mới: \(error.localizedDescription)") }
    }

    /// Lời dặn gửi kèm MỖI câu hỏi: agent đang ở trong Barista, dữ liệu công ty chỉ lấy qua công cụ Barista. Thiếu câu này agent tự tìm đường
    /// khác bằng thứ có trên máy (đã gặp 03/12: hỏi "khách nào đến hạn gọi" khi chưa nối ⇒ agent ssh vào máy chủ theo ghi chú lập trình của người dùng).
    func frame() -> String {
        // mở trang cho người dùng XEM ≠ đọc / thao tác trang: xem thì mở trong trình duyệt người dùng ĐANG DÙNG (lệnh `open`), không bật trình duyệt
        // tự động hoá mới (03–04/12: Goose mở cửa sổ Playwright trống khi người dùng chỉ muốn xem trang)
        let web = "Muốn cho người dùng XEM một trang web: mở nó trong trình duyệt họ đang dùng bằng lệnh `open \"<địa chỉ>\"` nếu bạn chạy được lệnh; "
            + "không chạy được lệnh thì đưa đường link để họ tự bấm. Chỉ dùng công cụ điều khiển trình duyệt (chrome / playwright) khi cần ĐỌC nội dung "
            + "hoặc BẤM, GÕ trên trang. "
        // 04/12: agent DeepSeek tự `brew install` pandoc rồi LibreOffice (~700 MB) để soát bản in — cài phần mềm lên máy người dùng phải hỏi trước
        let install = "KHÔNG tự cài, gỡ hay nâng cấp phần mềm trên máy (brew, npm -g, pip, tải ứng dụng…): nếu thiếu công cụ, dừng lại nói người dùng "
            + "cần cài gì, vì sao, nặng bao nhiêu, rồi chờ họ đồng ý; trong lúc chờ làm được phần nào bằng thứ đã có thì làm. "
        let rule = "[Bạn đang chạy trong ứng dụng Barista (phần mềm vận hành doanh nghiệp) trên máy người dùng. " + web + install + "Câu hỏi về dữ liệu công ty — khách, lead, "
            + "giao dịch, công nợ, việc, lịch, báo cáo — CHỈ trả lời bằng công cụ của máy chủ MCP tên “barista” (list_reports → run_report; muốn ghi: "
            + "list_actions → propose_action, người dùng bấm Xác nhận trong Barista). KHÔNG tự tìm dữ liệu đó bằng đường khác: không ssh, không truy vấn "
            + "cơ sở dữ liệu, không đọc mã nguồn hay ghi chú trên máy để đoán. "
        if !linked {
            return rule + "Hiện CHƯA có công cụ barista: nếu câu hỏi cần dữ liệu công ty, đừng làm gì khác — nói người dùng bấm nút “Cho xem Barista” ở đầu khung rồi hỏi lại.]"
        }
        return rule + "Số liệu lấy nguyên từ kết quả công cụ, không tự tính lại.]" + context()
    }

    /// Người dùng đang xem gì trong Barista — để "khách này", "bảng này" có nghĩa. Chỉ tên màn + tham số, không gửi dữ liệu.
    private func context() -> String {
        guard let desk, let active = desk.active else { return "" }
        switch active {
        case .screen(let s): return "[Ngữ cảnh Barista: người dùng đang mở màn “\(s.title)” — báo cáo `\(s.query)`. Cần số liệu thì gọi run_report.]"
        case .card(let c):
            let input = (c.input.flatMap { try? JSONEncoder().encode($0) }).flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
            return "[Ngữ cảnh Barista: người dùng đang mở thẻ “\(c.title)”" + (c.query.map { " — báo cáo `\($0)`, tham số \(input)" } ?? "") + ".]"
        }
    }

    /// Công cụ Barista chạy xong ⇒ vẽ bằng thẻ thật của Barista ở khung bên phải (số liệu lấy thẳng từ máy chủ, không qua chữ agent viết):
    /// ``run_report`` mở đúng báo cáo đó; ``propose_action`` mở thẻ đề xuất có nút Xác nhận.
    private func mirror(_ i: Int) {
        guard let desk, items[i].tool.contains("barista"), let raw = rawInputs[items[i].toolId] else { return }
        let id = items[i].id
        func chip(_ s: String) { if let j = items.firstIndex(where: { $0.id == id }) { items[j].chip = s } }
        if items[i].tool.contains("run_report"), let name = raw["name"] as? String {
            let input = raw["input"] as? [String: Any] ?? [:]
            let cardId = "roaster-\(items[i].toolId)"
            Task {
                var card: [String: Any] = ["id": cardId, "kind": "page", "query": name, "input": input]
                if let spec = desk.screen(for: name) {
                    card["title"] = spec.title   // trùng một màn ⇒ khung bên phải tự chạy lại với bộ lọc, thao tác, xuất Excel của màn đó
                } else {
                    // báo cáo không có màn riêng ⇒ chạy lại một lần BẰNG QUYỀN NGƯỜI DÙNG trong app, gắn kết quả vào thẻ
                    guard let page = try? await desk.api.queryJSON(name, input) else { return }
                    card["page"] = page
                    card["title"] = page["title"] as? String ?? name
                }
                guard let d = try? JSONSerialization.data(withJSONObject: card), let c = try? JSONDecoder().decode(ChatCard.self, from: d) else { return }
                desk.open(.card(c))
                chip("Đã mở bên phải")
            }
        } else if items[i].tool.contains("propose_action") {
            let proposalId = (items[i].output.data(using: .utf8).flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any])?["id"] as? String
            Task {
                await desk.reloadMorning()
                guard let card = desk.morning.first(where: { $0.id == proposalId }) ?? desk.morning.first else { return }
                desk.open(.card(card), show: true)
                chip("Đề xuất chờ bạn xác nhận — bên phải")
            }
        }
    }

    var sessionId: String { agent?.sessionId ?? "" }

    func openSession(_ id: String, folder dir: String) async {
        guard !busy, let a = agent else { return }
        items = []
        usage = nil
        spend = ""
        busy = true
        defer { busy = false; closeWork() }
        do {
            try await a.load(id, cwd: dir)
            folder = URL(fileURLWithPath: dir)
            syncModes()
            await refreshSpend()
        } catch { note("Không mở lại được phiên: \(error.localizedDescription)") }
    }

    /// Phiên của thư mục đang chọn trước, rồi tới các thư mục khác; mới nhất lên đầu.
    var sessionGroups: [(String, [(String, String, String, String)])] {
        let sorted = sessions.sorted { $0.2 > $1.2 }
        let here = sorted.filter { $0.3 == folder.path }
        var out: [(String, [(String, String, String, String)])] = here.isEmpty ? [] : [("Thư mục này · \(folder.lastPathComponent)", Array(here.prefix(15)))]
        for dir in Set(sorted.map(\.3)).subtracting([folder.path]).sorted() {
            out.append((URL(fileURLWithPath: dir).lastPathComponent, Array(sorted.filter { $0.3 == dir }.prefix(8))))
        }
        return out
    }

    func closeWork() {
        let now = Date()
        for i in items.indices where items[i].isWork && items[i].ended == nil {
            items[i].ended = now
            if items[i].kind == .tool, items[i].status == "pending" || items[i].status == "in_progress" { items[i].status = "cancelled" }
        }
    }

    func apply(_ u: [String: Any]) {
        // chỉ VIỆC THẬT (viết, nghĩ, gọi công cụ, kế hoạch) mới tính là agent đang làm — thông báo lúc mở phiên (danh sách lệnh, model, mức dùng
        // ngữ cảnh) không tính (04/12: vừa mở app đã hiện "đang làm…" + nút dừng dù chưa ai hỏi gì)
        if ["agent_message_chunk", "agent_thought_chunk", "tool_call", "tool_call_update", "plan"].contains(u["sessionUpdate"] as? String ?? "") {
            noteActivity()
        }
        let text = (u["content"] as? [String: Any])?["text"] as? String ?? ""
        switch u["sessionUpdate"] as? String {
        case "user_message_chunk":   // phát lại lịch sử khi mở phiên cũ
            // agent phát lại NGUYÊN VĂN mọi khối đã nhận: bỏ khối lời dặn ẩn của Roaster, đổi dấu nội bộ của agent thành ghi chú
            if text.hasPrefix("[Bạn đang chạy trong ứng dụng Barista") || text.hasPrefix("[Ngữ cảnh Barista:") { return }
            if text.hasPrefix("[Request interrupted") { note("Bạn đã dừng lượt này."); return }
            append(.user, text)
        case "agent_message_chunk": append(.agent, text)
        case "agent_thought_chunk": append(.thought, text)
        case "tool_call":
            endOpenThought()
            var item = RoasterItem(kind: .tool, text: u["title"] as? String ?? "công cụ", toolId: u["toolCallId"] as? String ?? "",
                                   status: u["status"] as? String ?? "pending")
            item.input = ACPText.input(u["rawInput"])
            item.output = ACPText.output(content: u["content"], raw: u["rawOutput"])
            item.tool = ACPText.toolName(u)
            if let raw = u["rawInput"] as? [String: Any] { rawInputs[item.toolId] = raw }
            items.append(item)
        case "tool_call_update":
            guard let i = items.lastIndex(where: { $0.kind == .tool && $0.toolId == u["toolCallId"] as? String }) else { return }
            if let t = u["title"] as? String { items[i].text = t }
            if items[i].tool.isEmpty || u["name"] != nil || u["_meta"] != nil { items[i].tool += " " + ACPText.toolName(u) }
            if let raw = u["rawInput"] as? [String: Any] { rawInputs[items[i].toolId] = raw }
            var finished = false
            if let s = u["status"] as? String {
                finished = s == "completed" && items[i].status != "completed"
                items[i].status = s
                if s == "completed" || s == "failed" { items[i].ended = Date() }
            }
            defer { if finished { mirror(i) } }
            if u["rawInput"] != nil, case let s = ACPText.input(u["rawInput"]), !s.isEmpty { items[i].input = s }
            if u["content"] != nil || u["rawOutput"] != nil, case let s = ACPText.output(content: u["content"], raw: u["rawOutput"]), !s.isEmpty {
                items[i].output = s
            }
        case "usage_update":
            let cost = (u["cost"] as? [String: Any]).flatMap { c in (c["amount"] as? Double).map { String(format: "%.2f ", $0) + (c["currency"] as? String ?? "") } } ?? ""
            if let used = u["used"] as? Int, let size = u["size"] as? Int, size > 0 { usage = (used, size, cost) }
            if !kind.command.contains("goose"), let c = u["cost"] as? [String: Any], let amount = c["amount"] as? Double {
                spend = Spend.money(amount, c["currency"] as? String ?? "USD")
                spendDetail = "Chi phí phiên này do agent báo (tính theo giá API của model). Dùng gói thuê bao (Claude Pro / Max…) thì đây là chi phí quy đổi, không phải tiền bị trừ thêm."
            }
            return
        case "config_option_update":
            agent?.noteConfigs(u["configOptions"]); syncModes()
            return
        case "current_mode_update":
            if let id = u["currentModeId"] as? String { agent?.noteMode(id); syncModes() }
            return
        case "plan":
            let entries = (u["entries"] as? [[String: Any]] ?? []).map { ($0["content"] as? String ?? "", $0["status"] as? String ?? "pending") }
            if let i = items.lastIndex(where: { $0.kind == .plan }), items[i...].allSatisfy(\.isWork) {
                items[i].plan = entries   // kế hoạch của lượt đang chạy: thay cả danh sách
            } else {
                var item = RoasterItem(kind: .plan, text: "Kế hoạch")
                item.plan = entries
                items.append(item)
            }
        default: return
        }
        tick += 1
    }

    private func endOpenThought() {
        if let last = items.indices.last, items[last].kind == .thought, items[last].ended == nil { items[last].ended = Date() }
    }

    private func append(_ kind: RoasterItem.Kind, _ text: String) {
        guard !text.isEmpty else { return }
        if let last = items.indices.last, items[last].kind == kind, kind != .thought || items[last].ended == nil {
            items[last].text += text
        } else {
            endOpenThought()
            items.append(RoasterItem(kind: kind, text: text))
        }
    }
}

/// Công tắc "trợ lý chạy ở đâu" + model sống suốt phiên app (chuyển mục khác rồi quay lại vẫn còn cuộc trò chuyện, agent vẫn chạy).
@MainActor
final class RoasterGate: ObservableObject {
    static let shared = RoasterGate()
    @Published var local = UserDefaults.standard.bool(forKey: "roasterLocal") {
        didSet { UserDefaults.standard.set(local, forKey: "roasterLocal") }
    }
    let model = RoasterModel()
    init() { AgentCheck.warm() }
}

/// Bọc cột Trợ lý: bật "Tại máy" ⇒ cột thành khung Roaster, tắt ⇒ trợ lý của Barista như cũ.
struct RoasterHost<Content: View>: View {
    @ObservedObject private var gate = RoasterGate.shared
    @ViewBuilder let content: Content

    var body: some View {
        if gate.local { RoasterColumn() } else { content }
    }
}

/// Hai lựa chọn ngay dưới đầu cột Trợ lý — cùng chỗ ở cả hai chế độ.
struct AgentModeSwitch: View {
    @ObservedObject private var gate = RoasterGate.shared

    var body: some View {
        Picker("", selection: $gate.local) {
            Text("Barista").tag(false)
            Text("Tại máy").tag(true)
        }
        .pickerStyle(.segmented).labelsHidden().controlSize(.small)
        .frame(width: 180)
        .onChange(of: gate.local) { _, on in
            if on, !gate.model.linked, !gate.model.linking { Task { await gate.model.link() } }   // agent tại máy mà không thấy Barista thì trả lời sai chỗ
        }
        .help("Barista: trợ lý chạy trên máy chủ, dùng được ở mọi thiết bị. Tại máy: agent cài trên máy này (Claude Code, Codex) — đụng được tệp, lệnh, trình duyệt.")
        .frame(maxWidth: .infinity)
        .padding(.bottom, 8)
    }
}

struct RoasterColumn: View {
    @ObservedObject private var model = RoasterGate.shared.model
    @Environment(Desk.self) private var desk
    @State private var editing: AgentKind?
    @State private var studio = false
    @State private var addingAPI: String?
    @State private var showSessions = false
    @State private var atBottom = true
    @State private var showUsage = false
    @State private var dropping = false
    @FocusState private var focused: Bool
    private var draft: String { desk.draft }

    var body: some View {
        VStack(spacing: 0) {
            header
            AgentModeSwitch()
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        if model.items.isEmpty { intro }
                        ForEach(model.blocks) { block in
                            switch block {
                            case .single(let item): RoasterRow(item: item)
                            case .work(let steps): WorkGroup(steps: steps, live: model.working && steps.last?.id == model.items.last?.id)
                            }
                        }
                        if model.working, model.items.last?.kind != .agent, model.ask == nil {
                            HStack(spacing: 8) {
                                TypingDots()
                                Text(model.booting ? "Đang khởi động \(model.kind.name)…" : "Đang làm…").font(.t12).foregroundStyle(WA.meta)
                            }
                        }
                        Color.clear.frame(height: 1).id("end")
                    }
                    .padding(.horizontal, 16).padding(.vertical, 12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                // chỉ bám theo đáy khi người dùng ĐANG ở đáy: kéo lên đọc thì để yên, kéo xuống lại đáy thì bám tiếp
                .onScrollGeometryChange(for: Bool.self) { g in
                    g.contentOffset.y + g.containerSize.height >= g.contentSize.height - 60
                } action: { _, bottom in atBottom = bottom }
                .onChange(of: model.tick) { if atBottom { proxy.scrollTo("end", anchor: .bottom) } }
                .onChange(of: model.items.count) { old, new in
                    // câu hỏi MỚI của chính người dùng ⇒ luôn về đáy để thấy câu trả lời
                    if new > old, model.items.last?.kind == .user { atBottom = true; proxy.scrollTo("end", anchor: .bottom) }
                }
            }
            if let ask = model.ask { PermissionCard(ask: ask) { model.decide($0) } }
            composer
        }
        .background(WA.wall)
        .overlay {
            if dropping {
                RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Color.accent, style: StrokeStyle(lineWidth: 2, dash: [6]))
                    .background(Color.accent.opacity(0.06)).padding(8).allowsHitTesting(false)
            }
        }
        .onDrop(of: [.fileURL, .image], isTargeted: $dropping) { providers in model.drop(providers); return true }
        .onPasteCommand(of: [.fileURL, .image, .png, .tiff]) { _ in _ = model.paste() }
        .sheet(item: $editing) { AgentEditor(agent: $0) { model.objectWillChange.send() } }
        .sheet(isPresented: Binding(get: { addingAPI != nil }, set: { if !$0 { addingAPI = nil } })) {
            APIModelEditor(provider: addingAPI ?? "custom_deepseek") { k in AgentCheck.warm(); model.choose(k) }
        }
        .sheet(isPresented: $studio) { FlowStudio(current: model.flow) { model.choose(flow: $0) } }
        .onAppear {
            focused = true
            // khởi động agent ngay khi mở khung (không chờ câu hỏi đầu): bộ chọn model / mức suy nghĩ / chế độ quyền hiện sẵn, câu đầu không phải chờ
            model.ensureStarted()
        }
        .onChange(of: desk.focusChat) { focused = true }
    }

    private var header: some View {
        HStack(spacing: 12) {
            ZStack {
                Circle().fill(LinearGradient(colors: [Color.orange, Color.red.opacity(0.85)], startPoint: .top, endPoint: .bottom))
                Image(systemName: "flame.fill").font(.system(size: 18, weight: .semibold)).foregroundStyle(.white)
            }
            .frame(width: 40, height: 40)
            VStack(alignment: .leading, spacing: 1) {
                Menu {
                    Section("Agent trên máy này") {
                        ForEach(AgentKind.builtin) { k in
                            if AgentCheck.available(k) {
                                Button { model.choose(k) } label: { if model.flow == nil, k == model.kind { Label(k.name, systemImage: "checkmark") } else { Text(k.name) } }
                            } else {
                                Button("\(k.name) — chưa cài trên máy") {}.disabled(true)
                            }
                        }
                    }
                    Section("Nhiều agent") {
                        if let f = model.flow { Label("Luồng: \(f.name)", systemImage: "checkmark") }
                        Button("Luồng tuỳ chỉnh…") { studio = true }
                    }
                    if !AgentStore.custom.isEmpty {
                        Section("Agent bạn tự thêm") {
                            ForEach(AgentStore.custom) { k in
                                Button { model.choose(k) } label: { if model.flow == nil, k == model.kind { Label(k.name, systemImage: "checkmark") } else { Text(k.name) } }
                            }
                        }
                    }
                    Menu("Thêm model / agent…") {
                        Button("Model bằng khoá API (DeepSeek, Gemini, OpenAI)…") { addingAPI = "custom_deepseek" }
                        Button("AI chạy tại máy (Ollama)…") { addingAPI = "ollama" }
                        Button("Agent khác (nói chuẩn ACP)…") { editing = AgentKind(id: UUID().uuidString, name: "", command: "exec ") }
                        if !AgentStore.custom.isEmpty {
                            Divider()
                            ForEach(AgentStore.custom) { k in Button("Sửa “\(k.name)”…") { editing = k } }
                            Button("Mở tệp cấu hình (JSON) trong Finder") { NSWorkspace.shared.activateFileViewerSelecting([AgentStore.file]) }
                        }
                    }
                    Section("Thư mục làm việc") {
                        Button("\(model.folder.path) — đổi…") { pickFolder() }.disabled(model.busy)
                    }
                    if model.running { Button("Tắt agent") { model.stop() } }
                } label: {
                    HStack(spacing: 4) {
                        Text(model.flow?.name ?? model.kind.name).font(.t16).foregroundStyle(.primary).lineLimit(1).truncationMode(.tail)
                        Image(systemName: "chevron.down").font(.system(size: 10, weight: .semibold)).foregroundStyle(.secondary)
                    }
                }
                .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden)   // tên dài (tên luồng) ⇒ cắt bằng "…", không đẩy vỡ các nút bên phải
                HStack(spacing: 5) {
                    Circle().fill(model.running || model.flow != nil ? Color.ok : Color.secondary.opacity(0.5)).frame(width: 7, height: 7)
                    Text(status).font(.t12).foregroundStyle(WA.meta).lineLimit(1).truncationMode(.middle)
                }
            }
            Spacer(minLength: 8)
            HeaderPill {
                if model.flow == nil, model.kind.id == "claude" {
                    HeaderIcon(symbol: "antenna.radiowaves.left.and.right",
                               help: "Điều khiển từ xa: lấy đường link để tiếp tục PHIÊN NÀY trên web / điện thoại (claude.ai) khi máy này còn mở") {
                        Task { await model.send("/remote-control", desk: desk) }
                    }
                }
                HeaderIcon(symbol: "square.and.pencil", help: "Phiên mới") { Task { await model.newSession() } }
                HeaderIcon(symbol: "clock.arrow.circlepath", help: "Phiên trước") { showSessions.toggle() }
                    .popover(isPresented: $showSessions, arrowEdge: .bottom) {
                        SessionList(model: model) { showSessions = false }
                    }
            }
        }
        .padding(.horizontal, 14)
        .padding(.top, titlebarInset)
        .padding(.bottom, 10)
    }

    private var status: String {
        if model.booting { return "đang khởi động…" }
        if model.working { return "đang làm…" }
        if let f = model.flow { return "luồng \(f.steps.count) bước · " + model.folder.lastPathComponent }
        return (model.running ? "sẵn sàng · " : "chưa chạy · ") + model.folder.lastPathComponent
    }

    private var intro: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Agent chạy ngay trên máy này").font(.t20)
            Text("Làm được việc cần tới máy: đọc và sửa tệp trong thư mục đã chọn, chạy lệnh, mở trình duyệt. Việc nào đụng tới máy đều hỏi bạn trước.")
                .font(.t14).foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 6) {
                ForEach(["Tóm tắt các tệp Excel trong thư mục này", "Mở trình duyệt, tra giá vàng hôm nay",
                         "Công nợ quá hạn của công ty là bao nhiêu? (cần Nối Barista)"], id: \.self) { s in
                    Button { desk.draft = s; focused = true } label: {
                        Text(s).font(.t14).foregroundStyle(.primary).padding(.horizontal, 12).padding(.vertical, 8)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.surface))
                            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Color.hairline))
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .padding(.top, 24)
    }

    private var composer: some View {
        @Bindable var desk = desk
        // hai hàng như Claude Code: ô nhập chiếm trọn chiều ngang; hàng dưới là model · mức suy nghĩ · chế độ quyền · gửi
        return VStack(alignment: .leading, spacing: 2) {
            if !model.attachments.isEmpty {
                FlowRow(spacing: 6) {
                    ForEach(model.attachments) { a in
                        HStack(spacing: 4) {
                            Image(systemName: a.image != nil ? "photo" : "doc").font(.system(size: 10))
                            Text(a.name).font(.t12).lineLimit(1).truncationMode(.middle).frame(maxWidth: 160)
                            Button { model.attachments.removeAll { $0.id == a.id } } label: { Image(systemName: "xmark").font(.system(size: 8, weight: .bold)) }
                                .buttonStyle(.plain)
                        }
                        .padding(.horizontal, 8).padding(.vertical, 4)
                        .background(Capsule().fill(Color.surface2))
                    }
                }
                .padding(.top, 8)
            }
            TextField(model.flow == nil ? "Nhờ \(model.kind.name) làm gì đó…" : "Giao việc cho luồng “\(model.flow?.name ?? "")”…", text: $desk.draft, axis: .vertical)
                .textFieldStyle(.plain).font(.t14).lineLimit(1...8).focused($focused)
                .onSubmit(send)
                .padding(.top, 8).padding(.trailing, 8)
          HStack(alignment: .center, spacing: 2) {
            Button { pickFiles() } label: {
                Image(systemName: "plus").font(.system(size: 12, weight: .semibold)).foregroundStyle(.secondary).frame(width: 28, height: 28)
            }
            .buttonStyle(.plain).help("Đính kèm tệp hoặc ảnh — cũng kéo thả vào khung, hoặc dán (⌘V)")
            ForEach(model.configs) { cfg in
                Menu {
                    Section(cfg.name) {
                        ForEach(cfg.choices, id: \.0) { c in
                            Button { Task { await model.setConfig(cfg.id, c.0) } } label: {
                                if c.0 == cfg.current { Label(c.1, systemImage: "checkmark") } else { Text(c.1) }
                            }
                        }
                    }
                } label: {
                    Text(cfg.currentName).font(.t12m).foregroundStyle(.secondary).lineLimit(1).truncationMode(.tail)
                        .padding(.horizontal, 6).frame(maxWidth: cfg.category == "model" ? 130 : 70).frame(height: 28)
                }
                .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden)
                .layoutPriority(-1)   // hàng chật thì các nút này co lại trước, ô nhập và nút gửi giữ nguyên
                .help("\(cfg.name): \(cfg.currentName)")
            }
            if model.flow != nil {
                let levels = [("ask", "Hỏi từng việc", "Mỗi việc đụng tới máy đều hỏi bạn"),
                              ("edits", "Tự đọc và sửa tệp", "Vẫn hỏi khi chạy lệnh, truy cập mạng, xoá"),
                              ("all", "Tự làm hết", "Không hỏi gì — chỉ dùng cho việc bạn đã tin")]
                Menu {
                    Section("Các agent trong luồng được tự làm tới đâu") {
                        ForEach(levels, id: \.0) { l in
                            Button { model.flowTrust = l.0 } label: {
                                if l.0 == model.flowTrust { Label(l.1, systemImage: "checkmark") } else { Text(l.1) }
                                Text(l.2)
                            }
                        }
                    }
                } label: {
                    Label(levels.first { $0.0 == model.flowTrust }?.1 ?? "", systemImage: model.flowTrust == "all" ? "bolt.fill" : "hand.raised")
                        .font(.t12m).foregroundStyle(model.flowTrust == "all" ? Color.warn : .secondary).lineLimit(1)
                        .padding(.horizontal, 8).frame(height: 28)
                }
                .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
                .help("Bước đánh dấu “Chỉ đọc” vẫn không được sửa gì, dù chọn mức nào.")
            }
            if !model.modes.isEmpty {
                Menu {
                    Section("Agent được tự làm tới đâu") {
                        ForEach(model.modes, id: \.0) { m in
                            Button { Task { await model.setMode(m.0) } } label: {
                                if m.0 == model.modeId { Label(m.1, systemImage: "checkmark") } else { Text(m.1) }
                                if !m.2.isEmpty { Text(m.2) }
                            }
                        }
                    }
                } label: {
                    Image(systemName: "hand.raised").font(.system(size: 13)).foregroundStyle(.secondary).frame(width: 28, height: 28)
                }
                .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
                .help("Chế độ quyền: \(model.modeName.replacingOccurrences(of: "_", with: " ")) — bấm để đổi (hỏi từng việc, tự sửa tệp, chỉ lập kế hoạch…)")
            }
            // nối Barista nằm cạnh ô nhập: đã nối ⇒ viên nhỏ màu xanh; chưa nối ⇒ viên cam mời bấm (agent chưa thấy dữ liệu công ty)
            Button { Task { await model.link() } } label: {
                Label(model.linked ? "Barista" : model.linking ? "Chờ đồng ý…" : "Cho xem Barista",
                      systemImage: model.linked ? "checkmark.circle.fill" : "link")
                    .labelStyle(LinkChipStyle(iconOnly: model.linked))
                    .font(.t12m).lineLimit(1).fixedSize()
                    .foregroundStyle(model.linked ? Color.ok : Color.warn)
                    .padding(.horizontal, 8).frame(height: 24)
                    .background(Capsule().fill((model.linked ? Color.ok : Color.warn).opacity(0.12)))
            }
            .buttonStyle(.plain).disabled(model.linked || model.linking)
            .help(model.linked ? "Agent xem được dữ liệu Barista đúng quyền của bạn và soạn được đề xuất. Ghi thật vẫn cần bạn bấm Xác nhận."
                  : "Chưa bật: agent chỉ thấy máy này, không biết dữ liệu Barista. Bấm để cấp quyền XEM dữ liệu đúng quyền của bạn và SOẠN đề xuất (đồng ý trên trình duyệt).")
            Spacer(minLength: 4)
            // MỘT viên "phiên này": tiền + mức đầy ngữ cảnh; bấm mở chi tiết + việc làm được (nén, phiên mới). Cách nút gửi / dừng một khoảng.
            if !model.spend.isEmpty {
                Button { showUsage.toggle() } label: {
                    HStack(spacing: 5) {
                        if !model.spend.isEmpty { Text(model.spend).monospacedDigit() }
                    }
                    .font(.t12).foregroundStyle(WA.meta).lineLimit(1).fixedSize()
                    .padding(.horizontal, 8).frame(height: 24)
                    .background(Capsule().fill(Color.primary.opacity(0.06)))
                }
                .buttonStyle(.plain).padding(.trailing, 8)
                .help("Phiên này tốn bao nhiêu — bấm để xem chi tiết")
                .popover(isPresented: $showUsage, arrowEdge: .top) { UsagePanel(model: model) { showUsage = false } }
            }
            if model.working {
                Button(action: { model.cancel() }) {
                    Image(systemName: "stop.fill").font(.system(size: 11, weight: .bold)).foregroundStyle(.white)
                        .frame(width: 28, height: 28).background(Circle().fill(Color.primary.opacity(0.75)))
                }
                .buttonStyle(.plain).help("Dừng lượt này")
            } else {
                let empty = draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && model.attachments.isEmpty
                Button(action: send) {
                    Image(systemName: "arrow.up").font(.system(size: 13, weight: .bold)).foregroundStyle(.white)
                        .frame(width: 28, height: 28).background(Circle().fill(empty ? Color.secondary.opacity(0.4) : Color.accent))
                }
                .buttonStyle(.plain).disabled(empty).help("Gửi (⏎)")
            }
          }
          .padding(.leading, -6)
        }
        .padding(.leading, 14).padding(.trailing, 6).padding(.vertical, 4)
        .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(WA.field))
        .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(Color.primary.opacity(0.12)))
        .padding(.horizontal, 12).padding(.vertical, 10)
    }

    private func send() {
        let q = draft
        desk.draft = ""
        Task { await model.send(q, desk: desk) }
    }

    private func pickFiles() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = true
        panel.prompt = "Đính kèm"
        if panel.runModal() == .OK { panel.urls.forEach(model.attach) }
    }

    private func pickFolder() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.directoryURL = model.folder
        panel.prompt = "Chọn"
        if panel.runModal() == .OK, let url = panel.url, url != model.folder {
            model.stop()
            model.folder = url
            model.items = []
            model.sessions = []
        }
    }
}

private struct RoasterRow: View {
    let item: RoasterItem

    var body: some View {
        switch item.kind {
        case .user:
            HStack(alignment: .bottom, spacing: 6) {
                Spacer(minLength: 48)
                if item.status == "queued" {
                    Label("chờ lượt trước xong", systemImage: "clock").font(.t12).foregroundStyle(WA.meta).labelStyle(.titleAndIcon)
                }
                // dựng định dạng trong dòng (đậm, nghiêng, mã) cho câu hỏi dán từ nơi khác; giữ nguyên xuống dòng
                Text((try? AttributedString(markdown: item.text, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))) ?? AttributedString(item.text))
                    .font(.t14).foregroundStyle(.white).tint(.white).textSelection(.enabled)
                    .padding(.horizontal, 12).padding(.vertical, 8)
                    .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(WA.outgoing))
            }
        case .agent:
            VStack(alignment: .leading, spacing: 8) {
                MarkdownText(text: item.text).frame(maxWidth: .infinity, alignment: .leading)
                ImageStrip(text: item.text)
            }
        case .step:
            HStack(spacing: 8) {
                Rectangle().fill(Color.hairline).frame(height: 1)
                Text(item.text).font(.t12m).foregroundStyle(.secondary).fixedSize()
                Rectangle().fill(Color.hairline).frame(height: 1)
            }
            .padding(.top, 6)
        case .note:
            Label(item.text, systemImage: "info.circle").font(.t12).foregroundStyle(WA.meta).textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        default:
            EmptyView()
        }
    }
}

/// Chi phí của phiên. Claude Code báo tiền qua ACP; Goose không báo qua ACP nhưng tự ghi token + tiền của từng phiên vào sổ phiên của nó
/// (~/.local/share/goose/sessions/sessions.db) — đọc CHỈ ĐỌC sau mỗi lượt. Goose không biết giá model (vd DeepSeek) thì chỉ có số token.
enum Spend {
    static func money(_ amount: Double, _ currency: String) -> String {
        let f = NumberFormatter()
        f.numberStyle = .currency
        f.currencyCode = currency
        f.locale = Locale(identifier: "vi_VN")
        f.maximumFractionDigits = amount < 1 ? 3 : 2
        return f.string(from: NSNumber(value: amount)) ?? String(format: "%.3f %@", amount, currency)
    }

    static func tokens(_ n: Int) -> String {
        n >= 1_000_000 ? String(format: "%.1f tr", Double(n) / 1_000_000).replacingOccurrences(of: ".", with: ",")
            : n >= 1_000 ? "\(n / 1_000) nghìn" : "\(n)"
    }

    /// Token của các phiên Goose: mã phiên → (vào, ra, vào có đệm, tiền Goose tự tính hoặc -1). Đọc CHỈ ĐỌC sổ phiên của Goose.
    static func gooseRows(_ ids: [String]) async -> [String: (Int, Int, Int, Double)] {
        let db = FileManager.default.homeDirectoryForCurrentUser.appending(path: ".local/share/goose/sessions/sessions.db").path
        let safe = ids.filter { !$0.isEmpty && $0.allSatisfy { $0.isLetter || $0.isNumber || $0 == "_" || $0 == "-" } }
        guard !safe.isEmpty, FileManager.default.fileExists(atPath: db) else { return [:] }
        let list = safe.map { "'\($0)'" }.joined(separator: ",")
        let text: String = await Task.detached {
            let p = Process(), out = Pipe()
            p.executableURL = URL(fileURLWithPath: "/usr/bin/sqlite3")
            p.arguments = ["-readonly", "-separator", "|", db,
                           "SELECT id, coalesce(accumulated_input_tokens,0), coalesce(accumulated_output_tokens,0), coalesce(accumulated_cache_read_tokens,0), coalesce(accumulated_cost,-1) FROM sessions WHERE id IN (\(list))"]
            p.standardOutput = out
            p.standardError = FileHandle.nullDevice
            guard (try? p.run()) != nil else { return "" }
            let d = out.fileHandleForReading.readDataToEndOfFile()
            p.waitUntilExit()
            return String(data: d, encoding: .utf8) ?? ""
        }.value
        var rows: [String: (Int, Int, Int, Double)] = [:]
        for line in text.split(separator: "\n") {
            let f = line.split(separator: "|").map(String.init)
            if f.count == 5, let i = Int(f[1]), let o = Int(f[2]), let c = Int(f[3]), let cost = Double(f[4]) { rows[f[0]] = (i, o, c, cost) }
        }
        return rows
    }

    /// (chữ ngắn, giải thích) cho một phiên: tiền theo giá của agent nếu có, không thì tiền Goose tự tính, không thì số token.
    static func label(_ r: (Int, Int, Int, Double), price: [Double]?) -> (String, String) {
        let (inp, out, cached, gooseCost) = r
        let detail = "Phiên này: \(tokens(inp)) token vào (trong đó \(tokens(cached)) lấy từ bộ nhớ đệm, rẻ hơn), \(tokens(out)) token ra."
        if let p = price, p.count == 3 {
            let usd = (Double(max(inp - cached, 0)) * p[0] + Double(cached) * p[1] + Double(out) * p[2]) / 1_000_000
            return (money(usd, "USD"), detail + String(format: " Ước tính theo giá bạn đặt: %.3f / %.3f / %.3f USD mỗi triệu token (vào / vào có đệm / ra). Giờ thấp điểm có thể rẻ hơn.", p[0], p[1], p[2]))
        }
        if gooseCost >= 0 { return (money(gooseCost, "USD"), detail + " Chi phí do Goose tính.") }
        return ("\(tokens(inp + out)) token", detail + " Chưa có giá model — đặt giá trong “Sửa agent” để ra tiền.")
    }

    static func goose(session: String, price: [Double]?) async -> (String, String)? {
        guard let r = await gooseRows([session])[session] else { return nil }
        return label(r, price: price)
    }
}

/// Chi tiết "phiên này": tiền và cách tính; ngữ cảnh chỉ là một dòng thông tin (agent tự nén khi gần đầy).
private struct UsagePanel: View {
    @ObservedObject var model: RoasterModel
    let close: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Phiên này").font(.t16)
            if !model.spend.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text("Chi phí").font(.t14m)
                        Spacer()
                        Text(model.spend).font(.t14m).monospacedDigit()
                    }
                    if !model.spendDetail.isEmpty {
                        Text(model.spendDetail).font(.t12).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            if let u = model.usage {
                // ngữ cảnh: agent TỰ nén khi gần đầy (Claude Code, Goose đều có) — chỉ để biết, không cần làm gì
                Text("Ngữ cảnh đang dùng \(Int(min(1, Double(u.0) / Double(u.1)) * 100))% (\(Spend.tokens(u.0)) / \(Spend.tokens(u.1)) token). Gần đầy thì agent tự tóm tắt phần cũ để làm tiếp — bạn không cần làm gì.")
                    .font(.t12).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(16).frame(width: 340)
    }
}

/// Viên nối Barista: đã nối thì chỉ còn biểu tượng (đỡ chật hàng dưới ô nhập), chưa nối thì có chữ để mời bấm.
private struct LinkChipStyle: LabelStyle {
    let iconOnly: Bool
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 4) {
            configuration.icon
            if !iconOnly { configuration.title }
        }
    }
}

/// Ảnh trên máy mà agent nhắc tới trong câu trả lời (đường dẫn tệp ảnh) hiện thành ảnh nhỏ; bấm để mở bằng ứng dụng xem ảnh.
private struct ImageStrip: View {
    let text: String
    private static let pattern = try! NSRegularExpression(pattern: #"(?:file://)?((?:~|/)[^\s)\]"'`<>]+\.(?:png|jpe?g|gif|webp|heic))"#, options: .caseInsensitive)
    private static let cache = NSCache<NSString, NSImage>()

    private var files: [URL] {
        let ns = text as NSString
        var seen = Set<String>(), out: [URL] = []
        for m in Self.pattern.matches(in: text, range: NSRange(location: 0, length: ns.length)) {
            let raw = (ns.substring(with: m.range(at: 1)) as NSString).expandingTildeInPath.removingPercentEncoding ?? ""
            guard !raw.isEmpty, seen.insert(raw).inserted, FileManager.default.fileExists(atPath: raw) else { continue }
            out.append(URL(fileURLWithPath: raw))
            if out.count == 8 { break }
        }
        return out
    }

    private func image(_ url: URL) -> NSImage? {
        if let hit = Self.cache.object(forKey: url.path as NSString) { return hit }
        guard let img = NSImage(contentsOf: url) else { return nil }
        Self.cache.setObject(img, forKey: url.path as NSString)
        return img
    }

    var body: some View {
        let list = files
        if !list.isEmpty {
            FlowRow(spacing: 8) {
                ForEach(list, id: \.path) { url in
                    if let img = image(url) {
                        Button { NSWorkspace.shared.open(url) } label: {
                            // ô vuông nhỏ, ảnh lấp đầy ô và cắt phần thừa — nhiều ảnh xếp cạnh nhau trên một hàng
                            Image(nsImage: img).resizable().scaledToFill().frame(width: 96, height: 96)
                                .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                                .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(Color.hairline))
                        }
                        .buttonStyle(.plain).help("\(url.lastPathComponent) — bấm để mở")
                    }
                }
            }
        }
    }
}

/// "N lệnh gọi công cụ · thời gian" — đang chạy thì mở sẵn, xong thì gập lại; bấm để mở xem từng bước.
private struct WorkGroup: View {
    let steps: [RoasterItem]
    let live: Bool
    @State private var pinned: Bool?   // người dùng đã tự mở / gập ⇒ theo ý họ

    private var open: Bool { pinned ?? live }
    private var tools: Int { steps.filter { $0.kind == .tool }.count }
    private var failed: Bool { steps.contains { $0.status == "failed" } }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button { withAnimation(.snappy(duration: 0.2)) { pinned = !open } } label: {
                HStack(spacing: 8) {
                    if live {
                        ProgressView().controlSize(.small).scaleEffect(0.7).frame(width: 10, height: 10)
                    } else {
                        Circle().fill(failed ? Color.warn : Color.ok).frame(width: 7, height: 7).frame(width: 10)
                    }
                    Text(tools == 0 ? (live ? "Đang suy nghĩ" : "Đã suy nghĩ") : "\(tools) lệnh gọi công cụ").font(.t12m).foregroundStyle(.primary)
                    Spacer(minLength: 8)
                    Text(elapsed).font(.t12).foregroundStyle(WA.meta).monospacedDigit()
                    Image(systemName: "chevron.down").font(.system(size: 10, weight: .semibold)).foregroundStyle(.secondary)
                        .rotationEffect(.degrees(open ? 180 : 0))
                }
                .padding(.horizontal, 12).padding(.vertical, 9).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            if open {
                Rectangle().fill(Color.hairline).frame(height: 1)
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(steps) { StepRow(step: $0, live: live && $0.id == steps.last?.id) }
                }
                .padding(.horizontal, 6).padding(.vertical, 6)
            }
        }
        .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.surface))
        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Color.hairline))
    }

    private var elapsed: String {
        guard let first = steps.first else { return "" }
        let end = live ? Date() : (steps.compactMap(\.ended).max() ?? steps.last?.started ?? first.started)
        let s = max(0, Int(end.timeIntervalSince(first.started).rounded()))
        return s < 60 ? "\(max(1, s)) giây" : "\(s / 60) phút" + (s % 60 >= 10 ? " \(s % 60) giây" : "")
    }
}

private struct StepRow: View {
    let step: RoasterItem
    let live: Bool
    @State private var open = false

    private var expandable: Bool {
        switch step.kind {
        case .tool: !step.input.isEmpty || !step.output.isEmpty
        case .thought: step.text.count > 90
        default: false
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Button { if expandable { withAnimation(.snappy(duration: 0.15)) { open.toggle() } } } label: {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Circle().fill(dot).frame(width: 6, height: 6).frame(width: 10).alignmentGuide(.firstTextBaseline) { $0[.bottom] - 3 }
                    label
                    Spacer(minLength: 6)
                    if !step.chip.isEmpty {
                        Text(step.chip).font(.t12m).foregroundStyle(Color.accent).padding(.horizontal, 7).padding(.vertical, 2)
                            .background(Capsule().fill(Color.accent.opacity(0.12)))
                    }
                    if step.kind == .tool, !tag.isEmpty { Text(tag).font(.t12).foregroundStyle(step.status == "failed" ? Color.bad : WA.meta) }
                    if expandable {
                        Image(systemName: "chevron.down").font(.system(size: 9, weight: .semibold)).foregroundStyle(.tertiary)
                            .rotationEffect(.degrees(open ? 180 : 0))
                    }
                }
                .padding(.horizontal, 6).padding(.vertical, 5).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            if step.kind == .plan {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(Array(step.plan.enumerated()), id: \.offset) { _, entry in
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Image(systemName: entry.1 == "completed" ? "checkmark.circle.fill" : entry.1 == "in_progress" ? "circle.dotted.circle" : "circle")
                                .font(.system(size: 11)).foregroundStyle(entry.1 == "completed" ? Color.ok : .secondary)
                            Text(entry.0).font(.t12).foregroundStyle(entry.1 == "completed" ? .secondary : .primary)
                        }
                    }
                }
                .padding(.leading, 24).padding(.bottom, 4)
            }
            if open {
                VStack(alignment: .leading, spacing: 6) {
                    if step.kind == .thought {
                        Text(step.text).font(.t12).foregroundStyle(.secondary).textSelection(.enabled)
                    } else {
                        if !step.input.isEmpty { CodeBox(tag: "IN", text: step.input) }
                        if !step.output.isEmpty { CodeBox(tag: "OUT", text: step.output) }
                    }
                }
                .padding(.leading, 24).padding(.trailing, 6).padding(.bottom, 6)
            }
        }
    }

    @ViewBuilder private var label: some View {
        switch step.kind {
        case .thought:
            Text(open ? (live ? "Đang suy nghĩ" : "Đã suy nghĩ") : firstLine).font(.t12).foregroundStyle(.secondary).lineLimit(1)
        case .plan:
            Text("Kế hoạch").font(.t12m)
        default:
            Text(step.text).font(.t12m).lineLimit(open ? 4 : 1).multilineTextAlignment(.leading)
        }
    }

    private var firstLine: String {
        let s = step.text.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: "\n", with: " ")
        return s.isEmpty ? "Đang suy nghĩ" : s
    }

    private var dot: Color {
        switch step.kind {
        case .tool: step.status == "failed" ? .bad : step.status == "completed" ? .ok : step.status == "cancelled" ? .secondary : .warn
        default: Color.secondary.opacity(0.6)
        }
    }

    private var tag: String {
        switch step.status {
        case "completed": "thành công"
        case "failed": "lỗi"
        case "cancelled": "đã dừng"
        default: "đang chạy"
        }
    }
}

private struct CodeBox: View {
    let tag: String
    let text: String

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Text(tag).font(.system(size: 10, weight: .semibold, design: .monospaced)).foregroundStyle(.tertiary).frame(width: 26, alignment: .leading)
            ScrollView {
                Text(text).font(.system(size: 11.5, design: .monospaced)).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 180)
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Color.surface2))
    }
}

private struct PermissionCard: View {
    let ask: RoasterAsk
    let decide: (String?) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("Agent xin phép", systemImage: "hand.raised.fill").font(.t12m).foregroundStyle(Color.warn)
            Text(ask.title).font(.t14m).textSelection(.enabled)
            if !ask.detail.isEmpty { CodeBox(tag: "IN", text: ask.detail) }
            FlowRow(spacing: 8) {
                ForEach(ask.options, id: \.0) { option in
                    if option.2 == "allow_once" {
                        Button(option.1) { decide(option.0) }.buttonStyle(.borderedProminent)
                    } else {
                        Button(option.1) { decide(option.0) }.buttonStyle(.bordered)
                    }
                }
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.surface))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Color.warn.opacity(0.5)))
        .padding(.horizontal, 12).padding(.top, 6)
    }
}
/// Danh sách phiên cũ: tìm theo tên, chia theo thư mục, "3 phút trước", đánh dấu phiên đang mở.
private struct SessionList: View {
    @ObservedObject var model: RoasterModel
    let close: () -> Void
    @State private var search = ""

    private static let iso: ISO8601DateFormatter = { let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]; return f }()
    private static let isoPlain = ISO8601DateFormatter()
    private static let relative: RelativeDateTimeFormatter = {
        let f = RelativeDateTimeFormatter(); f.locale = Locale(identifier: "vi_VN"); f.unitsStyle = .short; return f
    }()

    private func when(_ s: String) -> String {
        guard let d = Self.iso.date(from: s) ?? Self.isoPlain.date(from: s) else { return "" }
        return Self.relative.localizedString(for: d, relativeTo: Date())
    }

    private var groups: [(String, [(String, String, String, String)])] {
        let q = search.trimmingCharacters(in: .whitespaces).lowercased()
        return model.sessionGroups.compactMap { g in
            let rows = q.isEmpty ? g.1 : g.1.filter { $0.1.lowercased().contains(q) }
            return rows.isEmpty ? nil : (g.0, rows)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass").font(.system(size: 12)).foregroundStyle(.secondary)
                TextField("Tìm phiên…", text: $search).textFieldStyle(.plain).font(.t14)
            }
            .padding(.horizontal, 10).padding(.vertical, 7)
            .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Color.surface2))
            if model.sessions.isEmpty {
                Text(model.running ? "Chưa có phiên cũ nào." : "Gửi một câu để agent chạy, rồi mở lại đây.").font(.t12).foregroundStyle(.secondary).padding(8)
            } else if groups.isEmpty {
                Text("Không có phiên nào khớp.").font(.t12).foregroundStyle(.secondary).padding(8)
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(groups, id: \.0) { group in
                        Text(group.0).font(.t12m).foregroundStyle(.secondary).padding(.horizontal, 8).padding(.top, 8).padding(.bottom, 2)
                        ForEach(group.1, id: \.0) { s in
                            let current = s.0 == model.sessionId
                            Button { close(); Task { await model.openSession(s.0, folder: s.3) } } label: {
                                HStack(spacing: 8) {
                                    Text(s.1.isEmpty ? "(không tên)" : s.1).font(current ? .t14m : .t14).lineLimit(1)
                                    Spacer(minLength: 8)
                                    if let cost = model.sessionSpend[s.0] {
                                        Text(cost).font(.t12m).foregroundStyle(.secondary).monospacedDigit()
                                    }
                                    Text(when(s.2)).font(.t12).foregroundStyle(.secondary)
                                }
                                .padding(.horizontal, 8).padding(.vertical, 6)
                                .background(RoundedRectangle(cornerRadius: 6, style: .continuous).fill(current ? Color.accent.opacity(0.14) : .clear))
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain).disabled(current || model.busy)
                        }
                    }
                }
            }
            .frame(maxHeight: 380)
        }
        .padding(10).frame(width: 360)
    }
}

/// Thêm một model bằng khoá API: chọn nhà cung cấp, dán khoá, chọn model, bật / tắt quyền — Roaster tự lo phần chạy (Goose). Khoá vào Keychain.
private struct APIModelEditor: View {
    @State var provider: String
    let done: (AgentKind) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var key = ""
    @State private var model = ""
    @State private var browser = true
    @State private var shell = false
    @State private var ollamaHost = "http://localhost:11434"
    @State private var pIn = ""
    @State private var pCache = ""
    @State private var pOut = ""
    private var price: [Double]? {
        let v = [pIn, pCache, pOut].map { Double($0.replacingOccurrences(of: ",", with: ".").trimmingCharacters(in: .whitespaces)) }
        return v.allSatisfy { $0 != nil } ? v.compactMap { $0 } : nil
    }
    private var hasEngine: Bool { AgentCheck.available(AgentKind(id: "", name: "", command: "exec goose acp")) }
    private var info: (String, String, String, [String])? { AgentStore.apiProviders.first { $0.0 == provider } }
    private var needsKey: Bool { !(info?.2.isEmpty ?? true) }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(provider == "ollama" ? "AI chạy tại máy" : "Model bằng khoá API").font(.t16)
            if !hasEngine {
                Label("Máy chưa có Goose — bộ máy Roaster dùng để chạy model API. Cài bằng Terminal: brew install block-goose-cli, rồi mở lại bảng này.",
                      systemImage: "exclamationmark.triangle.fill").font(.t12).foregroundStyle(Color.warn).fixedSize(horizontal: false, vertical: true)
            }
            Form {
                Picker("Nhà cung cấp", selection: $provider) { ForEach(AgentStore.apiProviders, id: \.0) { Text($0.1).tag($0.0) } }
                if needsKey {
                    SecureField("Khoá API", text: $key)
                } else {
                    TextField("Địa chỉ Ollama", text: $ollamaHost).font(.system(size: 12, design: .monospaced))
                }
                HStack {
                    TextField("Model", text: $model).font(.system(size: 12, design: .monospaced))
                    if let list = info?.3, !list.isEmpty {
                        Menu("Gợi ý") { ForEach(list, id: \.self) { m in Button(m) { model = m } } }.fixedSize()
                    }
                }
                LabeledContent("Giá (USD / 1 triệu token)") {
                    HStack(spacing: 6) {
                        TextField("vào", text: $pIn).frame(width: 60)
                        TextField("vào có đệm", text: $pCache).frame(width: 80)
                        TextField("ra", text: $pOut).frame(width: 60)
                    }
                    .font(.system(size: 12, design: .monospaced))
                }
                .help("Để Roaster tự tính tiền mỗi phiên từ số token. Gợi ý sẵn cho DeepSeek theo trang giá ngày 04/12/2026 (giờ cao điểm) — kiểm lại trên trang nhà cung cấp. Để trống thì chỉ hiện số token.")
                Toggle("Cho điều khiển Chrome (mở trang, bấm, đọc nội dung)", isOn: $browser)
                Toggle("Cho chạy lệnh trên máy (shell) — mạnh nhưng làm được mọi thứ trên máy", isOn: $shell)
            }
            Text("Khoá API chỉ cho phép gọi model. Để model tìm web, mở Chrome, đọc tệp và dùng dữ liệu Barista, Roaster chạy nó qua Goose (mã nguồn mở) — bạn không cần làm gì thêm. Việc rủi ro vẫn hỏi bạn trước. Khoá lưu trong Keychain của máy này, không gửi lên Barista; tiền model tính vào tài khoản của khoá.")
                .font(.t12).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack {
                Spacer()
                Button("Huỷ") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Thêm") {
                    let id = UUID().uuidString
                    let m = model.trimmingCharacters(in: .whitespaces)
                    let label = (info?.1 ?? provider).replacingOccurrences(of: " (Google)", with: "")
                    let k = AgentStore.apiAgent(id: id, provider: provider, model: m, name: "\(label) · \(m)", shell: shell, browser: browser,
                                                ollamaHost: ollamaHost)
                    var k2 = k
                    k2.price = price
                    if needsKey { AgentStore.setSecret(id, key.trimmingCharacters(in: .whitespacesAndNewlines)) }
                    AgentStore.save(AgentStore.custom + [k2])
                    done(k2); dismiss()
                }
                .keyboardShortcut(.defaultAction)
                .disabled(!hasEngine || model.trimmingCharacters(in: .whitespaces).isEmpty || (needsKey && key.trimmingCharacters(in: .whitespaces).isEmpty))
            }
        }
        .padding(20).frame(width: 520)
        .onChange(of: provider, initial: true) { model = info?.3.first ?? "" }
        .onChange(of: model, initial: true) {
            let p = AgentStore.suggestedPrice(model.trimmingCharacters(in: .whitespaces))
            pIn = p.map { String($0[0]) } ?? ""; pCache = p.map { String($0[1]) } ?? ""; pOut = p.map { String($0[2]) } ?? ""
        }
    }
}

/// Thêm / sửa một agent tự cấu hình. Khoá API chỉ vào Keychain — không ghi tệp, không hiện lại.
private struct AgentEditor: View {
    @State var agent: AgentKind
    let changed: () -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var envText = ""
    @State private var secret = ""
    @State private var priceText = ""
    private var exists: Bool { AgentStore.custom.contains { $0.id == agent.id } }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(exists ? "Sửa agent" : "Thêm agent").font(.t16)
            Form {
                TextField("Tên hiện trong menu", text: $agent.name)
                TextField("Lệnh chạy (agent nói chuẩn ACP)", text: $agent.command).font(.system(size: 12, design: .monospaced))
                LabeledContent("Biến môi trường") {
                    TextEditor(text: $envText).font(.system(size: 12, design: .monospaced)).frame(height: 70)
                        .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Color.hairline))
                }
                TextField("Tên biến mang khoá (để trống nếu không cần)", text: $agent.secretEnv).font(.system(size: 12, design: .monospaced))
                TextField("Giá USD / 1 triệu token: vào, vào có đệm, ra (vd 0.3, 0.006, 1.2)", text: $priceText).font(.system(size: 12, design: .monospaced))
                if !agent.secretEnv.isEmpty {
                    SecureField(AgentStore.secret(agent.id).isEmpty ? "Khoá API" : "Khoá API (đã lưu — để trống là giữ nguyên)", text: $secret)
                }
            }
            Text("Mỗi dòng một biến dạng TÊN=giá trị. Khoá lưu trong Keychain của máy này; danh sách agent ở \(AgentStore.file.path). Cấu hình này là của riêng bạn trên máy này, không gửi lên Barista.")
                .font(.t12).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack {
                if exists {
                    Button("Xoá", role: .destructive) {
                        AgentStore.setSecret(agent.id, "")
                        AgentStore.save(AgentStore.custom.filter { $0.id != agent.id })
                        changed(); dismiss()
                    }
                }
                Spacer()
                Button("Huỷ") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Lưu") { save() }.keyboardShortcut(.defaultAction)
                    .disabled(agent.name.trimmingCharacters(in: .whitespaces).isEmpty || agent.command.trimmingCharacters(in: .whitespaces).count < 6)
            }
        }
        .padding(20).frame(width: 520)
        .onAppear {
            envText = agent.env.sorted { $0.key < $1.key }.map { "\($0.key)=\($0.value)" }.joined(separator: "\n")
            priceText = agent.price.map { $0.map { String($0) }.joined(separator: ", ") } ?? ""
        }
    }

    private func save() {
        agent.env = [:]
        for line in envText.split(separator: "\n") {
            let parts = line.split(separator: "=", maxSplits: 1).map { $0.trimmingCharacters(in: .whitespaces) }
            if parts.count == 2, !parts[0].isEmpty { agent.env[parts[0]] = parts[1] }
        }
        let prices = priceText.split(separator: ",").compactMap { Double($0.trimmingCharacters(in: .whitespaces)) }
        agent.price = prices.count == 3 ? prices : nil
        if !secret.isEmpty { AgentStore.setSecret(agent.id, secret) }
        AgentStore.save(AgentStore.custom.filter { $0.id != agent.id } + [agent])
        changed(); dismiss()
    }
}
#endif
