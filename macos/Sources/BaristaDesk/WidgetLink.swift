import Foundation
import Security

/// Kho khoá của app (không để ở UserDefaults — file thường đọc được). iPhone: widget cùng nhóm khoá với app nên đọc được.
enum Keychain {
    struct Locked: Error {}   // máy đang khoá: có khoá nhưng chưa đọc được

    private static func query(_ account: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "vn.barista.desk", kSecAttrAccount as String: account]
    }

    static func load(_ account: String) throws -> Data? {
        var out: AnyObject?
        switch SecItemCopyMatching(query(account).merging([kSecReturnData as String: true]) { $1 } as CFDictionary, &out) {
        case errSecSuccess: return out as? Data
        case errSecItemNotFound: return nil
        default: throw Locked()
        }
    }

    static func save(_ account: String, _ data: Data) {
        delete(account)
        SecItemAdd(query(account).merging([kSecValueData as String: data, kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly]) { $1 } as CFDictionary, nil)
    }

    static func delete(_ account: String) { SecItemDelete(query(account) as CFDictionary) }
}

/// Mã phiên đăng nhập.
enum SessionStore {
    static func load() -> String? { (try? Keychain.load("session")).flatMap { String(data: $0, encoding: .utf8) } }
    static func save(_ token: String) { Keychain.save("session", Data(token.utf8)) }
    static func delete() { Keychain.delete("session") }
}

/// Thứ widget cần để tự đọc số: máy chủ, công ty đang mở, các số người này xem được. App ghi mỗi lần tải danh sách ứng dụng, xoá khi đăng xuất.
struct WidgetLink: Codable, Equatable {
    struct Tile: Codable, Hashable {
        let app, appTitle, query, title: String
        let wide: Bool
        let tint: String?
    }
    struct SignedOut: Error {}

    let base: URL
    let tenant, email: String
    let tiles: [Tile]

    static func load() throws -> WidgetLink? { try Keychain.load("widget").flatMap { try? JSONDecoder().decode(WidgetLink.self, from: $0) } }
    func save() { if let d = try? JSONEncoder().encode(self) { Keychain.save("widget", d) } }
    static func delete() { Keychain.delete("widget") }

    /// Bấm widget ⇒ app mở đúng ứng dụng đó.
    static func url(_ app: String) -> URL? { URL(string: "barista://app/\(app)") }
    static func app(_ url: URL) -> String? { url.scheme == "barista" && url.host() == "app" ? url.lastPathComponent : nil }

    /// Cùng truy vấn, cùng phiên với app: máy chủ quyết quyền như mọi lần đọc.
    func read(_ tile: Tile) async throws -> GlanceData {
        struct Envelope: Decodable { let output: GlanceData }
        var req = URLRequest(url: base.appending(path: "/v1/queries/\(tile.query)"))
        req.httpMethod = "POST"
        req.timeoutInterval = 20
        if let token = try Keychain.load("session") {
            req.setValue("Bearer \(String(decoding: token, as: UTF8.self))", forHTTPHeaderField: "Authorization")
        } else {
            req.setValue(email, forHTTPHeaderField: "X-Dev-User")
        }
        req.setValue(tenant, forHTTPHeaderField: "X-Tenant-Id")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = Data("{}".utf8)
        let (data, resp) = try await URLSession.shared.data(for: req)
        if let code = (resp as? HTTPURLResponse)?.statusCode, code == 401 || code == 403 { throw SignedOut() }
        return try JSONDecoder().decode(Envelope.self, from: data).output
    }
}
