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

    /// Chạy luồng tuần tự cho một yêu cầu. Dừng ngay khi một bước hỏng, bị huỷ, hoặc người dùng không duyệt ở cửa.
    func run(_ flow: Flow, _ q: String, files: [RoasterAttachment]) async {
        var previous = ""
        let n = flow.steps.count
        for (i, step) in flow.steps.enumerated() {
            guard let kind = AgentKind.all.first(where: { $0.id == step.agent }) else { note("Bước \(i + 1): agent “\(step.agent)” không còn — sửa lại luồng."); return }
            items.append(RoasterItem(kind: .step, text: "Bước \(i + 1)/\(n) · \(kind.name) · \(FlowRole.label(step))"))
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
                    .disabled(flow.steps.count >= 6)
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
