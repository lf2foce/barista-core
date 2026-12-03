#if ROASTER && os(macOS)
import AppKit
import CryptoKit
import Foundation
import Network
import Security

/// Lấy token MCP của Barista cho agent chạy tại máy (ADR 0275): đúng đường OAuth mà ứng dụng AI bên ngoài đi (ADR 0093) — đăng ký client, mở trình
/// duyệt để NGƯỜI DÙNG đồng ý trên web Barista, nhận mã ở cổng 127.0.0.1, đổi lấy token. Token gắn người + công ty, phạm vi đọc + soạn đề xuất:
/// agent không có đường ghi thẳng, lệnh chỉ chạy khi người bấm Xác nhận trong Barista. Token chỉ giữ trong bộ nhớ (thoát app là hết).
enum BaristaLink {
    /// Mục ``mcpServers`` kiểu http cho ``session/new``.
    static func server(base: URL, token: String) -> [String: Any] {
        ["type": "http", "name": "barista", "url": base.appending(path: "mcp").absoluteString,
         "headers": [["name": "Authorization", "value": "Bearer \(token)"]]]
    }

    /// Thứ cần giữ để dùng lại + gia hạn: lưu ở Keychain của người dùng (không ghi tệp, không ghi log).
    struct Grant: Codable {
        var access: String
        var refresh: String
        var clientId: String
        var tokenURL: URL
        var expires: Date
    }

    private static func account(_ base: URL) -> String { base.absoluteString }
    private static let service = "com.phenau.barista.roaster"

    /// Đọc Keychain MỘT lần mỗi lần mở app rồi giữ trong bộ nhớ — mỗi lần đọc là một lần macOS có thể hỏi người dùng.
    private static var memo: [String: Grant?] = [:]

    static func saved(base: URL) -> Grant? {
        if let hit = memo[account(base)] { return hit }
        let g = read(base: base)
        memo[account(base)] = g
        return g
    }

    private static func read(base: URL) -> Grant? {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: account(base),
                                kSecReturnData as String: true, kSecMatchLimit as String: kSecMatchLimitOne]
        var out: AnyObject?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let d = out as? Data else { return nil }
        return try? JSONDecoder().decode(Grant.self, from: d)
    }

    static func save(_ g: Grant?, base: URL) {
        memo[account(base)] = g
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: account(base)]
        SecItemDelete(q as CFDictionary)
        guard let g, let d = try? JSONEncoder().encode(g) else { return }
        SecItemAdd(q.merging([kSecValueData as String: d]) { $1 } as CFDictionary, nil)
    }

    /// Token còn hạn (gia hạn bằng refresh token khi còn dưới 10 phút). Không gia hạn được ⇒ nil: người dùng nối lại.
    @MainActor
    static func fresh(base: URL) async -> Grant? {
        guard var g = saved(base: base) else { return nil }
        if g.expires.timeIntervalSinceNow > 600 { return g }
        var req = URLRequest(url: g.tokenURL)
        req.httpMethod = "POST"
        req.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        var form = URLComponents()
        form.queryItems = [.init(name: "grant_type", value: "refresh_token"), .init(name: "refresh_token", value: g.refresh), .init(name: "client_id", value: g.clientId)]
        req.httpBody = Data((form.percentEncodedQuery ?? "").utf8)
        guard let r = try? await json(req), let access = r["access_token"] as? String else {
            save(nil, base: base)
            return nil
        }
        g.access = access
        g.refresh = r["refresh_token"] as? String ?? g.refresh
        g.expires = Date().addingTimeInterval(r["expires_in"] as? Double ?? 3600)
        save(g, base: base)
        return g
    }

    /// Nối lần đầu: người dùng đồng ý trên trình duyệt.
    @MainActor
    static func connect(base: URL) async throws -> Grant {
        let meta = try await json(URLRequest(url: base.appending(path: ".well-known/oauth-authorization-server")))
        guard let register = (meta["registration_endpoint"] as? String).flatMap(URL.init(string:)),
              let authorize = (meta["authorization_endpoint"] as? String).flatMap(URL.init(string:)),
              let tokenURL = (meta["token_endpoint"] as? String).flatMap(URL.init(string:)) else {
            throw ACPError(message: "Máy chủ Barista không công bố cửa nối ứng dụng AI")
        }
        let catcher = Callback()
        defer { catcher.close() }
        let redirect = "http://127.0.0.1:\(try await catcher.listen())/callback"

        var reg = URLRequest(url: register)
        reg.httpMethod = "POST"
        reg.setValue("application/json", forHTTPHeaderField: "Content-Type")
        reg.httpBody = try JSONSerialization.data(withJSONObject: [
            "client_name": "Barista Roaster", "redirect_uris": [redirect], "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"], "token_endpoint_auth_method": "none", "scope": "read propose",
        ])
        guard let clientId = try await json(reg)["client_id"] as? String else { throw ACPError(message: "Barista từ chối đăng ký Roaster") }

        let verifier = random(), state = random()
        let challenge = Data(SHA256.hash(data: Data(verifier.utf8))).base64url
        var parts = URLComponents(url: authorize, resolvingAgainstBaseURL: false)!
        parts.queryItems = [
            .init(name: "response_type", value: "code"), .init(name: "client_id", value: clientId), .init(name: "redirect_uri", value: redirect),
            .init(name: "scope", value: "read propose"), .init(name: "state", value: state),
            .init(name: "code_challenge", value: challenge), .init(name: "code_challenge_method", value: "S256"),
        ]
        NSWorkspace.shared.open(parts.url!)
        let code = try await catcher.code(state: state)

        var ex = URLRequest(url: tokenURL)
        ex.httpMethod = "POST"
        ex.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        var form = URLComponents()
        form.queryItems = [
            .init(name: "grant_type", value: "authorization_code"), .init(name: "code", value: code), .init(name: "redirect_uri", value: redirect),
            .init(name: "client_id", value: clientId), .init(name: "code_verifier", value: verifier),
        ]
        ex.httpBody = Data((form.percentEncodedQuery ?? "").utf8)
        let r = try await json(ex)
        guard let token = r["access_token"] as? String else { throw ACPError(message: "Không đổi được mã lấy token Barista") }
        let g = Grant(access: token, refresh: r["refresh_token"] as? String ?? "", clientId: clientId, tokenURL: tokenURL,
                      expires: Date().addingTimeInterval(r["expires_in"] as? Double ?? 3600))
        save(g, base: base)
        return g
    }

    private static func json(_ req: URLRequest) async throws -> [String: Any] {
        let (data, resp) = try await URLSession.shared.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code), let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw ACPError(message: "Barista trả \(code) ở \(req.url?.path ?? "")")
        }
        return obj
    }

    private static func random() -> String {
        Data((0..<32).map { _ in UInt8.random(in: 0...255) }).base64url
    }
}

/// Nghe MỘT lượt ở 127.0.0.1 (chỉ máy này, cổng do hệ điều hành cấp), nhận ``/callback?code=…&state=…``. Mọi thứ chạy trên hàng đợi chính.
private final class Callback {
    private var listener: NWListener?
    private var found: Result<String, Error>?
    private var waiter: ((Result<String, Error>) -> Void)?
    private var expected = ""

    func close() {
        listener?.cancel()
        listener = nil
    }

    @MainActor
    func listen() async throws -> UInt16 {
        let params = NWParameters.tcp
        params.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        let l = try NWListener(using: params)
        listener = l
        l.newConnectionHandler = { [weak self] conn in
            conn.start(queue: .main)
            conn.receive(minimumIncompleteLength: 1, maximumLength: 8192) { data, _, _, _ in
                let line = String(data: data ?? Data(), encoding: .utf8)?.split(separator: "\r\n").first.map(String.init) ?? ""
                let path = line.split(separator: " ").dropFirst().first.map(String.init) ?? ""
                let items = URLComponents(string: "http://127.0.0.1" + path)?.queryItems ?? []
                let get = { (k: String) in items.first { $0.name == k }?.value }
                let ok = path.hasPrefix("/callback") && get("state") == self?.expected && get("code") != nil
                let body = ok ? "Đã nối Roaster với Barista. Bạn đóng thẻ này được rồi." : "Không nối được Roaster với Barista."
                let reply = "HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\nConnection: close\r\n\r\n" + body
                conn.send(content: Data(reply.utf8), completion: .contentProcessed { _ in conn.cancel() })
                guard path.hasPrefix("/callback") else { return }   // favicon… ⇒ bỏ qua, chờ tiếp
                self?.finish(ok ? .success(get("code")!) : .failure(ACPError(message: get("error_description") ?? "Bạn chưa đồng ý nối Roaster với Barista")))
            }
        }
        return try await withCheckedThrowingContinuation { (cont: CheckedContinuation<UInt16, Error>) in
            var done = false
            l.stateUpdateHandler = { s in
                guard !done else { return }
                if case .ready = s, let port = l.port?.rawValue { done = true; cont.resume(returning: port) }
                if case .failed(let e) = s { done = true; cont.resume(throwing: ACPError(message: "Không mở được cổng nhận mã: \(e.localizedDescription)")) }
            }
            l.start(queue: .main)
        }
    }

    private func finish(_ r: Result<String, Error>) {
        guard found == nil else { return }
        found = r
        waiter?(r)
        waiter = nil
    }

    /// Chờ người dùng đồng ý trên trình duyệt — tối đa 5 phút.
    @MainActor
    func code(state: String) async throws -> String {
        expected = state
        return try await withCheckedThrowingContinuation { (cont: CheckedContinuation<String, Error>) in
            if let found { return cont.resume(with: found) }
            waiter = { cont.resume(with: $0) }
            DispatchQueue.main.asyncAfter(deadline: .now() + 300) { [weak self] in
                self?.finish(.failure(ACPError(message: "Hết giờ chờ đồng ý trên trình duyệt")))
            }
        }
    }
}

private extension Data {
    var base64url: String {
        base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
    }
}
#endif
