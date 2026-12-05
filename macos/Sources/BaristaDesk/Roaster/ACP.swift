#if ROASTER && os(macOS)
import Foundation
import Security

/// ROASTER (ADR 0275) — phía KHÁCH của Agent Client Protocol: chạy một agent có sẵn trên máy (Claude Code, Codex…) như tiến trình con, nói JSON-RPC 2.0
/// qua stdin / stdout, mỗi thông điệp MỘT dòng. Roaster không tự làm agent: chỉ chuyển câu hỏi, vẽ lại cập nhật, và hỏi người dùng khi agent xin phép.
/// Chỉ có ở bản tải thẳng (cờ dựng ``ROASTER``) — bản App Store chạy trong sandbox, không được chạy tiến trình khác.
struct AgentKind: Identifiable, Hashable, Codable {
    var id: String
    var name: String
    var command: String   // chạy qua vỏ đăng nhập để có PATH của người dùng (node, npx)
    /// Biến môi trường thêm cho tiến trình agent (địa chỉ máy chủ model, tên model…) — KHÔNG chứa khoá.
    var env: [String: String] = [:]
    /// Tên biến môi trường mang KHOÁ (vd ANTHROPIC_AUTH_TOKEN): giá trị ở Keychain, chỉ đọc ra lúc chạy agent.
    var secretEnv = ""
    /// Cho agent điều khiển Chrome: Roaster đưa thêm máy chủ MCP Playwright (chạy tại máy) lúc mở phiên.
    var browser: Bool? = nil   // tuỳ chọn để tệp cấu hình cũ (không có khoá này) vẫn đọc được
    /// Giá model, USD cho 1 triệu token: [vào (không đệm), vào lấy từ bộ nhớ đệm, ra] — để Roaster tự tính tiền mỗi phiên. nil = chỉ hiện token.
    var price: [Double]? = nil

    static let claude = "exec npx -y @agentclientprotocol/claude-agent-acp"
    static let codex = "exec npx -y @agentclientprotocol/codex-acp"
    static let builtin = [
        AgentKind(id: "claude", name: "Claude Code", command: claude),
        AgentKind(id: "codex", name: "Codex", command: codex),
    ]
    static var all: [AgentKind] { builtin + AgentStore.custom }
    /// Chương trình phải có trên máy thì agent mới chạy được (từ đầu của lệnh chạy).
    var binary: String { command.replacingOccurrences(of: "exec ", with: "").split(separator: " ").first.map(String.init) ?? "" }
    var isBuiltin: Bool { Self.builtin.contains { $0.id == id } }
}

/// Agent NGƯỜI DÙNG tự thêm (model riêng: khoá API của mình, AI chạy tại máy…). Cấu hình là của MÁY + NGƯỜI này, không lên máy chủ Barista:
/// danh sách ở ``~/Library/Application Support/Barista/roaster-agents.json`` (sửa tay được), khoá ở Keychain.
enum AgentStore {
    private static let service = "com.phenau.barista.roaster.agent"
    static var file: URL {
        let dir = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appending(path: "Barista")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appending(path: "roaster-agents.json")
    }

    static var custom: [AgentKind] = {
        var list = (try? JSONDecoder().decode([AgentKind].self, from: Data(contentsOf: file))) ?? []
        // 04/12: Goose gọi DeepSeek là "custom_deepseek" — sửa agent đã lưu bằng tên cũ
        for i in list.indices where list[i].env["GOOSE_PROVIDER"] == "deepseek" { list[i].env["GOOSE_PROVIDER"] = "custom_deepseek" }
        for i in list.indices where list[i].price == nil { list[i].price = suggestedPrice(list[i].env["GOOSE_MODEL"] ?? "") }   // agent thêm trước khi có giá
        return list
    }()

    static func save(_ list: [AgentKind]) {
        custom = list
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        if let d = try? enc.encode(list) { try? d.write(to: file, options: .atomic) }
    }

    private static func query(_ id: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: id]
    }

    static func secret(_ id: String) -> String {
        var out: AnyObject?
        let q = query(id).merging([kSecReturnData as String: true, kSecMatchLimit as String: kSecMatchLimitOne]) { $1 }
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let d = out as? Data else { return "" }
        return String(data: d, encoding: .utf8) ?? ""
    }

    static func setSecret(_ id: String, _ value: String) {
        SecItemDelete(query(id) as CFDictionary)
        guard !value.isEmpty else { return }
        SecItemAdd(query(id).merging([kSecValueData as String: Data(value.utf8)]) { $1 } as CFDictionary, nil)
    }

    /// MODEL BẰNG KHOÁ API: khoá API chỉ là quyền gọi một MODEL — muốn model đó tìm web, điều khiển Chrome, đọc tệp, dùng công cụ Barista thì cần một
    /// "bộ máy agent" chạy nó. Roaster dùng GOOSE (agent đa năng mã nguồn mở, Apache-2.0, nói chuẩn ACP) và giấu nó đi: người dùng chọn nhà cung cấp +
    /// dán khoá + chọn model + bật / tắt từng quyền. (provider của Goose, tên hiện, biến mang khoá — "" = không cần khoá, model gợi ý)
    /// Giá gợi ý (USD / 1 triệu token: vào không đệm, vào có đệm, ra) — theo trang giá DeepSeek đọc ngày 04/12/2026, lấy mức GIỜ CAO ĐIỂM (cao hơn
    /// giờ thấp điểm) để ước tính không bị thấp. Giá đổi theo thời gian: người dùng sửa được trong bảng thêm model; model khác ⇒ nil (tự nhập).
    static func suggestedPrice(_ model: String) -> [Double]? {
        switch model {
        case "deepseek-flash": [0.3, 0.006, 1.2]
        case "deepseek-v4-pro": [1.32, 0.044, 3.96]
        default: nil
        }
    }

    static let apiProviders: [(String, String, String, [String])] = [
        ("custom_deepseek", "DeepSeek", "DEEPSEEK_API_KEY", ["deepseek-flash", "deepseek-v4-pro"]),   // tên nhà cung cấp trong Goose (định nghĩa có sẵn)
        ("google", "Gemini (Google)", "GOOGLE_API_KEY", ["gemini-3-flash-preview", "gemini-3.1-pro-preview", "gemini-2.5-flash"]),
        ("openai", "OpenAI", "OPENAI_API_KEY", []),
        ("ollama", "AI chạy tại máy (Ollama)", "", ["qwen3", "gpt-oss"]),
    ]

    /// Agent cho một model API, chạy bằng Goose. ``shell``: bật phần mở rộng "developer" của Goose (chạy lệnh, sửa tệp bất kỳ) — mặc định TẮT;
    /// ``browser``: Roaster đưa thêm Playwright MCP để điều khiển Chrome. Cấu hình qua biến môi trường, không ghi tệp cấu hình của Goose.
    static func apiAgent(id: String, provider: String, model: String, name: String, shell: Bool, browser: Bool,
                         ollamaHost: String = "http://localhost:11434") -> AgentKind {
        var env = ["GOOSE_PROVIDER": provider, "GOOSE_MODEL": model,
                   "GOOSE_DISABLE_KEYRING": "1",          // khoá chỉ đi qua biến môi trường Roaster đưa (lấy từ Keychain của Roaster)
                   "GOOSE_MODE": "smart_approve"]         // việc rủi ro hỏi qua thẻ xin phép của Roaster
        if provider == "ollama" { env["OLLAMA_HOST"] = ollamaHost }
        return AgentKind(id: id, name: name, command: "exec goose acp" + (shell ? " --with-builtin developer" : ""), env: env,
                         secretEnv: apiProviders.first { $0.0 == provider }?.2 ?? "", browser: browser)
    }

    /// Máy chủ MCP Playwright (Microsoft) cho phiên — ghim phiên bản, chạy qua npx của máy. Không có npx ⇒ nil.
    static var playwright: [String: Any]? {
        let p = Process(), out = Pipe()
        p.executableURL = URL(fileURLWithPath: "/bin/zsh")
        p.arguments = ["-lc", "command -v npx"]
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return nil }
        p.waitUntilExit()
        let npx = String(data: out.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        guard npx.hasPrefix("/") else { return nil }
        return ["name": "chrome", "command": npx, "args": ["-y", "@playwright/mcp@0.0.86"], "env": [] as [Any]]
    }

}

/// Rút chữ hiển thị từ dữ liệu thô của agent (tham số / kết quả công cụ) — có trần độ dài, không bao giờ in cả tệp lớn.
enum ACPText {
    static func input(_ raw: Any?) -> String {
        guard let raw, !(raw is NSNull) else { return "" }
        if let d = raw as? [String: Any], let c = d["command"] as? String { return c }
        if let s = raw as? String { return String(s.prefix(2000)) }
        guard JSONSerialization.isValidJSONObject(raw),
              let data = try? JSONSerialization.data(withJSONObject: raw, options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]) else { return "" }
        return String((String(data: data, encoding: .utf8) ?? "").prefix(2000))
    }

    /// Tên công cụ agent gọi, gom từ mọi chỗ agent có thể ghi (``name``, ``title``, ``_meta``) — để nhận ra công cụ của Barista.
    static func toolName(_ u: [String: Any]) -> String {
        var s = (u["name"] as? String ?? "") + " " + (u["title"] as? String ?? "")
        if let meta = u["_meta"], JSONSerialization.isValidJSONObject(meta), let d = try? JSONSerialization.data(withJSONObject: meta) {
            s += " " + (String(data: d, encoding: .utf8) ?? "")
        }
        return s
    }

    static func output(content: Any?, raw: Any?) -> String {
        var parts: [String] = []
        for c in content as? [[String: Any]] ?? [] {
            switch c["type"] as? String {
            case "content": if let t = (c["content"] as? [String: Any])?["text"] as? String { parts.append(t) }
            case "diff": parts.append("Sửa \(c["path"] as? String ?? "tệp")")
            default: break
            }
        }
        if parts.isEmpty, let raw, !(raw is NSNull) { parts.append(raw as? String ?? input(raw)) }
        let s = parts.joined(separator: "\n")
        return s.count > 4000 ? String(s.prefix(4000)) + "\n… (đã cắt)" : s
    }
}

/// Một lựa chọn cấu hình agent khai cho phiên (model, mức suy nghĩ…) — chỉ kiểu "select".
struct ACPConfig: Identifiable {
    let id: String
    let name: String
    let category: String   // model | thought_level | mode | …
    var current: String
    let choices: [(String, String)]   // (giá trị, tên)

    var currentName: String { choices.first { $0.0 == current }?.1 ?? current }

    static func parse(_ raw: Any?) -> [ACPConfig] {
        (raw as? [[String: Any]] ?? []).compactMap { o in
            guard o["type"] as? String == "select", let id = o["id"] as? String else { return nil }
            var choices: [(String, String)] = []
            for c in o["options"] as? [[String: Any]] ?? [] {
                if let group = c["options"] as? [[String: Any]] {   // nhóm lựa chọn ⇒ trải phẳng
                    choices += group.compactMap { g in (g["value"] as? String).map { ($0, g["name"] as? String ?? $0) } }
                } else if let v = c["value"] as? String {
                    choices.append((v, c["name"] as? String ?? v))
                }
            }
            return ACPConfig(id: id, name: o["name"] as? String ?? id, category: o["category"] as? String ?? "",
                             current: o["currentValue"] as? String ?? "", choices: choices)
        }
    }
}

struct ACPError: LocalizedError {
    let message: String
    var code = 0
    var needsLogin: Bool { code == -32000 }   // auth_required
    var errorDescription: String? { message }
}

/// Mọi trạng thái chạm trên hàng đợi chính (trình đọc stdout đẩy từng dòng về đó).
final class ACPAgent {
    private let proc = Process()
    private let input = Pipe()
    private var buffer = Data()
    private var nextId = 1
    private var pending: [Int: (Result<[String: Any], Error>) -> Void] = [:]
    private(set) var lastStderr = ""
    private(set) var mcpHTTP = false
    private(set) var canList = false
    private(set) var canLoad = false
    private(set) var takesImages = false
    private(set) var sessionId = ""
    /// Chế độ làm việc agent khai (hỏi từng việc / tự sửa / lập kế hoạch…): (mã, tên, mô tả) + mã đang chọn. Agent không khai ⇒ rỗng.
    private(set) var modes: [(String, String, String)] = []
    private(set) var modeId = ""
    /// Model, mức suy nghĩ… agent cho chọn trong phiên (ACP ``configOptions``).
    private(set) var configs: [ACPConfig] = []

    var onUpdate: (([String: Any]) -> Void)?
    /// (tiêu đề việc, chi tiết — lệnh / tham số, các lựa chọn [(id, tên, loại)], trả lời bằng id hoặc nil = huỷ)
    var onPermission: ((String, String, [(String, String, String)], @escaping (String?) -> Void) -> Void)?
    /// Loại việc của lời xin phép gần nhất (ACP ToolKind: read | edit | delete | move | search | execute | fetch | …) — để vỏ tự duyệt theo mức.
    private(set) var askingKind = ""
    var onExit: ((String) -> Void)?

    convenience init(kind: AgentKind, cwd: URL) throws {
        var env = kind.env
        if !kind.secretEnv.isEmpty, case let key = AgentStore.secret(kind.id), !key.isEmpty { env[kind.secretEnv] = key }
        try self.init(command: kind.command, cwd: cwd, env: env)
    }

    init(command: String, cwd: URL, env: [String: String] = [:]) throws {
        let out = Pipe(), err = Pipe()
        proc.executableURL = URL(fileURLWithPath: "/bin/zsh")
        proc.arguments = ["-lc", command]
        proc.currentDirectoryURL = cwd
        if !env.isEmpty { proc.environment = ProcessInfo.processInfo.environment.merging(env) { $1 } }
        proc.standardInput = input
        proc.standardOutput = out
        proc.standardError = err
        out.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            guard !d.isEmpty else { return }
            DispatchQueue.main.async { self?.feed(d) }
        }
        err.fileHandleForReading.readabilityHandler = { [weak self] h in
            guard let s = String(data: h.availableData, encoding: .utf8), !s.isEmpty else { return }
            DispatchQueue.main.async { self?.lastStderr = String((self?.lastStderr ?? "").suffix(2000) + s) }
        }
        proc.terminationHandler = { [weak self] p in
            DispatchQueue.main.async {
                guard let self else { return }
                // chỉ kèm dòng lỗi cuối khi agent THOÁT LỖI; nhật ký thường của agent không phải thứ cho người dùng đọc
                let last = self.lastStderr.split(separator: "\n").last.map { String($0.prefix(200)) } ?? ""
                let why = p.terminationStatus == 0 || last.isEmpty ? "agent đã dừng" : "agent đã dừng (mã \(p.terminationStatus)): \(last)"
                self.dead = true
                for (_, done) in self.pending { done(.failure(ACPError(message: why))) }
                self.pending = [:]
                self.onExit?(why)
            }
        }
        try proc.run()
    }

    func stop() {
        if proc.isRunning { proc.terminate() }
    }

    private func feed(_ data: Data) {
        buffer.append(data)
        while let nl = buffer.firstIndex(of: 0x0A) {
            let line = buffer.subdata(in: buffer.startIndex..<nl)
            buffer.removeSubrange(buffer.startIndex...nl)
            guard !line.isEmpty, let msg = try? JSONSerialization.jsonObject(with: line) as? [String: Any] else { continue }
            handle(msg)
        }
    }

    private func handle(_ msg: [String: Any]) {
        if let method = msg["method"] as? String {
            let params = msg["params"] as? [String: Any] ?? [:]
            guard let id = msg["id"] else {   // thông báo
                if method == "session/update", let u = params["update"] as? [String: Any] { onUpdate?(u) }
                return
            }
            if method == "session/request_permission" {
                let call = params["toolCall"] as? [String: Any] ?? [:]
                let options = (params["options"] as? [[String: Any]] ?? []).map {
                    ($0["optionId"] as? String ?? "", $0["name"] as? String ?? "", $0["kind"] as? String ?? "")
                }
                askingKind = call["kind"] as? String ?? ""
                let ask = onPermission ?? { _, _, _, answer in answer(nil) }
                ask(call["title"] as? String ?? "Agent xin phép làm một việc", ACPText.input(call["rawInput"]), options) { [weak self] chosen in
                    let outcome: [String: Any] = chosen.map { ["outcome": "selected", "optionId": $0] } ?? ["outcome": "cancelled"]
                    self?.write(["jsonrpc": "2.0", "id": id, "result": ["outcome": outcome]])
                }
            } else {   // chưa khai năng lực fs / terminal nào ⇒ agent không được gọi; gọi thì từ chối rõ
                write(["jsonrpc": "2.0", "id": id, "error": ["code": -32601, "message": "Roaster chưa hỗ trợ \(method)"]])
            }
            return
        }
        guard let id = msg["id"] as? Int, let done = pending.removeValue(forKey: id) else { return }
        if let e = msg["error"] as? [String: Any] {
            // kèm "data" (lý do chi tiết agent gửi, vd "session already has active run") — chỉ "message" thường chỉ là "Invalid params"
            let detail = (e["data"] as? String).map { ": " + $0 } ?? ""
            done(.failure(ACPError(message: (e["message"] as? String ?? "agent báo lỗi") + detail, code: e["code"] as? Int ?? 0)))
        } else {
            done(.success(msg["result"] as? [String: Any] ?? [:]))
        }
    }

    private func write(_ obj: [String: Any]) {
        guard var d = try? JSONSerialization.data(withJSONObject: obj) else { return }   // JSONSerialization không xuống dòng ⇒ đúng khung một dòng
        d.append(0x0A)
        try? input.fileHandleForWriting.write(contentsOf: d)
    }

    /// Tiến trình đã kết thúc ⇒ mọi lời gọi sau báo lỗi NGAY (ghi vào ống của tiến trình chết thì không bao giờ có trả lời — lời gọi sẽ treo mãi).
    private var dead = false

    @MainActor
    func call(_ method: String, _ params: [String: Any]) async throws -> [String: Any] {
        guard !dead, proc.isRunning else { throw ACPError(message: "agent đã dừng") }
        let id = nextId
        nextId += 1
        return try await withCheckedThrowingContinuation { cont in
            pending[id] = { cont.resume(with: $0) }
            write(["jsonrpc": "2.0", "id": id, "method": method, "params": params])
        }
    }

    private var cwd = ""
    /// Cách đăng nhập agent khai lúc bắt tay — dùng khi mở phiên báo "cần đăng nhập".
    private(set) var authMethods: [[String: Any]] = []

    /// Đăng nhập kiểu agent tự lo (mở trình duyệt). Trả false khi agent chỉ có kiểu đăng nhập trong cửa sổ dòng lệnh.
    @MainActor
    func login() async throws -> Bool {
        guard let m = authMethods.first(where: { ($0["type"] as? String ?? "agent") == "agent" }), let id = m["id"] as? String else { return false }
        _ = try await call("authenticate", ["methodId": id])
        return true
    }

    /// Tham số thêm để chạy agent ở chế độ đăng nhập trong cửa sổ dòng lệnh (nếu agent khai kiểu đó).
    var terminalLoginArgs: [String]? {
        authMethods.first { $0["type"] as? String == "terminal" }.map { $0["args"] as? [String] ?? [] }
    }
    private var mcp: [[String: Any]] = []

    /// Bắt tay + mở phiên. ``mcp``: máy chủ MCP kiểu http đưa cho agent (Barista) — chỉ gửi khi agent khai nhận http.
    @MainActor
    func open(cwd: URL, mcp: [[String: Any]]) async throws {
        self.cwd = cwd.path
        let hello = try await call("initialize", [
            "protocolVersion": 1,
            "clientCapabilities": [:] as [String: Any],
            "clientInfo": ["name": "barista-roaster", "title": "Barista Roaster", "version": "0.1"],
        ])
        authMethods = hello["authMethods"] as? [[String: Any]] ?? []
        let caps = hello["agentCapabilities"] as? [String: Any] ?? [:]
        mcpHTTP = ((caps["mcpCapabilities"] as? [String: Any])?["http"] as? Bool) ?? false
        canLoad = caps["loadSession"] as? Bool ?? false
        takesImages = (caps["promptCapabilities"] as? [String: Any])?["image"] as? Bool ?? false
        canList = (caps["sessionCapabilities"] as? [String: Any])?["list"] != nil
        self.mcp = mcp.filter { $0["type"] as? String != "http" || mcpHTTP }
        try await newSession()
    }

    @MainActor
    func newSession() async throws {
        let s = try await call("session/new", ["cwd": cwd, "mcpServers": mcp])
        sessionId = s["sessionId"] as? String ?? ""
        readModes(s)
    }

    @MainActor
    func setConfig(_ id: String, _ value: String) async throws {
        let r = try await call("session/set_config_option", ["sessionId": sessionId, "configId": id, "value": value])
        if r["configOptions"] != nil { configs = ACPConfig.parse(r["configOptions"]) }
    }

    func noteConfigs(_ raw: Any?) { configs = ACPConfig.parse(raw) }

    private func readModes(_ r: [String: Any]) {
        if r["configOptions"] != nil { configs = ACPConfig.parse(r["configOptions"]) }
        guard let m = r["modes"] as? [String: Any] else { return }
        modes = (m["availableModes"] as? [[String: Any]] ?? []).compactMap {
            guard let id = $0["id"] as? String else { return nil }
            return (id, $0["name"] as? String ?? id, $0["description"] as? String ?? "")
        }
        modeId = m["currentModeId"] as? String ?? modeId
    }

    @MainActor
    func setMode(_ id: String) async throws {
        _ = try await call("session/set_mode", ["sessionId": sessionId, "modeId": id])
        modeId = id
    }

    func noteMode(_ id: String) { modeId = id }

    /// Các phiên cũ agent còn giữ trên máy, MỌI thư mục: (mã, tiêu đề, lần cuối, thư mục) — agent lưu phiên theo thư mục làm việc. Không hỗ trợ ⇒ [].
    @MainActor
    func sessions() async -> [(String, String, String, String)] {
        guard canList, let r = try? await call("session/list", [:]) else { return [] }
        return (r["sessions"] as? [[String: Any]] ?? []).compactMap {
            guard let id = $0["sessionId"] as? String else { return nil }
            return (id, $0["title"] as? String ?? "", $0["updatedAt"] as? String ?? "", $0["cwd"] as? String ?? cwd)
        }
    }

    var folder: String { cwd }

    /// Mở lại một phiên (ở đúng thư mục của phiên đó): agent PHÁT LẠI lịch sử qua ``session/update`` rồi mới trả lời.
    @MainActor
    func load(_ id: String, cwd dir: String) async throws {
        let r = try await call("session/load", ["sessionId": id, "cwd": dir, "mcpServers": mcp])
        cwd = dir
        sessionId = id
        readModes(r)
    }

    @MainActor
    func prompt(_ text: String, context: String = "", attachments: [[String: Any]] = []) async throws -> String {
        var blocks: [[String: Any]] = [["type": "text", "text": text]] + attachments
        if !context.isEmpty { blocks.append(["type": "text", "text": context]) }
        let r = try await call("session/prompt", ["sessionId": sessionId, "prompt": blocks])
        return r["stopReason"] as? String ?? ""
    }

    func cancel() {
        write(["jsonrpc": "2.0", "method": "session/cancel", "params": ["sessionId": sessionId]])
    }
}
#endif
