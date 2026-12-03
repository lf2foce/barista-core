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

/// XƯỞNG LUỒNG: một bảng duy nhất để chọn / ghép luồng. Trái: các luồng (mẫu có sẵn + của mình). Phải: kéo agent ĐANG CÓ trên máy thả vào
/// danh sách bước (hoặc bấm để thêm), kéo bước để đổi thứ tự, mỗi bước chọn vai / chỉ đọc / chờ duyệt.
struct FlowStudio: View {
    /// Luồng người dùng bấm "Dùng luồng này".
    let use: (Flow) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var flows = FlowStore.all
    @State private var draft: Flow
    @State private var targeted = false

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
        withAnimation(.snappy(duration: 0.15)) { draft.steps.append(FlowStep(agent: agentId, role: agentId == "gemini" ? "image" : "do")) }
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
                    Text("Agent đang có trên máy — kéo thả xuống dưới, hoặc bấm để thêm").font(.t12).foregroundStyle(.secondary)
                    FlowRow(spacing: 6) {
                        ForEach(team) { k in
                            let ok = AgentCheck.available(k)
                            Button { add(k.id) } label: {
                                HStack(spacing: 5) {
                                    Circle().fill(ok ? Color.ok : Color.secondary.opacity(0.4)).frame(width: 6, height: 6)
                                    Text(ok ? k.name : "\(k.name) · chưa cài").font(.t12m)
                                }
                                .padding(.horizontal, 10).padding(.vertical, 6)
                                .background(Capsule().fill(Color.surface))
                                .overlay(Capsule().strokeBorder(Color.primary.opacity(0.14)))
                                .opacity(ok ? 1 : 0.5)
                            }
                            .buttonStyle(.plain).disabled(!ok)
                            .draggable(k.id)
                            .help(ok ? (FlowStore.strengths[k.id] ?? "Agent bạn tự thêm") : "Chưa cài trên máy này — cài và đăng nhập rồi mở lại bảng")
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
                                StepCard(step: $step, index: (draft.steps.firstIndex { $0.id == step.id } ?? 0) + 1, team: team) {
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
        .frame(width: 860, height: 520)
    }
}

/// Một bước trong xưởng: số thứ tự, agent, vai, hai công tắc; vai "Tự dặn" mở ô lời dặn.
private struct StepCard: View {
    @Binding var step: FlowStep
    let index: Int
    let team: [AgentKind]
    let remove: () -> Void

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
                .labelsHidden().frame(width: 150)
                Picker("", selection: $step.role) { ForEach(FlowRole.all, id: \.0) { Text($0.1).tag($0.0) } }
                    .labelsHidden().frame(width: 125)
                Toggle("Chỉ đọc", isOn: $step.readOnly).toggleStyle(.checkbox)
                    .help("Bước này chỉ đọc và nghĩ: mọi lời xin phép đụng tới máy bị từ chối")
                Toggle("Chờ duyệt", isOn: $step.gate).toggleStyle(.checkbox)
                    .help("Xong bước này thì dừng, bạn bấm Làm tiếp mới sang bước sau")
                Spacer(minLength: 0)
                Button(action: remove) { Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary) }.buttonStyle(.plain).help("Bỏ bước này")
            }
            if step.role == "custom" {
                TextField("Lời dặn cho bước này", text: $step.prompt, axis: .vertical).lineLimit(1...3).textFieldStyle(.roundedBorder).padding(.leading, 56)
            }
        }
        .padding(.horizontal, 10).padding(.vertical, 8)
        .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.surface))
        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Color.hairline))
        .onChange(of: step.role) { _, role in
            if role == "plan" || role == "review" { step.readOnly = true }   // hai vai này vốn chỉ đọc — bật sẵn, người dùng tắt được
        }
    }
}
#endif
