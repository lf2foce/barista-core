#if ROASTER && os(macOS)
import AppKit
import SwiftUI

/// LUỒNG NHIỀU BƯỚC (ADR 0275 mục H): một danh sách bước chạy TUẦN TỰ, mỗi bước một agent với một vai. Kết quả (chữ agent viết) của bước trước là
/// đầu vào bước sau; các bước làm chung thư mục làm việc. Luồng là DỮ LIỆU của máy + người này (tệp JSON cạnh tệp agent), không lên máy chủ.
struct FlowStep: Codable, Identifiable, Hashable {
    var id = UUID().uuidString
    var agent: String            // AgentKind.id
    var role: String             // khoá trong FlowRole.all, hoặc "custom"
    var prompt = ""              // lời dặn riêng khi role = custom
    var readOnly = false         // true ⇒ mọi lời xin phép đụng máy bị từ chối (bước chỉ đọc và nghĩ)
    var gate = false             // true ⇒ xong bước này dừng chờ người duyệt mới sang bước sau
    var model: String?           // model cho bước này (giá trị agent khai); nil = mặc định của agent trên máy
    var effort: String?          // mức suy nghĩ cho bước này; nil = mặc định
    /// Bước này nhận gì ngoài yêu cầu gốc: nil / "prev" = kết quả bước ngay trước · "none" = không gì (bước ĐỘC LẬP, chỉ làm theo yêu cầu gốc) ·
    /// "all" = kết quả của mọi bước trước.
    var input: String?
}

struct Flow: Codable, Identifiable, Hashable {
    var id: String
    var name: String
    var steps: [FlowStep]
}

enum FlowRole {
    /// (khoá, tên hiện, lời dặn)
    static let all: [(String, String, String)] = [
        ("plan", "Lập kế hoạch",
         "Hãy LẬP KẾ HOẠCH cho yêu cầu dưới đây. Chỉ đọc và tìm hiểu; KHÔNG sửa tệp, KHÔNG chạy lệnh làm thay đổi gì. Trả về kế hoạch ngắn gọn theo "
         + "từng bước đánh số, mỗi bước nói rõ làm gì và ở đâu, để một agent khác thực hiện."),
        ("do", "Thực hiện",
         "Hãy THỰC HIỆN yêu cầu dưới đây. Nếu có kết quả bước trước (kế hoạch) thì làm theo nó; chỗ nào kế hoạch sai thì nói rõ rồi làm theo cách đúng. "
         + "Xong thì tóm tắt đã làm gì và tệp nào đã tạo / sửa (kèm đường dẫn)."),
        ("review", "Rà lại",
         "Hãy RÀ LẠI kết quả bước trước so với yêu cầu. Chỉ đọc, không sửa gì. Nêu rõ: đạt / chưa đạt, chỗ sai hoặc thiếu (kèm tệp, dòng nếu có), việc "
         + "cần làm tiếp. Không khen chung chung."),
        ("image", "Tạo ảnh",
         "Hãy TẠO ẢNH minh hoạ cho yêu cầu dưới đây (dựa trên kết quả bước trước nếu có). Lưu ảnh vào thư mục làm việc hiện tại và trả về đường dẫn "
         + "từng ảnh. Nếu bạn không có công cụ tạo ảnh, nói rõ điều đó thay vì mô tả ảnh bằng chữ."),
        ("custom", "Tự dặn", ""),
    ]

    static func label(_ step: FlowStep) -> String { all.first { $0.0 == step.role }?.1 ?? step.role }
    static func prompt(_ step: FlowStep) -> String { step.role == "custom" ? step.prompt : (all.first { $0.0 == step.role }?.2 ?? "") }
}

enum FlowStore {
    /// Agent nào hợp việc gì — gợi ý hiện khi rê chuột vào agent trong xưởng luồng.
    static let strengths = [
        "claude": "làm việc với tệp và lệnh trên máy, soạn tài liệu / Excel, đọc và soạn đề xuất trong Barista; làm được hầu hết việc",
        "codex": "lập kế hoạch kỹ, rà soát lại kết quả của agent khác, viết và sửa mã",
    ]

    static var file: URL { AgentStore.file.deletingLastPathComponent().appending(path: "roaster-flows.json") }

    /// Model "vừa phải" chọn sẵn cho từng agent (tìm theo chữ trong tên model agent khai) — đủ cho việc văn phòng, đỡ tốn hạn mức.
    static let moderate = ["claude": "sonnet", "codex": "sol"]

    /// Giá trị chọn sẵn cho một bước chưa chọn: model vừa phải của agent đó / mức suy nghĩ vừa; không khớp tên nào ⇒ giá trị agent đang dùng.
    static func preferred(_ agent: String, _ cfg: ACPConfig) -> String {
        let want = cfg.category == "model" ? moderate[agent] : "medium"
        if let want, let hit = cfg.choices.first(where: { $0.0.lowercased().contains(want) || $0.1.lowercased().contains(want) }) { return hit.0 }
        return cfg.current
    }

    /// Mẫu có sẵn — chép vào tệp ở lần đầu, từ đó là của người dùng (sửa / xoá tuỳ ý).
    static let presets = [
        Flow(id: "plan-do", name: "Codex lập kế hoạch → Claude làm", steps: [
            FlowStep(agent: "codex", role: "plan", readOnly: true, gate: true),
            FlowStep(agent: "claude", role: "do"),
        ]),
        Flow(id: "plan-do-review", name: "Kế hoạch → Làm → Rà lại", steps: [
            FlowStep(agent: "codex", role: "plan", readOnly: true, gate: true),
            FlowStep(agent: "claude", role: "do"),
            FlowStep(agent: "codex", role: "review", readOnly: true),
        ]),
    ]

    static var all: [Flow] = {
        guard let saved = try? JSONDecoder().decode([Flow].self, from: Data(contentsOf: file)) else { return presets }
        // 04/12: bỏ Gemini CLI khỏi agent có sẵn — luồng mẫu cũ dùng nó bị gỡ; bước Gemini ở luồng tự tạo đổi sang Claude Code (cùng vai)
        let builtin = Set(AgentKind.all.map(\.id))
        let cleaned = saved.filter { $0.id != "plan-do-image" }.map { f in
            var f = f
            f.steps = f.steps.map { s in
                guard !builtin.contains(s.agent) else { return s }
                var s = s
                s.agent = "claude"; s.model = nil; s.effort = nil
                return s
            }
            return f
        }
        if cleaned != saved {
            let enc = JSONEncoder()
            enc.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
            if let d = try? enc.encode(cleaned) { try? d.write(to: file, options: .atomic) }
        }
        return cleaned
    }()

    static func save(_ list: [Flow]) {
        all = list
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        if let d = try? enc.encode(list) { try? d.write(to: file, options: .atomic) }
    }
}

/// Agent có CÀI trên máy không (chương trình chạy nó có trong PATH của vỏ đăng nhập). Chỉ biết "đã cài", không biết đã đăng nhập hay chưa —
/// chưa đăng nhập thì lộ ra lúc chạy. Kết quả nhớ trong phiên app.
enum AgentCheck {
    private static var cache: [String: Bool] = [:]
    private static let lock = NSLock()

    static func available(_ kind: AgentKind) -> Bool {
        let bin = kind.binary
        lock.lock(); let hit = cache[bin]; lock.unlock()
        if let hit { return hit }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/zsh")
        p.arguments = ["-lc", "command -v -- \"$1\" >/dev/null 2>&1", "zsh", bin]
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        let ok = (try? p.run()) != nil && { p.waitUntilExit(); return p.terminationStatus == 0 }()
        lock.lock(); cache[bin] = ok; lock.unlock()
        return ok
    }

    /// Kiểm trước ở nền để menu mở ra không khựng.
    static func warm() {
        let kinds = AgentKind.all
        DispatchQueue.global(qos: .utility).async { kinds.forEach { _ = available($0) } }
    }
}

/// HỎI THỬ một agent: chạy nó, mở một phiên trống, đọc model / mức suy nghĩ nó cho chọn, rồi tắt. Vừa là phép kiểm "agent này chạy được và đã đăng
/// nhập" (chấm xanh trong xưởng luồng), vừa lấy danh sách model để chọn cho từng bước. Kết quả nhớ trong phiên app.
enum AgentProbe {
    struct Info {
        var ok: Bool
        var error = ""
        var configs: [ACPConfig] = []
        func options(_ category: String) -> ACPConfig? { configs.first { $0.category == category } }
    }

    @MainActor static var cache: [String: Info] = [:]

    @MainActor
    static func info(_ kind: AgentKind, again: Bool = false) async -> Info {
        if !again, let hit = cache[kind.id] { return hit }
        let dir = FileManager.default.temporaryDirectory
        var out = Info(ok: false)
        do {
            let a = try ACPAgent(kind: kind, cwd: dir)
            defer { a.stop() }
            try await a.open(cwd: dir, mcp: [])
            out = Info(ok: true, configs: a.configs)
        } catch {
            out.error = (error as? ACPError)?.needsLogin == true ? "chưa đăng nhập" : error.localizedDescription
        }
        cache[kind.id] = out
        return out
    }
}

extension AgentProbe {
    /// THỬ THẬT: gửi một câu rất ngắn và chờ agent trả lời — chứng minh khoá / đăng nhập còn dùng được và model gọi được (hỏi thử ở trên chỉ mở
    /// phiên, không gọi model). Tốn vài token nên chỉ chạy khi người dùng bấm. Quá 90 giây ⇒ coi là hỏng. Trả (được không, lời giải thích ngắn).
    @MainActor
    static func live(_ kind: AgentKind) async -> (Bool, String) {
        let dir = FileManager.default.temporaryDirectory
        do {
            let a = try ACPAgent(kind: kind, cwd: dir)
            defer { a.stop() }
            var reply = ""
            a.onUpdate = { u in
                if u["sessionUpdate"] as? String == "agent_message_chunk" { reply += (u["content"] as? [String: Any])?["text"] as? String ?? "" }
            }
            a.onPermission = { _, _, options, answer in answer(options.first { $0.2.hasPrefix("reject") }?.0) }
            DispatchQueue.main.asyncAfter(deadline: .now() + 90) { [weak a] in a?.stop() }   // hết giờ ⇒ tắt agent, lượt gọi đang chờ sẽ báo lỗi
            try await a.open(cwd: dir, mcp: [])
            let started = Date()
            let why = try await a.prompt("Trả lời đúng một chữ: ok")
            guard why == "end_turn", !reply.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return (false, "không trả lời (\(why))") }
            return (true, String(format: "trả lời sau %.0f giây", Date().timeIntervalSince(started)))
        } catch {
            return (false, (error as? ACPError)?.needsLogin == true ? "chưa đăng nhập" : String(error.localizedDescription.prefix(80)))
        }
    }
}

extension RoasterModel {
    /// Agent của một bước — chạy lần đầu cần tới, giữ cho các lượt sau trong cùng luồng. Bước chỉ đọc: tự từ chối mọi lời xin phép.
    private func member(_ kind: AgentKind, readOnly: Bool) async -> ACPAgent? {
        let key = kind.id + (readOnly ? ":ro" : "")
        if let a = crew[key] { return a }
        guard AgentCheck.available(kind) else { note("\(kind.name) chưa cài trên máy này — luồng dừng."); return nil }
        do {
            let a = try ACPAgent(kind: kind, cwd: folder)
            a.onUpdate = { [weak self] u in self?.apply(u) }
            if readOnly {
                a.onPermission = { _, _, options, answer in answer(options.first { $0.2.hasPrefix("reject") }?.0) }
            } else {
                a.onPermission = { [weak self, weak a] title, detail, options, answer in
                    guard let self else { return answer(nil) }
                    // mức quyền của CẢ LUỒNG (bộ chọn cạnh ô nhập): Roaster trả lời thay người dùng — dùng được với mọi agent, không phụ thuộc chế độ riêng của từng agent
                    let what = a?.askingKind ?? ""
                    let auto = self.flowTrust == "all" || (self.flowTrust == "edits" && ["read", "search", "edit", "move", "think"].contains(what))
                    if auto, let yes = options.first(where: { $0.2 == "allow_once" }) ?? options.first(where: { $0.2.hasPrefix("allow") }) {
                        return answer(yes.0)
                    }
                    self.ask = RoasterAsk(title: "\(kind.name): \(title)", detail: detail, options: options, answer: answer)
                    self.tick += 1
                }
            }
            a.onExit = { [weak self] _ in if self?.crew[key] === a { self?.crew[key] = nil } }
            crew[key] = a
            do {
                var mcp = await baristaMCP()
                if kind.browser == true, let chrome = AgentStore.playwright { mcp.append(chrome) }
                try await a.open(cwd: folder, mcp: mcp)
            } catch let e as ACPError where e.needsLogin {
                note("\(kind.name) cần đăng nhập — đang mở trang đăng nhập…")
                guard try await a.login() else { throw ACPError(message: "\(kind.name) chưa đăng nhập trên máy này") }
                try await a.newSession()
            }
            // bước chỉ đọc: dùng chế độ lập kế hoạch của agent nếu có; bước làm: luôn hỏi từng việc
            let want = readOnly ? "plan" : "default"
            if a.modes.contains(where: { $0.0 == want }), a.modeId != want { try? await a.setMode(want) }
            return a
        } catch {
            crew[key]?.stop()
            crew[key] = nil
            note("Không chạy được \(kind.name): \(error.localizedDescription)")
            return nil
        }
    }

    /// Chạy luồng tuần tự cho một yêu cầu. Dừng ngay khi một bước hỏng, bị huỷ, hoặc người dùng không duyệt ở cửa.
    func run(_ flow: Flow, _ q: String, files: [RoasterAttachment]) async {
        var outputs: [(String, String)] = []   // (bước nào, chữ nó viết) — theo thứ tự chạy
        let n = flow.steps.count
        for (i, step) in flow.steps.enumerated() {
            guard let kind = AgentKind.all.first(where: { $0.id == step.agent }) else { note("Bước \(i + 1): agent “\(step.agent)” không còn — sửa lại luồng."); return }
            items.append(RoasterItem(kind: .step, text: n == 1 ? kind.name : "Bước \(i + 1)/\(n) · \(kind.name)" + (step.role == "custom" ? "" : " · \(FlowRole.label(step))")))
            tick += 1
            guard let a = await member(kind, readOnly: step.readOnly) else { return }
            // model / mức suy nghĩ khai cho RIÊNG bước này (cùng một agent có thể dùng model khác nhau ở hai bước)
            for (category, chosen) in [("model", step.model), ("thought_level", step.effort)] {
                guard let cfg = a.configs.first(where: { $0.category == category }) else { continue }
                let value = chosen ?? FlowStore.preferred(step.agent, cfg)   // bước chưa chọn ⇒ model vừa phải, không phải mặc định của máy
                if cfg.current != value { try? await a.setConfig(cfg.id, value) }
            }
            if let m = a.configs.first(where: { $0.category == "model" }), let i = items.indices.last, items[i].kind == .step { items[i].text += " · \(m.currentName)" }
            let from = items.count
            var text = FlowRole.prompt(step) + "\n\nYêu cầu của người dùng: " + q
            switch step.input ?? "prev" {
            case "none": break   // bước độc lập: chỉ yêu cầu gốc
            case "all": if !outputs.isEmpty { text += "\n\nKết quả các bước trước:\n" + outputs.map { "— \($0.0):\n\($0.1)" }.joined(separator: "\n\n") }
            default: if let last = outputs.last { text += "\n\nKết quả bước trước (\(last.0)):\n" + last.1 }
            }
            do {
                let why = try await a.prompt(text, context: frame(), attachments: i == 0 ? files.compactMap { $0.block(images: a.takesImages) } : [])
                closeWork()
                guard why == "end_turn" else { note(why == "cancelled" ? "Đã dừng luồng." : "\(kind.name) dừng: \(why)"); return }
            } catch {
                note("Lỗi ở bước \(i + 1): \(error.localizedDescription)")
                return
            }
            let out = items[from...].filter { $0.kind == .agent }.map(\.text).joined(separator: "\n\n")
            if !out.isEmpty { outputs.append(("bước \(i + 1), \(kind.name)", out)) }
            if step.gate, i < n - 1 {
                let next = flow.steps[i + 1]
                let nextName = AgentKind.all.first { $0.id == next.agent }?.name ?? next.agent
                let go = await withCheckedContinuation { (cont: CheckedContinuation<Bool, Never>) in
                    ask = RoasterAsk(title: "Xong bước \(i + 1). Sang bước \(i + 2): \(nextName) · \(FlowRole.label(next))?", detail: "",
                                     options: [("go", "Làm tiếp", "allow_once"), ("stop", "Dừng ở đây", "reject_once")]) { cont.resume(returning: $0 == "go") }
                    tick += 1
                }
                guard go else { note("Dừng sau bước \(i + 1)."); return }
            }
        }
    }
}

/// XƯỞNG LUỒNG: một bảng duy nhất để chọn / ghép luồng. Trái: các luồng (mẫu có sẵn + của mình). Phải: kéo agent ĐANG CÓ trên máy thả vào
/// danh sách bước (hoặc bấm để thêm), kéo bước để đổi thứ tự, mỗi bước chọn vai / chỉ đọc / chờ duyệt.
struct FlowStudio: View {
    /// Luồng người dùng bấm "Dùng luồng này".
    let use: (Flow) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var flows = FlowStore.all
    @State private var draft: Flow
    @State private var targeted = false
    @State private var probed: [String: AgentProbe.Info] = [:]
    @State private var tested: [String: (Bool, String)] = [:]   // kết quả "thử thật" theo agent
    @State private var testing: Set<String> = []

    init(current: Flow?, use: @escaping (Flow) -> Void) {
        self.use = use
        let start = FlowStore.all.first { $0.id == current?.id } ?? FlowStore.all.first ?? Flow(id: UUID().uuidString, name: "Luồng mới", steps: [])
        _draft = State(initialValue: start)
    }

    private var team: [AgentKind] { AgentKind.all }
    private var valid: Bool {
        !draft.name.trimmingCharacters(in: .whitespaces).isEmpty && !draft.steps.isEmpty
            && draft.steps.allSatisfy { $0.role != "custom" || !$0.prompt.trimmingCharacters(in: .whitespaces).isEmpty }
    }

    private func add(_ agentId: String) {
        guard draft.steps.count < 10, let k = team.first(where: { $0.id == agentId }), AgentCheck.available(k) else { return }
        // đoán vai theo vị trí: bước đầu lập kế hoạch (chỉ đọc, chờ duyệt) nếu sau đó còn bước; còn lại là làm — sửa được ngay trên dòng
        withAnimation(.snappy(duration: 0.15)) { draft.steps.append(FlowStep(agent: agentId, role: "do")) }
    }

    private func commit() {
        if let i = flows.firstIndex(where: { $0.id == draft.id }) { flows[i] = draft } else { flows.append(draft) }
        FlowStore.save(flows)
    }

    var body: some View {
        HStack(spacing: 0) {
            // ── trái: các luồng ──
            VStack(alignment: .leading, spacing: 4) {
                Text("Luồng").font(.t12m).foregroundStyle(.secondary).padding(.horizontal, 8).padding(.bottom, 2)
                ScrollView {
                    VStack(alignment: .leading, spacing: 2) {
                        ForEach(flows) { f in
                            Button { draft = f } label: {
                                VStack(alignment: .leading, spacing: 1) {
                                    Text(f.name.isEmpty ? "(chưa đặt tên)" : f.name).font(.t14).lineLimit(1)
                                    Text("\(f.steps.count) bước").font(.t12).foregroundStyle(.secondary)
                                }
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.horizontal, 8).padding(.vertical, 6)
                                .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(f.id == draft.id ? Color.accent.opacity(0.14) : .clear))
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
                Button("Luồng mới", systemImage: "plus") { draft = Flow(id: UUID().uuidString, name: "", steps: []) }
                    .buttonStyle(.borderless).padding(.horizontal, 8)
            }
            .padding(12).frame(width: 220).background(Color.surface2.opacity(0.5))
            Rectangle().fill(Color.hairline).frame(width: 1)

            // ── phải: ghép luồng ──
            VStack(alignment: .leading, spacing: 12) {
                TextField("Tên luồng", text: $draft.name).textFieldStyle(.plain).font(.t16)
                VStack(alignment: .leading, spacing: 6) {
                    Text("Agent đang có trên máy — kéo thả xuống dưới, hoặc bấm để thêm. Tia chớp: thử thật agent đó.").font(.t12).foregroundStyle(.secondary)
                    FlowRow(spacing: 6) {
                        ForEach(team) { k in
                            let ok = AgentCheck.available(k)
                            let live = tested[k.id]
                            HStack(spacing: 0) {
                                Button { add(k.id) } label: {
                                    HStack(spacing: 5) {
                                        // xám: chưa cài · vàng: đang kiểm tra · xanh: mở được phiên · đỏ: hỏng · dấu tích: đã THỬ THẬT và có trả lời
                                        if live?.0 == true {
                                            Image(systemName: "checkmark.circle.fill").font(.system(size: 10)).foregroundStyle(Color.ok)
                                        } else {
                                            Circle().fill(!ok ? Color.secondary.opacity(0.4) : live?.0 == false ? Color.bad
                                                          : probed[k.id].map { $0.ok ? Color.ok : Color.bad } ?? Color.warn).frame(width: 6, height: 6)
                                        }
                                        Text(!ok ? "\(k.name) · chưa cài" : live?.0 == false ? "\(k.name) · \(live?.1 ?? "")"
                                             : probed[k.id].map { $0.ok ? k.name : "\(k.name) · \($0.error.prefix(40))" } ?? "\(k.name) · đang kiểm tra…").font(.t12m)
                                    }
                                    .padding(.leading, 10).padding(.trailing, 6).padding(.vertical, 6).contentShape(Rectangle())
                                }
                                .buttonStyle(.plain).disabled(!ok)
                                .draggable(k.id)
                                .help(ok ? (FlowStore.strengths[k.id] ?? "Agent bạn tự thêm") : "Chưa cài trên máy này — cài và đăng nhập rồi mở lại bảng")
                                if ok {
                                    Button {
                                        testing.insert(k.id)
                                        Task { tested[k.id] = await AgentProbe.live(k); testing.remove(k.id) }
                                    } label: {
                                        Group {
                                            if testing.contains(k.id) { ProgressView().controlSize(.small).scaleEffect(0.6) }
                                            else { Image(systemName: "bolt").font(.system(size: 10, weight: .semibold)).foregroundStyle(.secondary) }
                                        }
                                        .frame(width: 22, height: 22).contentShape(Rectangle())
                                    }
                                    .buttonStyle(.plain).disabled(testing.contains(k.id)).padding(.trailing, 4)
                                    .help(live.map { ($0.0 ? "Thử thật: được — " : "Thử thật: hỏng — ") + $0.1 + ". Bấm để thử lại." }
                                          ?? "Thử thật: gửi một câu rất ngắn và chờ trả lời (tốn vài token) — chắc chắn khoá / đăng nhập còn dùng được")
                                }
                            }
                            .background(Capsule().fill(Color.surface))
                            .overlay(Capsule().strokeBorder(Color.primary.opacity(0.14)))
                            .opacity(ok ? 1 : 0.5)
                        }
                    }
                }
                Group {
                    if draft.steps.isEmpty {
                        VStack(spacing: 6) {
                            Image(systemName: "arrow.down.to.line").font(.system(size: 20)).foregroundStyle(.tertiary)
                            Text("Kéo agent vào đây để thêm bước đầu tiên").font(.t14).foregroundStyle(.secondary)
                        }
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                    } else {
                        List {
                            ForEach($draft.steps) { $step in
                                StepCard(step: $step, index: (draft.steps.firstIndex { $0.id == step.id } ?? 0) + 1, team: team, info: probed[step.agent]) {
                                    withAnimation(.snappy(duration: 0.15)) { draft.steps.removeAll { $0.id == step.id } }
                                }
                                .listRowSeparator(.hidden).listRowInsets(EdgeInsets(top: 3, leading: 4, bottom: 3, trailing: 4))
                            }
                            .onMove { draft.steps.move(fromOffsets: $0, toOffset: $1) }
                        }
                        .listStyle(.plain).scrollContentBackground(.hidden)
                    }
                }
                .frame(height: 280)
                .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(targeted ? Color.accent.opacity(0.08) : Color.surface2.opacity(0.4)))
                .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .strokeBorder(targeted ? Color.accent : Color.hairline, style: StrokeStyle(lineWidth: targeted ? 2 : 1, dash: targeted ? [6] : [])))
                .dropDestination(for: String.self) { ids, _ in ids.forEach(add); return !ids.isEmpty } isTargeted: { targeted = $0 }
                Text("Các bước chạy lần lượt từ trên xuống; kết quả bước trước đưa cho bước sau. Kéo một bước để đổi thứ tự. Tối đa 10 bước.")
                    .font(.t12).foregroundStyle(.secondary)
                HStack {
                    if flows.contains(where: { $0.id == draft.id }) {
                        Button("Xoá luồng", role: .destructive) {
                            flows.removeAll { $0.id == draft.id }
                            FlowStore.save(flows)
                            draft = flows.first ?? Flow(id: UUID().uuidString, name: "", steps: [])
                        }
                    }
                    Spacer()
                    Button("Đóng") { dismiss() }.keyboardShortcut(.cancelAction)
                    Button("Lưu") { commit() }.disabled(!valid)
                    Button("Dùng luồng này") { commit(); use(draft); dismiss() }.keyboardShortcut(.defaultAction).disabled(!valid)
                }
            }
            .padding(16)
        }
        .frame(width: 860, height: 560)
        .task {
            // hỏi thử lần lượt từng agent đã cài (mỗi agent vài giây): biết chạy được chưa + lấy danh sách model cho ô chọn ở từng bước
            for k in team where AgentCheck.available(k) { probed[k.id] = await AgentProbe.info(k) }
        }
    }
}

/// Một bước trong xưởng. Mặc định chỉ hiện AGENT + VAI; phần còn lại (không được sửa gì, dừng hỏi, model, mức suy nghĩ, nhận gì) tự đặt theo vai
/// và nằm sau nút "Tuỳ chọn" — dòng tóm tắt bên dưới cho biết bước đang đặt thế nào mà không phải mở ra.
private struct StepCard: View {
    @Binding var step: FlowStep
    let index: Int
    let team: [AgentKind]
    let info: AgentProbe.Info?
    let remove: () -> Void
    @State private var more = false

    private func current(_ category: String, _ chosen: String?) -> String? {
        guard let cfg = info?.options(category) else { return nil }
        let value = chosen ?? FlowStore.preferred(step.agent, cfg)
        return cfg.choices.first { $0.0 == value }?.1 ?? value
    }

    private var summary: String {
        var parts: [String] = []
        if info == nil { parts.append("đang kiểm tra agent…") }
        if info?.ok == false { parts.append("agent chưa chạy được: \(info?.error ?? "")") }
        if let m = current("model", step.model) { parts.append(m) }
        if step.readOnly { parts.append("không được sửa gì") }
        if step.gate { parts.append("xong thì dừng hỏi bạn") }
        if index > 1 { parts.append(step.input == "none" ? "độc lập với bước trước" : step.input == "all" ? "nhận kết quả mọi bước trước" : "nhận kết quả bước trước") }
        return parts.joined(separator: " · ")
    }

    @ViewBuilder
    private func choice(_ category: String, _ title: String, _ value: Binding<String?>) -> some View {
        if let cfg = info?.options(category) {
            LabeledContent(title) {
                Picker("", selection: Binding(get: { value.wrappedValue ?? FlowStore.preferred(step.agent, cfg) }, set: { value.wrappedValue = $0 })) {
                    ForEach(cfg.choices, id: \.0) { Text($0.1).tag($0.0) }
                }
                .labelsHidden().fixedSize()
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Image(systemName: "line.3.horizontal").foregroundStyle(.tertiary).help("Kéo để đổi thứ tự")
                Text("\(index)").font(.t12m).foregroundStyle(.white).frame(width: 20, height: 20).background(Circle().fill(Color.accent))
                Picker("", selection: $step.agent) {
                    ForEach(team) { k in
                        if AgentCheck.available(k) { Text(k.name).tag(k.id) } else { Text("\(k.name) — chưa cài").tag(k.id).disabled(true) }
                    }
                }
                .labelsHidden().frame(width: 160)
                Picker("", selection: $step.role) { ForEach(FlowRole.all, id: \.0) { Text($0.1).tag($0.0) } }
                    .labelsHidden().frame(width: 140)
                Spacer(minLength: 0)
                Button { withAnimation(.snappy(duration: 0.15)) { more.toggle() } } label: {
                    Label("Tuỳ chọn", systemImage: "chevron.down").labelStyle(.titleAndIcon).font(.t12)
                }
                .buttonStyle(.borderless)
                Button(action: remove) { Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary) }.buttonStyle(.plain).help("Bỏ bước này")
            }
            if step.role == "custom" {
                TextField("Lời dặn cho bước này", text: $step.prompt, axis: .vertical).lineLimit(1...3).textFieldStyle(.roundedBorder).padding(.leading, 56)
            }
            Text(summary).font(.t12).foregroundStyle(info?.ok == false ? Color.bad : .secondary).lineLimit(1).padding(.leading, 56)
            if more {
                Form {
                    Toggle("Không được sửa gì (chỉ đọc và nghĩ)", isOn: $step.readOnly)
                    Toggle("Xong bước này thì dừng hỏi tôi trước khi làm tiếp", isOn: $step.gate)
                    if index > 1 {
                        Picker("Bước này nhận", selection: Binding(get: { step.input ?? "prev" }, set: { step.input = $0 == "prev" ? nil : $0 })) {
                            Text("kết quả bước trước").tag("prev")
                            Text("chỉ yêu cầu gốc (độc lập)").tag("none")
                            Text("kết quả mọi bước trước").tag("all")
                        }
                        .fixedSize()
                    }
                    choice("model", "Model", $step.model)
                    choice("thought_level", "Mức suy nghĩ", $step.effort)
                }
                .controlSize(.small).padding(.leading, 56).padding(.top, 2)
            }
        }
        .padding(.horizontal, 10).padding(.vertical, 8)
        .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.surface))
        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Color.hairline))
        .onChange(of: step.agent) { step.model = nil; step.effort = nil }   // model của agent cũ không có nghĩa với agent mới
        .onChange(of: step.role) { _, role in
            // đổi vai ⇒ đặt lại theo vai (người dùng sửa được trong Tuỳ chọn): kế hoạch / rà lại không sửa gì; kế hoạch dừng hỏi; tạo ảnh độc lập
            step.readOnly = role == "plan" || role == "review"
            step.gate = role == "plan"
            step.input = role == "image" ? "none" : nil
        }
    }
}
#endif
