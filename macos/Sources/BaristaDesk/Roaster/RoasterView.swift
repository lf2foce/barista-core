#if ROASTER && os(macOS)
import AppKit
import SwiftUI

/// Một mục trong cuộc trò chuyện Roaster. ``thought`` / ``tool`` / ``plan`` liền nhau gộp thành MỘT khối "quá trình làm" khi vẽ.
struct RoasterItem: Identifiable {
    enum Kind { case user, agent, thought, tool, plan, note }
    let id = UUID()
    var kind: Kind
    var text: String
    var toolId = ""
    var status = ""           // pending | in_progress | completed | failed
    var input = ""
    var output = ""
    var plan: [(String, String)] = []   // (việc, trạng thái)
    var started = Date()
    var ended: Date?

    var isWork: Bool { kind == .thought || kind == .tool || kind == .plan }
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
    @Published var folder = FileManager.default.homeDirectoryForCurrentUser
    @Published var busy = false
    @Published var booting = false
    @Published var linked = false
    @Published var linking = false
    @Published var ask: RoasterAsk?
    @Published var sessions: [(String, String, String)] = []
    @Published var tick = 0   // đổi mỗi lần có nội dung mới ⇒ khung cuộn theo
    private var agent: ACPAgent?
    private var token = ""
    private var starting: Task<Void, Never>?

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
            token = try await BaristaLink.token(base: API.defaultBase)
            linked = true
            note("Đã nối Barista. Agent đọc dữ liệu theo quyền của bạn và soạn đề xuất — bạn xác nhận trong Barista thì lệnh mới chạy.")
            if running, !busy { await start() }
        } catch {
            note("Chưa nối được Barista: \(error.localizedDescription)")
        }
    }

    /// Gửi câu hỏi lúc agent còn đang khởi động ⇒ chờ lượt khởi động này xong (phiên chưa mở mà gửi thì agent báo lỗi).
    func start() async {
        let t = Task { await self.boot() }
        starting = t
        await t.value
    }

    private func boot() async {
        stop()
        booting = true
        defer { booting = false }
        do {
            let a = try ACPAgent(kind: kind, cwd: folder)
            agent = a
            a.onUpdate = { [weak self] u in self?.apply(u) }
            a.onPermission = { [weak self] title, detail, options, answer in
                self?.ask = RoasterAsk(title: title, detail: detail, options: options, answer: answer)
                self?.tick += 1
            }
            a.onExit = { [weak self] why in
                guard let self, self.agent === a else { return }
                self.agent = nil
                self.busy = false
                self.note(why)
            }
            try await a.open(cwd: folder, mcp: linked ? [BaristaLink.server(base: API.defaultBase, token: token)] : [])
            if linked, !a.mcpHTTP { note("\(kind.name) không nhận máy chủ MCP kiểu http — chưa dùng được công cụ Barista.") }
            sessions = await a.sessions()
        } catch {
            agent?.stop()
            agent = nil
            note("Không chạy được \(kind.name): \(error.localizedDescription). Máy cần có Node (npx) và đã đăng nhập \(kind.name).")
        }
    }

    func stop() {
        ask?.answer(nil)
        ask = nil
        agent?.stop()
        agent = nil
        busy = false
    }

    func choose(_ k: AgentKind) {
        guard k != kind else { return }
        stop()
        kind = k
        items = []
        sessions = []
    }

    func send(_ text: String) async {
        let q = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty, !busy else { return }
        items.append(RoasterItem(kind: .user, text: q))
        tick += 1
        busy = true
        defer { busy = false; closeWork() }
        if agent == nil { await start() } else { await starting?.value }
        guard let a = agent, !a.sessionId.isEmpty else { return }
        do {
            let why = try await a.prompt(q)
            if why == "cancelled" { note("Đã dừng lượt này.") } else if why != "end_turn" { note("Agent dừng: \(why)") }
            sessions = await a.sessions()
        } catch {
            note("Lỗi: \(error.localizedDescription)")
        }
    }

    func cancel() {
        ask?.answer(nil)   // giao thức: huỷ lượt ⇒ mọi lời xin phép đang chờ trả "cancelled"
        ask = nil
        agent?.cancel()
    }

    func decide(_ optionId: String?) {
        ask?.answer(optionId)
        ask = nil
    }

    func newSession() async {
        guard !busy else { return }
        items = []
        guard let a = agent else { return }
        do { try await a.newSession() } catch { note("Không mở được phiên mới: \(error.localizedDescription)") }
    }

    func openSession(_ id: String) async {
        guard !busy, let a = agent else { return }
        items = []
        busy = true
        defer { busy = false; closeWork() }
        do { try await a.load(id) } catch { note("Không mở lại được phiên: \(error.localizedDescription)") }
    }

    private func closeWork() {
        let now = Date()
        for i in items.indices where items[i].isWork && items[i].ended == nil {
            items[i].ended = now
            if items[i].kind == .tool, items[i].status == "pending" || items[i].status == "in_progress" { items[i].status = "cancelled" }
        }
    }

    private func apply(_ u: [String: Any]) {
        let text = (u["content"] as? [String: Any])?["text"] as? String ?? ""
        switch u["sessionUpdate"] as? String {
        case "user_message_chunk": append(.user, text)       // phát lại lịch sử khi mở phiên cũ
        case "agent_message_chunk": append(.agent, text)
        case "agent_thought_chunk": append(.thought, text)
        case "tool_call":
            endOpenThought()
            var item = RoasterItem(kind: .tool, text: u["title"] as? String ?? "công cụ", toolId: u["toolCallId"] as? String ?? "",
                                   status: u["status"] as? String ?? "pending")
            item.input = ACPText.input(u["rawInput"])
            item.output = ACPText.output(content: u["content"], raw: u["rawOutput"])
            items.append(item)
        case "tool_call_update":
            guard let i = items.lastIndex(where: { $0.kind == .tool && $0.toolId == u["toolCallId"] as? String }) else { return }
            if let t = u["title"] as? String { items[i].text = t }
            if let s = u["status"] as? String {
                items[i].status = s
                if s == "completed" || s == "failed" { items[i].ended = Date() }
            }
            if u["rawInput"] != nil, case let s = ACPText.input(u["rawInput"]), !s.isEmpty { items[i].input = s }
            if u["content"] != nil || u["rawOutput"] != nil, case let s = ACPText.output(content: u["content"], raw: u["rawOutput"]), !s.isEmpty {
                items[i].output = s
            }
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
        .help("Barista: trợ lý chạy trên máy chủ, dùng được ở mọi thiết bị. Tại máy: agent cài trên máy này (Claude Code, Codex) — đụng được tệp, lệnh, trình duyệt.")
        .frame(maxWidth: .infinity)
        .padding(.bottom, 8)
    }
}

struct RoasterColumn: View {
    @ObservedObject private var model = RoasterGate.shared.model
    @State private var draft = ""
    @FocusState private var focused: Bool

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
                            case .work(let steps): WorkGroup(steps: steps, live: model.busy && steps.last?.id == model.items.last?.id)
                            }
                        }
                        if model.busy, model.items.last?.kind != .agent, model.ask == nil {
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
                .onChange(of: model.tick) { proxy.scrollTo("end", anchor: .bottom) }
                .onChange(of: model.busy) { proxy.scrollTo("end", anchor: .bottom) }
            }
            if let ask = model.ask { PermissionCard(ask: ask) { model.decide($0) } }
            composer
        }
        .background(WA.wall)
        .onAppear { focused = true }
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
                        ForEach(AgentKind.all) { k in
                            Button { model.choose(k) } label: { if k == model.kind { Label(k.name, systemImage: "checkmark") } else { Text(k.name) } }
                        }
                    }
                    Section("Thư mục làm việc") {
                        Button("\(model.folder.path) — đổi…") { pickFolder() }.disabled(model.busy)
                    }
                    if model.running { Button("Tắt agent") { model.stop() } }
                } label: {
                    HStack(spacing: 4) {
                        Text(model.kind.name).font(.t16).foregroundStyle(.primary)
                        Image(systemName: "chevron.down").font(.system(size: 10, weight: .semibold)).foregroundStyle(.secondary)
                    }
                }
                .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
                HStack(spacing: 5) {
                    Circle().fill(model.running ? Color.ok : Color.secondary.opacity(0.5)).frame(width: 7, height: 7)
                    Text(status).font(.t12).foregroundStyle(WA.meta).lineLimit(1).truncationMode(.middle)
                }
            }
            Spacer(minLength: 8)
            Button { Task { await model.link() } } label: {
                Label(model.linked ? "Đã nối Barista" : model.linking ? "Chờ đồng ý…" : "Nối Barista", systemImage: model.linked ? "checkmark.circle.fill" : "link")
                    .font(.t12m).padding(.horizontal, 10).frame(height: HeaderMetrics.height)
                    .foregroundStyle(model.linked ? Color.ok : .primary)
                    .background(Capsule().fill(Color.surface))
                    .overlay(Capsule().strokeBorder(Color.primary.opacity(0.12)))
            }
            .buttonStyle(.plain).disabled(model.linked || model.linking)
            .help("Cho agent đọc dữ liệu Barista theo quyền của bạn và soạn đề xuất. Mở trình duyệt để bạn đồng ý.")
            HeaderPill {
                HeaderIcon(symbol: "square.and.pencil", help: "Phiên mới") { Task { await model.newSession() } }
                Menu {
                    if model.sessions.isEmpty { Text(model.running ? "Chưa có phiên cũ cho thư mục này" : "Gửi một câu để agent chạy, rồi xem phiên cũ") }
                    ForEach(model.sessions.prefix(20), id: \.0) { s in
                        Button(s.1.isEmpty ? "(không tên)" : s.1) { Task { await model.openSession(s.0) } }
                    }
                } label: { HeaderGlyph(symbol: "clock.arrow.circlepath") }
                .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
                .help("Phiên trước")
            }
        }
        .padding(.horizontal, 14)
        .padding(.top, titlebarInset)
        .padding(.bottom, 10)
    }

    private var status: String {
        if model.booting { return "đang khởi động…" }
        if model.busy { return "đang làm…" }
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
                    Button { draft = s; focused = true } label: {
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
        HStack(alignment: .bottom, spacing: 8) {
            TextField("Nhờ \(model.kind.name) làm gì đó…", text: $draft, axis: .vertical)
                .textFieldStyle(.plain).font(.t14).lineLimit(1...8).focused($focused)
                .onSubmit(send)
                .padding(.vertical, 6)
            if model.busy {
                Button(action: { model.cancel() }) {
                    Image(systemName: "stop.fill").font(.system(size: 11, weight: .bold)).foregroundStyle(.white)
                        .frame(width: 28, height: 28).background(Circle().fill(Color.primary.opacity(0.75)))
                }
                .buttonStyle(.plain).help("Dừng lượt này")
            } else {
                let empty = draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                Button(action: send) {
                    Image(systemName: "arrow.up").font(.system(size: 13, weight: .bold)).foregroundStyle(.white)
                        .frame(width: 28, height: 28).background(Circle().fill(empty ? Color.secondary.opacity(0.4) : Color.accent))
                }
                .buttonStyle(.plain).disabled(empty).help("Gửi (⏎)")
            }
        }
        .padding(.leading, 14).padding(.trailing, 6).padding(.vertical, 4)
        .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(WA.field))
        .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(Color.primary.opacity(0.12)))
        .padding(.horizontal, 12).padding(.vertical, 10)
    }

    private func send() {
        let q = draft
        draft = ""
        Task { await model.send(q) }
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
            HStack {
                Spacer(minLength: 48)
                Text(item.text).font(.t14).foregroundStyle(.white).textSelection(.enabled)
                    .padding(.horizontal, 12).padding(.vertical, 8)
                    .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(WA.outgoing))
            }
        case .agent:
            MarkdownText(text: item.text).frame(maxWidth: .infinity, alignment: .leading)
        case .note:
            Label(item.text, systemImage: "info.circle").font(.t12).foregroundStyle(WA.meta).textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        default:
            EmptyView()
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
#endif
