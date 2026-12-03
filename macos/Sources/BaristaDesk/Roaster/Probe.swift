#if ROASTER && os(macOS)
import Foundation

/// dev: `BaristaDesk --roaster-probe [claude|codex] "câu hỏi"` — chạy một lượt không cửa sổ, in cập nhật ra màn hình (kiểm bắt tay ACP).
/// Agent xin phép việc gì thì TỪ CHỐI (không có người để hỏi).
enum RoasterProbe {
    @MainActor
    static func run(kind: AgentKind, question: String) async -> Bool {
        let cwd = FileManager.default.temporaryDirectory
        do {
            let agent = try ACPAgent(kind: kind, cwd: cwd)
            defer { agent.stop() }
            agent.onUpdate = { u in
                let k = u["sessionUpdate"] as? String ?? "?"
                let text = (u["content"] as? [String: Any])?["text"] as? String
                print("[\(k)] \(text ?? (u["title"] as? String ?? ""))")
            }
            agent.onPermission = { title, _, options, answer in
                print("[xin phép] \(title) — \(options.map(\.1).joined(separator: " / ")) ⇒ từ chối")
                answer(options.first { $0.2.hasPrefix("reject") }?.0)
            }
            try await agent.open(cwd: cwd, mcp: [])
            print("phiên \(agent.sessionId), nhận MCP http: \(agent.mcpHTTP)")
            print("dừng: \(try await agent.prompt(question))")
            return true
        } catch {
            print("LỖI: \(error.localizedDescription)")
            return false
        }
    }
}
#endif
