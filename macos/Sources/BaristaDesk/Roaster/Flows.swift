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
    /// TỰ ĐIỀU PHỐI: không khai bước trước — mỗi yêu cầu, agent đứng đầu tự quyết cần mấy bước và giao cho agent nào đang có trên máy.
    static let auto = Flow(id: "auto", name: "Tự điều phối", steps: [])
    static let lead = "claude"   // agent đứng đầu chia việc

    /// Agent nào hợp việc gì — đưa cho agent đứng đầu để chia việc. Agent tự thêm: chỉ có tên.
    static let strengths = [
        "claude": "làm việc với tệp và lệnh trên máy, soạn tài liệu / Excel, đọc và soạn đề xuất trong Barista; làm được hầu hết việc",
        "codex": "lập kế hoạch kỹ, rà soát lại kết quả của agent khác, viết và sửa mã",
        "gemini": "tạo ảnh, đọc ảnh / video, tra cứu web",
    ]

    static var file: URL { AgentStore.file.deletingLastPathComponent().appending(path: "roaster-flows.json") }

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
        Flow(id: "plan-do-image", name: "Kế hoạch → Làm → Gemini tạo ảnh", steps: [
            FlowStep(agent: "codex", role: "plan", readOnly: true, gate: true),
            FlowStep(agent: "claude", role: "do", gate: true),
            FlowStep(agent: "gemini", role: "image"),
        ]),
    ]

    static var all: [Flow] = {
        if let saved = try? JSONDecoder().decode([Flow].self, from: Data(contentsOf: file)) { return saved }
        return presets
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
                a.onPermission = { [weak self] title, detail, options, answer in
                    self?.ask = RoasterAsk(title: "\(kind.name): \(title)", detail: detail, options: options, answer: answer)
                    self?.tick += 1
                }
            }
            a.onExit = { [weak self] _ in if self?.crew[key] === a { self?.crew[key] = nil } }
            crew[key] = a
            do {
                try await a.open(cwd: folder, mcp: await baristaMCP())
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

    /// Tự điều phối: agent đứng đầu (chỉ đọc) trả về danh sách bước dạng JSON, chọn trong các agent ĐANG CÓ trên máy. Một bước do chính nó làm ⇒
    /// chạy luôn; nhiều bước / giao agent khác ⇒ hiện cho người dùng duyệt trước.
    private func route(_ q: String) async -> Flow? {
        let team = AgentKind.all.filter { AgentCheck.available($0) }
        guard let lead = team.first(where: { $0.id == FlowStore.lead }) ?? team.first else { note("Không có agent nào trên máy."); return nil }
        items.append(RoasterItem(kind: .step, text: "\(lead.name) chia việc"))
        tick += 1
        guard let a = await member(lead, readOnly: true) else { return nil }
        let roster = team.map { "- \($0.id): \($0.name) — \(FlowStore.strengths[$0.id] ?? "agent người dùng tự thêm")" }.joined(separator: "\n")
        let ask = "Bạn là người CHIA VIỆC. Đừng làm việc này bây giờ; chỉ quyết định ai làm gì. Các agent đang có trên máy:\n\(roster)\n\n"
            + "Quy tắc: việc đơn giản ⇒ MỘT bước, giao cho agent hợp nhất (thường là \(lead.id)). Chỉ thêm bước khi thật sự cần (vd cần ảnh thì thêm bước cho "
            + "agent tạo ảnh; việc lớn, rủi ro thì thêm bước lập kế hoạch trước hoặc rà lại sau). Tối đa 10 bước, chạy lần lượt, bước sau nhận kết quả bước trước. "
            + "Chỉ dùng id agent trong danh sách.\n\nTrả về DUY NHẤT một khối JSON, không chữ nào khác:\n"
            + "{\"steps\":[{\"agent\":\"<id>\",\"task\":\"<việc của bước này, nói rõ kết quả cần trả>\",\"read_only\":<true nếu bước chỉ đọc / nghĩ>}]}\n\n"
            + "Yêu cầu của người dùng: " + q
        let from = items.count
        do {
            let why = try await a.prompt(ask, context: frame())
            closeWork()
            guard why == "end_turn" else { note("Đã dừng."); return nil }
        } catch { note("Lỗi khi chia việc: \(error.localizedDescription)"); return nil }
        let text = items[from...].filter { $0.kind == .agent }.map(\.text).joined()
        items.removeSubrange(from...)   // khối JSON không phải thứ để người đọc — thay bằng bảng bước bên dưới
        guard let open = text.firstIndex(of: "{"), let close = text.lastIndex(of: "}"), open < close,
              let obj = try? JSONSerialization.jsonObject(with: Data(text[open...close].utf8)) as? [String: Any],
              let raw = obj["steps"] as? [[String: Any]] else {
            note("\(lead.name) không trả danh sách bước đọc được — giao cả việc cho \(lead.name).")
            return Flow(id: "auto-run", name: "", steps: [FlowStep(agent: lead.id, role: "do")])
        }
        let steps: [FlowStep] = raw.prefix(10).compactMap { s in
            guard let id = s["agent"] as? String, team.contains(where: { $0.id == id }), let task = s["task"] as? String, !task.isEmpty else { return nil }
            return FlowStep(agent: id, role: "custom", prompt: task, readOnly: s["read_only"] as? Bool ?? false)
        }
        guard !steps.isEmpty else { return Flow(id: "auto-run", name: "", steps: [FlowStep(agent: lead.id, role: "do")]) }
        if steps.count > 1 || steps[0].agent != lead.id {
            let list = steps.enumerated().map { i, s in
                "\(i + 1). \(team.first { $0.id == s.agent }?.name ?? s.agent)\(s.readOnly ? " (chỉ đọc)" : ""): \(s.prompt)"
            }.joined(separator: "\n")
            let go = await withCheckedContinuation { (cont: CheckedContinuation<Bool, Never>) in
                self.ask = RoasterAsk(title: "\(lead.name) đề nghị chia việc thành \(steps.count) bước:", detail: list,
                                      options: [("go", "Chạy", "allow_once"), ("stop", "Thôi", "reject_once")]) { cont.resume(returning: $0 == "go") }
                tick += 1
            }
            guard go else { note("Đã dừng trước khi chạy."); return nil }
        }
        return Flow(id: "auto-run", name: "", steps: steps)
    }

    /// Chạy luồng tuần tự cho một yêu cầu. Dừng ngay khi một bước hỏng, bị huỷ, hoặc người dùng không duyệt ở cửa.
    func run(_ chosen: Flow, _ q: String, files: [RoasterAttachment]) async {
        var flow = chosen
        if chosen.id == FlowStore.auto.id {
            guard let routed = await route(q) else { return }
            flow = routed
        }
        var previous = ""
        let n = flow.steps.count
        for (i, step) in flow.steps.enumerated() {
            guard let kind = AgentKind.all.first(where: { $0.id == step.agent }) else { note("Bước \(i + 1): agent “\(step.agent)” không còn — sửa lại luồng."); return }
            items.append(RoasterItem(kind: .step, text: n == 1 ? kind.name : "Bước \(i + 1)/\(n) · \(kind.name)" + (step.role == "custom" ? "" : " · \(FlowRole.label(step))")))
            tick += 1
            guard let a = await member(kind, readOnly: step.readOnly) else { return }
            let from = items.count
            var text = FlowRole.prompt(step) + "\n\nYêu cầu của người dùng: " + q
            if !previous.isEmpty { text += "\n\nKết quả bước trước:\n" + previous }
            do {
                let why = try await a.prompt(text, context: frame(), attachments: i == 0 ? files.compactMap { $0.block(images: a.takesImages) } : [])
                closeWork()
                guard why == "end_turn" else { note(why == "cancelled" ? "Đã dừng luồng." : "\(kind.name) dừng: \(why)"); return }
            } catch {
                note("Lỗi ở bước \(i + 1): \(error.localizedDescription)")
                return
            }
            let out = items[from...].filter { $0.kind == .agent }.map(\.text).joined(separator: "\n\n")
            if !out.isEmpty { previous = out }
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

/// Bảng sửa luồng: kéo để đổi thứ tự bước; mỗi bước chọn agent (agent chưa cài hiện mờ), vai, chỉ đọc, chờ duyệt.
struct FlowEditor: View {
    @State var flow: Flow
    /// Lưu ⇒ luồng vừa lưu (chọn dùng luôn); xoá ⇒ nil.
    let done: (Flow?) -> Void
    @Environment(\.dismiss) private var dismiss
    private var exists: Bool { FlowStore.all.contains { $0.id == flow.id } }
    private var valid: Bool {
        !flow.name.trimmingCharacters(in: .whitespaces).isEmpty && !flow.steps.isEmpty
            && flow.steps.allSatisfy { $0.role != "custom" || !$0.prompt.trimmingCharacters(in: .whitespaces).isEmpty }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(exists ? "Sửa luồng" : "Luồng mới").font(.t16)
            TextField("Tên luồng (vd Kế hoạch → Làm → Rà lại)", text: $flow.name).textFieldStyle(.roundedBorder)
            List {
                ForEach($flow.steps) { $step in
                    VStack(alignment: .leading, spacing: 6) {
                        HStack(spacing: 8) {
                            Image(systemName: "line.3.horizontal").foregroundStyle(.tertiary)
                            Text("\((flow.steps.firstIndex { $0.id == step.id } ?? 0) + 1)").font(.t12m).foregroundStyle(.secondary).frame(width: 14)
                            Picker("", selection: $step.agent) {
                                ForEach(AgentKind.all) { k in
                                    if AgentCheck.available(k) { Text(k.name).tag(k.id) } else { Text("\(k.name) — chưa cài").tag(k.id).disabled(true) }
                                }
                            }
                            .labelsHidden().frame(width: 170)
                            Picker("", selection: $step.role) {
                                ForEach(FlowRole.all, id: \.0) { Text($0.1).tag($0.0) }
                            }
                            .labelsHidden().frame(width: 130)
                            Toggle("Chỉ đọc", isOn: $step.readOnly).toggleStyle(.checkbox)
                                .help("Bước này chỉ đọc và nghĩ: mọi lời xin phép đụng tới máy bị từ chối")
                            Toggle("Chờ duyệt", isOn: $step.gate).toggleStyle(.checkbox)
                                .help("Xong bước này thì dừng, bạn bấm Làm tiếp mới sang bước sau")
                            Spacer(minLength: 0)
                            Button { flow.steps.removeAll { $0.id == step.id } } label: { Image(systemName: "minus.circle") }
                                .buttonStyle(.borderless).disabled(flow.steps.count <= 1)
                        }
                        if step.role == "custom" {
                            TextField("Lời dặn cho bước này", text: $step.prompt, axis: .vertical).lineLimit(1...4).textFieldStyle(.roundedBorder)
                                .padding(.leading, 38)
                        }
                    }
                    .padding(.vertical, 3)
                }
                .onMove { flow.steps.move(fromOffsets: $0, toOffset: $1) }
            }
            .frame(height: 230)
            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Color.hairline))
            HStack {
                Button("Thêm bước", systemImage: "plus") { flow.steps.append(FlowStep(agent: flow.steps.last?.agent ?? "claude", role: "do")) }
                    .disabled(flow.steps.count >= 10)
                Text("Các bước chạy lần lượt từ trên xuống; kết quả bước trước đưa cho bước sau. Kéo để đổi thứ tự.")
                    .font(.t12).foregroundStyle(.secondary)
            }
            HStack {
                if exists {
                    Button("Xoá luồng", role: .destructive) {
                        FlowStore.save(FlowStore.all.filter { $0.id != flow.id })
                        done(nil); dismiss()
                    }
                }
                Spacer()
                Button("Huỷ") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Lưu và dùng") {
                    var list = FlowStore.all
                    if let i = list.firstIndex(where: { $0.id == flow.id }) { list[i] = flow } else { list.append(flow) }
                    FlowStore.save(list)
                    done(flow); dismiss()
                }
                .keyboardShortcut(.defaultAction).disabled(!valid)
            }
        }
        .padding(20).frame(width: 720)
    }
}
#endif
