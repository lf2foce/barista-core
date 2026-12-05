#if os(macOS)
import SwiftUI

/// CÀI ĐẶT — một chỗ cho mọi thứ cấu hình, kiểu Cài đặt hệ thống của macOS: cột trái là các ngăn (có ô tìm), bên phải là nội dung ngăn.
/// Bản đầu (bố cục để thử, chưa phải thiết kế cuối): MÀN và QUYỀN vẫn do máy chủ trả trong manifest — ở đây chỉ XẾP lại các màn đang có vào ngăn.
/// Bảng xếp (``SettingsLayout``) tạm nằm ở app; khi bố cục chốt, cách phân ngăn chuyển về máy chủ (màn tự khai mình là cấu hình + thuộc ngăn nào)
/// để web / iPhone vẽ cùng một thứ. Không có màn nào bị gỡ khỏi menu cũ ở bản này.
struct SettingsPane: Identifiable, Hashable {
    enum Section: String { case mine = "Của tôi", company = "Công ty", byArea = "Theo phân hệ" }
    let id: String
    let section: Section
    let title: String
    let symbol: String
    var screens: [ScreenSpec] = []
    static func == (a: Self, b: Self) -> Bool { a.id == b.id }
    func hash(into h: inout Hasher) { h.combine(id) }
}

enum SettingsLayout {
    /// Ngăn của phần CÔNG TY: (mã, tên, biểu tượng, nhóm của màn Quản trị vào thẳng ngăn này, chữ trong TÊN màn kéo màn về ngăn này — ưu tiên hơn nhóm).
    static let company: [(String, String, String, [String], [String])] = [
        ("company", "Hồ sơ công ty", "building.2", ["Công ty"], ["múi giờ", "quốc gia", "trên giấy tờ"]),
        ("people", "Người & quyền", "person.2", ["Người & quyền", "Nhân sự"], []),
        ("packs", "Gói & kết nối", "shippingbox", ["Gói & ứng dụng"], ["kết nối", "ứng dụng"]),
        ("ai", "Trợ lý AI", "sparkles", ["Trợ lý AI"], ["trợ lý", "kỹ năng"]),
        ("auto", "Tự động hoá", "bolt.badge.clock", [], ["việc tự chạy", "luật tự động"]),
        ("data", "Dữ liệu", "tablecells", ["Nhập liệu"], ["trường riêng", "từ vựng", "nhập", "ghi trùng", "sức khoẻ dữ liệu"]),
        ("ops", "Nhật ký & vận hành", "list.bullet.rectangle", ["Hệ thống", "Đưa vào dùng"], []),
        ("update", "Cập nhật phần mềm", "arrow.triangle.2.circlepath", [], ["bản cài"]),   // màn "Bản cài" (ADR 0278): bản đang chạy, bản mới, nút Cập nhật
    ]
    /// Phân hệ quản trị của manifest (màn của chúng thuộc phần Công ty); phân hệ khác chỉ góp các màn CẤU HÌNH vào "Theo phân hệ".
    static let adminAreas: Set<String> = ["admin", "plugins"]
    /// Màn nghiệp vụ nào là CẤU HÌNH (chứ không phải nơi làm việc hằng ngày): nhận theo đầu tên — luật, mẫu, danh mục. Hàng chờ, bảng dữ liệu đang
    /// chạy, màn xử lý lỗi KHÔNG vào đây (người dùng vào đó để làm việc).
    static let configPrefixes = ["loại ", "mẫu ", "chính sách", "chặng ", "lý do ", "vai ", "ngày làm việc", "chia lead", "kệ &", "người & phòng"]

    static func fold(_ s: String) -> String { s.lowercased().replacingOccurrences(of: "đ", with: "d").folding(options: .diacriticInsensitive, locale: nil) }

    static func panes(_ manifest: Manifest?) -> [SettingsPane] {
        var out = [SettingsPane(id: "me", section: .mine, title: "Tài khoản & kết nối", symbol: "person.crop.circle"),
                   SettingsPane(id: "assistant", section: .mine, title: "Trợ lý của tôi", symbol: "bubble.left.and.text.bubble.right")]
        guard let manifest else { return out }
        var buckets: [String: [ScreenSpec]] = [:]
        for ws in manifest.workspaces where adminAreas.contains(ws.key) {
            for s in ws.screens {
                let name = s.title.lowercased()
                let byName = company.first { $0.4.contains { name.contains($0) } }?.0
                let byGroup = company.first { $0.3.contains(s.group) }?.0
                buckets[byName ?? byGroup ?? "ops", default: []].append(s)   // không khớp gì ⇒ "Nhật ký & vận hành": không màn nào bị rơi mất
            }
        }
        for (id, title, symbol, _, _) in company {
            if let screens = buckets[id], !screens.isEmpty { out.append(SettingsPane(id: id, section: .company, title: title, symbol: symbol, screens: screens)) }
        }
        for ws in manifest.workspaces where !adminAreas.contains(ws.key) {
            let config = ws.screens.filter { s in configPrefixes.contains { s.title.lowercased().hasPrefix($0) } }
            if !config.isEmpty { out.append(SettingsPane(id: "ws:" + ws.key, section: .byArea, title: ws.title, symbol: ws.icon, screens: config)) }
        }
        return out
    }
}

struct SettingsView: View {
    @Environment(Desk.self) private var desk
    @State private var selected = ProcessInfo.processInfo.environment["BARISTA_SETTINGS_PANE"] ?? "me"   // biến môi trường: chỉ để chụp nghiệm thu
    @State private var search = ""
    @State private var opened: ScreenSpec?
    @FocusState private var searching: Bool

    private var panes: [SettingsPane] { SettingsLayout.panes(desk.manifest) }
    private var hits: [(SettingsPane, ScreenSpec)] {
        let q = SettingsLayout.fold(search.trimmingCharacters(in: .whitespaces))
        guard !q.isEmpty else { return [] }
        return panes.flatMap { p in p.screens.filter { SettingsLayout.fold($0.title).contains(q) }.map { (p, $0) } }
    }

    /// Từ khoá của các ngăn do app vẽ (không có màn máy chủ để tìm theo tên).
    private static let nativeWords = ["me": "tai khoan ket noi may chu cong ty vai dang xuat doi vai doi cong ty doi",
                                      "assistant": "tro ly cua toi mac dinh tai may barista agent khoa api luong model"]
    private var nativeHits: [SettingsPane] {
        let q = SettingsLayout.fold(search.trimmingCharacters(in: .whitespaces))
        guard !q.isEmpty else { return [] }
        return panes.filter { p in p.section == .mine && (SettingsLayout.fold(p.title).contains(q) || (Self.nativeWords[p.id] ?? "").contains(q)) }
    }

    var body: some View {
        HStack(spacing: 0) {
            sidebar.frame(width: 250)
            Rectangle().fill(Color.hairline).frame(width: 1)
            detail.frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .background(Color.canvas)
        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Color.primary.opacity(0.15)))
        .shadow(color: .black.opacity(0.3), radius: 30, y: 10)
        .onExitCommand { close() }
    }

    private func close() { withAnimation(.snappy(duration: 0.2)) { desk.showSettings = false } }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass").font(.system(size: 12)).foregroundStyle(.secondary)
                TextField("Tìm cài đặt", text: $search).textFieldStyle(.plain).font(.t14).focused($searching)
                if !search.isEmpty { Button { search = "" } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary) }.buttonStyle(.plain) }
            }
            .padding(.horizontal, 10).padding(.vertical, 7)
            .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Color.surface2))
            ScrollView {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach([SettingsPane.Section.mine, .company, .byArea], id: \.self) { section in
                        let list = panes.filter { $0.section == section }
                        if !list.isEmpty {
                            Text(section.rawValue).font(.t12m).foregroundStyle(.secondary).padding(.horizontal, 8).padding(.top, 10).padding(.bottom, 2)
                            ForEach(list) { p in
                                Button { selected = p.id; opened = nil; search = "" } label: {
                                    HStack(spacing: 9) {
                                        IconTile(symbol: p.symbol, tint: tint(p), size: 24)
                                        Text(p.title).font(.t14).lineLimit(1)
                                        Spacer(minLength: 0)
                                    }
                                    .padding(.horizontal, 8).padding(.vertical, 5)
                                    .background(RoundedRectangle(cornerRadius: 8, style: .continuous)
                                        .fill(selected == p.id && search.isEmpty ? Color.accent.opacity(0.18) : .clear))
                                    .contentShape(Rectangle())
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }
                }
            }
        }
        .padding(12)
        .background(Color.surface2.opacity(0.35))
    }

    private func tint(_ p: SettingsPane) -> Color {
        switch p.section {
        case .mine: .cold
        case .company: p.id == "auto" ? .warn : p.id == "ai" ? .purple : .secondary
        case .byArea: .ok
        }
    }

    @ViewBuilder private var detail: some View {
        if let spec = opened {
            // một màn cấu hình: đúng màn máy chủ mô tả, vẽ bằng bộ vẽ chung — quyền, bộ lọc, nút thao tác y như ở menu
            ScreenView(spec: spec, api: desk.api, embedded: true,
                       head: ScreenHead(title: spec.title, symbol: spec.icon, tint: spec.tintColor, subtitle: "Cài đặt · đúng quyền của bạn") { opened = nil }) {
                Task { await desk.refreshInbox() }
            }
            .padding(18)
            .id(spec.key + spec.query)
        } else if !search.trimmingCharacters(in: .whitespaces).isEmpty {
            // tìm cả các ngăn do app vẽ ("Của tôi") lẫn màn máy chủ khai — gõ "tài khoản", "trợ lý", "máy chủ", "đăng xuất" cũng ra
            VStack(alignment: .leading, spacing: 0) {
                let mine = nativeHits
                if !mine.isEmpty {
                    VStack(alignment: .leading, spacing: 6) {
                        ForEach(mine) { p in
                            Button { selected = p.id; search = "" } label: {
                                HStack(spacing: 10) {
                                    IconTile(symbol: p.symbol, tint: .cold, size: 26)
                                    Text(p.title).font(.t14)
                                    Text("Của tôi").font(.t12).foregroundStyle(.secondary)
                                    Spacer()
                                    Image(systemName: "chevron.right").font(.system(size: 11, weight: .semibold)).foregroundStyle(.tertiary)
                                }
                                .padding(.horizontal, 12).padding(.vertical, 9)
                                .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.surface))
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .padding(.horizontal, 22).padding(.top, 22)
                }
                list(title: mine.isEmpty ? "Kết quả cho “\(search)”" : "Màn cài đặt", rows: hits.map { ($0.1, $0.0.title) },
                     empty: mine.isEmpty ? "Không có cài đặt nào khớp." : "")
            }
        } else if selected == "me" {
            AccountPane(close: close)
        } else if selected == "assistant" {
            AssistantPane()
        } else if let p = panes.first(where: { $0.id == selected }) {
            list(title: p.title, rows: p.screens.map { ($0, "") }, empty: "Ngăn này chưa có mục nào bạn được xem.")
        }
    }

    private func list(title: String, rows: [(ScreenSpec, String)], empty: String) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            header(title)
            if rows.isEmpty { Text(empty).font(.t14).foregroundStyle(.secondary) }
            ScrollView {
                VStack(spacing: 0) {
                    ForEach(Array(rows.enumerated()), id: \.offset) { i, row in
                        Button { opened = row.0 } label: {
                            HStack(spacing: 10) {
                                IconTile(symbol: row.0.icon, tint: row.0.tintColor, size: 26)
                                VStack(alignment: .leading, spacing: 1) {
                                    Text(row.0.title).font(.t14)
                                    if !row.1.isEmpty { Text(row.1).font(.t12).foregroundStyle(.secondary) }
                                }
                                Spacer(minLength: 8)
                                Image(systemName: "chevron.right").font(.system(size: 11, weight: .semibold)).foregroundStyle(.tertiary)
                            }
                            .padding(.horizontal, 12).padding(.vertical, 9).contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        if i < rows.count - 1 { Rectangle().fill(Color.hairline).frame(height: 1).padding(.leading, 48) }
                    }
                }
                .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.surface))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Color.hairline))
            }
        }
        .padding(22)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func header(_ title: String) -> some View {
        HStack {
            Text(title).font(.t20)
            Spacer()
            Button(action: close) { Image(systemName: "xmark").font(.system(size: 12, weight: .semibold)) }
                .buttonStyle(.borderless).help("Đóng Cài đặt (esc)")
        }
    }
}

/// Nhóm ô kiểu Cài đặt hệ thống: nền thẻ, các dòng "nhãn — giá trị / nút".
private struct SettingGroup<Content: View>: View {
    @ViewBuilder let content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 0) { content }
            .padding(.horizontal, 14).padding(.vertical, 4)
            .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.surface))
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Color.hairline))
    }
}

private struct SettingRow<Trailing: View>: View {
    let label: String
    var note = ""
    @ViewBuilder let trailing: Trailing
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(label).font(.t14)
                if !note.isEmpty { Text(note).font(.t12).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
            }
            Spacer(minLength: 12)
            trailing
        }
        .padding(.vertical, 9)
    }
}

/// CỦA TÔI › Tài khoản & kết nối: tôi là ai, đang ở công ty nào, app đang nối máy chủ nào — và đổi công ty / đăng xuất.
private struct AccountPane: View {
    @Environment(Desk.self) private var desk
    let close: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                HStack {
                    Text("Tài khoản & kết nối").font(.t20)
                    Spacer()
                    Button(action: close) { Image(systemName: "xmark").font(.system(size: 12, weight: .semibold)) }.buttonStyle(.borderless)
                }
                if let m = desk.manifest {
                    SettingGroup {
                        SettingRow(label: m.user.name, note: m.user.email) { Text(m.user.role_label).font(.t14).foregroundStyle(.secondary) }
                        Divider()
                        SettingRow(label: "Công ty", note: desk.companies.count > 1 ? "Bạn thuộc \(desk.companies.count) công ty" : "") {
                            if desk.api.token != nil, desk.companies.count > 1 {
                                Menu(m.tenant.name) {
                                    ForEach(desk.companies.filter { $0.id != m.tenant.id }) { t in
                                        Button("Đổi sang \(t.name)") { close(); Task { await desk.unregisterPush(); desk.switchCompany(t.id) } }
                                    }
                                }
                                .fixedSize()
                            } else {
                                Text(m.tenant.name).font(.t14).foregroundStyle(.secondary)
                            }
                        }
                        if let team = m.user.team, !team.isEmpty {
                            Divider()
                            SettingRow(label: "Đội") { Text(team).font(.t14).foregroundStyle(.secondary) }
                        }
                    }
                }
                SettingGroup {
                    SettingRow(label: "Máy chủ đang nối", note: API.isLocalServer ? "Máy chủ chạy trên chính máy này (dev)" : "Bản cài riêng của công ty thì đổi địa chỉ ở màn đăng nhập") {
                        Text(desk.api.base.absoluteString).font(.system(size: 12, design: .monospaced)).foregroundStyle(.secondary).textSelection(.enabled)
                    }
                }
                SettingGroup {
                    SettingRow(label: desk.api.token == nil ? "Đổi vai" : "Đăng xuất",
                               note: desk.api.token == nil ? "Bản dev: chọn lại một vai mẫu" : "Rời phiên trên máy này") {
                        Button(desk.api.token == nil ? "Đổi vai…" : "Đăng xuất") { close(); Task { await desk.unregisterPush(); desk.switchPersona() } }
                    }
                }
            }
            .padding(22)
            .frame(maxWidth: 640, alignment: .leading)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

/// CỦA TÔI › Trợ lý của tôi: trợ lý mặc định chạy ở đâu; bản có Roaster thêm agent tại máy.
private struct AssistantPane: View {
    @Environment(Desk.self) private var desk

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("Trợ lý của tôi").font(.t20)
                #if ROASTER
                RoasterSettings()
                #else
                SettingGroup {
                    SettingRow(label: "Trợ lý Barista", note: "Chạy trên máy chủ, dùng được trên mọi thiết bị. Trợ lý chỉ soạn đề xuất — bạn xác nhận thì lệnh mới chạy.") {
                        Text("Đang dùng").font(.t14).foregroundStyle(.secondary)
                    }
                }
                #endif
                Text("Thông báo, giọng nói và trí nhớ của trợ lý sẽ về ngăn này khi máy chủ khai các cài đặt cá nhân.")
                    .font(.t12).foregroundStyle(.secondary)
            }
            .padding(22)
            .frame(maxWidth: 640, alignment: .leading)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

#if ROASTER
/// Phần của Roaster trong Cài đặt: trợ lý mặc định, agent đang chọn, nơi để tệp cấu hình.
private struct RoasterSettings: View {
    @ObservedObject private var gate = RoasterGate.shared
    @ObservedObject private var model = RoasterGate.shared.model

    var body: some View {
        SettingGroup {
            SettingRow(label: "Trợ lý mặc định", note: "Barista: chạy trên máy chủ. Tại máy: agent cài trên máy này — đụng được tệp, lệnh, trình duyệt.") {
                Picker("", selection: $gate.local) { Text("Barista").tag(false); Text("Tại máy").tag(true) }
                    .pickerStyle(.segmented).labelsHidden().frame(width: 170)
            }
            Divider()
            SettingRow(label: "Agent tại máy đang chọn", note: "Đổi agent, thêm model bằng khoá API, tạo luồng: bấm tên agent ở đầu khung Trợ lý.") {
                Text(model.flow?.name ?? model.kind.name).font(.t14).foregroundStyle(.secondary)
            }
            Divider()
            SettingRow(label: "Xem được dữ liệu Barista", note: "Agent tại máy đọc dữ liệu đúng quyền của bạn và soạn đề xuất; ghi thật vẫn cần bạn xác nhận.") {
                Text(model.linked ? "Đã cho phép" : "Chưa").font(.t14).foregroundStyle(model.linked ? Color.ok : .secondary)
            }
        }
        SettingGroup {
            SettingRow(label: "Tệp cấu hình agent và luồng", note: "Của riêng bạn trên máy này, sửa tay được. Khoá API nằm trong Keychain, không ở đây.") {
                Button("Mở trong Finder") { NSWorkspace.shared.activateFileViewerSelecting([AgentStore.file]) }
            }
        }
    }
}
#endif
#endif
