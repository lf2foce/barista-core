import SwiftUI

// iPhone gập (iPhone Duo): màn ngoài và màn trong cầm ngang có một cột dọc ở mép PHẢI — hệ thống đặt giờ / wifi ở đầu cột đó. App đặt TOÀN BỘ menu
// vào cùng cột, đúng thứ tự thanh bên của web: Tìm · Trợ lý · Việc · Tin nhắn · phân hệ (``RailLayout``) · người dùng ở đáy. Màn trong cầm dọc và
// iPhone / iPad thường không đi qua file này (thanh tab của hệ thống như cũ).

/// Cho biết hệ thống có đặt thanh điều khiển dọc ở mép phải tại đây không. SDK / hệ điều hành cũ ⇒ không bao giờ.
struct SideBarsReader<Content: View>: View {
    @ViewBuilder let content: (_ trailingBars: Bool) -> Content

    var body: some View {
        #if compiler(>=6.4)   // API iOS 27.1 chỉ có trong Xcode 27.1+
        if #available(iOS 27.1, *) {
            VerticalEdgeReader(content: content)
        } else {
            content(false)
        }
        #else
        content(false)
        #endif
    }
}

#if compiler(>=6.4)
@available(iOS 27.1, *)
private struct VerticalEdgeReader<Content: View>: View {
    @Environment(\.toolbarVerticalEdge) private var edge
    @ViewBuilder let content: (Bool) -> Content

    var body: some View { content(edge == .trailing) }
}
#endif

/// Bố cục khi có cột dọc bên phải. Rộng (mở, cầm ngang): ngăn trái là danh sách của mục đang chọn — phân hệ thì chiếm 1/3 (menu con), còn lại chia
/// đôi — ngăn phải là Khung làm việc. Hẹp (gập): một ngăn, Khung làm việc là sheet như iPhone (``PhoneShell``).
struct PhoneRailShell: View {
    @Environment(Desk.self) private var desk
    let wide: Bool
    let width: CGFloat        // cả bề ngang, kể cả cột dọc
    let railInset: CGFloat    // bề ngang hệ thống chừa ở mép phải
    let statusBottom: CGFloat?   // đáy phần hệ thống vẽ ở đầu cột đó (``PhoneRail/statusBottom(_:)``)

    private var module: Workspace? {
        guard case .workspace(let key) = desk.section else { return nil }
        return desk.manifest?.workspaces.first { $0.key == key }
    }

    var body: some View {
        HStack(spacing: 0) {
            if wide {
                let lead = (width / (module == nil ? 2 : 3)).rounded()
                column.frame(width: lead)
                Rectangle().fill(Color.hairline).frame(width: 1).ignoresSafeArea()
                CanvasView().frame(maxWidth: .infinity, maxHeight: .infinity).padding(.top, 8).background(Color.canvas.ignoresSafeArea())
            } else {
                column.frame(maxWidth: .infinity)
            }
            PhoneRail(narrow: !wide, statusBottom: statusBottom).frame(width: max(PhoneRail.minWidth, railInset))
                .background((wide ? Color.canvas : Color.clear).ignoresSafeArea())
        }
    }

    /// Cột danh sách của mục đang chọn. Cỡ ngang ép về hẹp: nội dung bên trong vẽ như trên iPhone.
    private var column: some View {
        Group {
            switch desk.section {
            case .assistant: ChatColumn()
            case .desk: DeskColumn()
            case .messages: PhoneMessages()
            case .workspace:
                if let module { PhoneModuleColumn(ws: module, highlightsOpen: wide).id(module.key) } else { PhoneAllItems() }
            }
        }
        .environment(\.horizontalSizeClass, .compact)
        .padding(.top, 8)   // trạng thái nằm ở cột phải ⇒ mép trên không có vùng an toàn, đầu cột không được dính mép
        .overlay(alignment: .bottom) { if !wide && !desk.narrowShowsCanvas { PhoneToast() } }
    }
}

/// Các màn của một phân hệ, xếp theo nhóm — ngăn trái cạnh Khung làm việc (màn gập: cả màn).
struct PhoneModuleColumn: View {
    @Environment(Desk.self) private var desk
    let ws: Workspace
    let highlightsOpen: Bool

    /// Nhóm theo thứ tự xuất hiện đầu tiên; màn cùng nhóm đứng liền nhau.
    private var groups: [String] { ws.screens.reduce(into: []) { if !$0.contains($1.group) { $0.append($1.group) } } }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top, spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(ws.title).font(.t20).lineLimit(1)
                    Text("\(ws.screens.count) màn · đúng quyền của bạn").font(.t12).foregroundStyle(.secondary).lineLimit(1)
                }
                Spacer(minLength: 4)
                if let item = desk.rail.all.first(where: { $0.ws.key == ws.key }) {
                    HeaderPill {
                        HeaderIcon(symbol: item.pinned ? "pin.slash" : "pin", help: item.pinned ? "Bỏ ghim phân hệ" : "Ghim phân hệ") {
                            Task { await desk.togglePin(item) }
                        }
                    }
                }
            }
            .padding(.horizontal, 14).padding(.bottom, 4)
            List {
                ForEach(groups, id: \.self) { g in
                    Section {
                        ForEach(ws.screens.filter { $0.group == g }) { s in
                            PhoneScreenRow(screen: s, workspace: ws.key, caption: "", titleLines: 2)
                                .listRowBackground(highlightsOpen && desk.activeId == CanvasItem.screen(s).id ? Color.accent.opacity(0.13) : Color.clear)
                                .listRowSeparator(.hidden)
                        }
                    } header: {
                        if !g.isEmpty { Text(g).font(.t12m).foregroundStyle(.secondary) }
                    }
                }
            }
            .listStyle(.plain)
        }
    }
}

/// Cột menu mép phải. Bốn mục đầu đứng yên, phân hệ cuộn (như web).
struct PhoneRail: View {
    @Environment(Desk.self) private var desk
    let narrow: Bool
    let statusBottom: CGFloat?
    @State private var searching = false
    @State private var browsing = false

    static let minWidth: CGFloat = 78
    /// Chiều cao hệ thống dùng ở đầu cột. Hệ thống chưa báo ⇒ số đo trên giả lập (gập có thêm camera ở góc).
    private var statusHeight: CGFloat { statusBottom ?? (narrow ? 174 : 124) }

    /// Đáy của phần hệ thống vẽ (giờ, wifi, camera ngoài) trong cột mép phải, theo toạ độ của ``g`` (vùng an toàn dừng ngay trước cột đó).
    static func statusBottom(_ g: GeometryProxy) -> CGFloat? {
        #if compiler(>=6.4)
        if #available(iOS 27.1, *) {
            return g.reservedRegions(kind: .occlusion).map(\.frame).filter { $0.minX >= g.size.width - 1 }.map(\.maxY).max()
        }
        #endif
        return nil
    }

    private var modules: [Workspace] { desk.rail.onRail.filter { $0.phone != false } }
    private var openModule: String? { if case .workspace(let k) = desk.section { k } else { nil } }

    var body: some View {
        VStack(spacing: 3) {
            Color.clear.frame(height: statusHeight)
            item("magnifyingglass", "Tìm", on: false) { searching = true }
            line
            item("sparkles", "Trợ lý", on: desk.section == .assistant) { desk.section = .assistant }
            item("checklist", "Việc", on: desk.section == .desk, badge: desk.deskPage?.count ?? 0) { desk.section = .desk }
            item("bubble.left.and.bubble.right", "Tin nhắn", on: desk.section == .messages, badge: desk.unread + (desk.talk?.unread ?? 0)) {
                if desk.section == .messages { desk.messagesPane = .list }
                desk.section = .messages
            }
            line
            ScrollViewReader { proxy in
                ScrollView(showsIndicators: false) {
                    VStack(spacing: 3) {
                        ForEach(modules, id: \.key) { w in
                            item(w.icon, Self.short(w.title), on: openModule == w.key) { desk.section = .workspace(w.key) }.id(w.key)
                        }
                        // phân hệ đang mở từ "Tất cả" mà cột không hiện sẵn ⇒ vẫn có một mục sáng
                        if let k = openModule, !modules.contains(where: { $0.key == k }), let w = desk.manifest?.workspaces.first(where: { $0.key == k }) {
                            item(w.icon, Self.short(w.title), on: true) {}.id(k)
                        }
                        if desk.rail.grouped { item("square.grid.2x2", "Tất cả", on: false) { browsing = true } }
                    }
                }
                .task(id: "\(openModule ?? "")·\(modules.count)") {   // lúc mở app danh sách chưa tải ⇒ chờ nhịp rồi mới cuộn tới mục đang mở
                    try? await Task.sleep(for: .milliseconds(250))
                    if let k = openModule { withAnimation { proxy.scrollTo(k, anchor: .center) } }
                }
            }
            // phân hệ cuối mờ dần ⇒ thấy là còn cuộn được, không như bị cắt
            .mask(LinearGradient(stops: [.init(color: .black, location: 0.86), .init(color: .clear, location: 1)], startPoint: .top, endPoint: .bottom))
            PersonaMenu().padding(.top, 6)
        }
        .padding(.bottom, 12)
        .frame(maxHeight: .infinity)
        .ignoresSafeArea(.container, edges: .top)
        .sheet(isPresented: $searching) { PhoneSearch() }
        .sheet(isPresented: $browsing) { PhoneAllItems() }
        // chọn xong một màn trong "Tất cả" ⇒ đóng bảng để thấy màn
        .onChange(of: desk.activeId) { browsing = false }
        .task { if ProcessInfo.processInfo.environment["BARISTA_SEARCH"] != nil { searching = true } }   // dev: chụp trình giả lập
    }

    /// Tên ngắn dưới biểu tượng: phần trước "&" / "—" (cùng luật web).
    static func short(_ title: String) -> String {
        title.components(separatedBy: " & ").first.map { $0.components(separatedBy: " — ").first ?? $0 } ?? title
    }

    private var line: some View { Rectangle().fill(Color.primary.opacity(0.10)).frame(width: 34, height: 1).padding(.vertical, 3) }

    private func item(_ symbol: String, _ title: String, on: Bool, badge: Int = 0, action: @escaping () -> Void) -> some View {
        Button { withAnimation(.snappy(duration: 0.2)) { action() } } label: {
            VStack(spacing: 2) {
                Image(systemName: SymbolMap.name(symbol)).font(.system(size: 18, weight: on ? .semibold : .regular)).frame(height: 22)
                Text(title).font(.system(size: 11, weight: on ? .semibold : .regular)).lineLimit(1).minimumScaleFactor(0.75)
            }
            .frame(width: 66, height: 47)
            .foregroundStyle(on ? Color.accent : Color.primary.opacity(0.8))
            .background(on ? Color.accent.opacity(0.14) : Color.clear, in: RoundedRectangle(cornerRadius: 13, style: .continuous))
            .overlay(alignment: .topTrailing) {
                if badge > 0 {
                    Text("\(badge)").font(.system(size: 11, weight: .semibold)).monospacedDigit().foregroundStyle(.white)
                        .padding(.horizontal, 4).frame(minWidth: 17, minHeight: 17).background(Color.bad, in: Capsule()).offset(x: -8)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(badge > 0 ? "\(title), \(badge)" : title)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// Tìm toàn hệ thống như ⌘K trên web / Mac: màn khớp tên (tại chỗ, theo quyền) + ``core.find`` (khách, khoản thu, tin, tệp… trong phần được xem).
struct PhoneSearch: View {
    @Environment(Desk.self) private var desk
    @Environment(\.dismiss) private var dismiss
    @State private var q = ProcessInfo.processInfo.environment["BARISTA_SEARCH"] ?? ""   // dev: chụp trình giả lập (như Mac)
    @State private var active = true
    @State private var found: [Hit] = []
    @State private var searching = false

    struct Hit: Identifiable {
        let id: String
        let group, title, subtitle: String
        let open: CardPage.Open
    }

    private var term: String { q.trimmingCharacters(in: .whitespaces) }

    private var screens: [(ws: Workspace, screen: ScreenSpec)] {
        let all = (desk.manifest?.workspaces ?? []).flatMap { w in w.screens.map { (ws: w, screen: $0) } }
        guard !term.isEmpty else { return [] }
        return Array(all.filter { $0.screen.title.localizedStandardContains(term) }.prefix(12))
    }

    var body: some View {
        NavigationStack {
            List {
                if term.isEmpty {
                    Section("Màn hay dùng") { ForEach(desk.quickScreens) { s in screenRow(s, caption: nil) } }
                } else {
                    if !screens.isEmpty { Section("Màn") { ForEach(screens, id: \.screen.id) { h in screenRow(h.screen, caption: h.ws.title) } } }
                    let groups = found.reduce(into: [String]()) { if !$0.contains($1.group) { $0.append($1.group) } }
                    ForEach(groups, id: \.self) { g in
                        Section(g) {
                            ForEach(found.filter { $0.group == g }) { h in
                                let style = ModuleStyle.of(h.open.query)
                                row(h.title, h.subtitle, style.symbol, style.tint) {
                                    Task { await desk.openTargetOrTalk(query: h.open.query, input: h.open.input, title: h.title) }
                                }
                            }
                        }
                    }
                    if screens.isEmpty && found.isEmpty {
                        Text(searching ? "Đang tìm…" : term.count < 2 ? "Gõ ít nhất 2 ký tự để tìm khách, giao dịch, tin nhắn."
                                                                        : "Không thấy “\(term)” trong phần anh/chị được xem.")
                            .font(.t14).foregroundStyle(.secondary)
                    }
                }
            }
            .navigationTitle("Tìm")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Đóng") { dismiss() } } }
            .searchable(text: $q, isPresented: $active, placement: .navigationBarDrawer(displayMode: .always), prompt: "Tìm màn, khách, giao dịch…")
        }
        .task(id: q) { await search() }
    }

    private func screenRow(_ s: ScreenSpec, caption: String?) -> some View {
        row(s.title, caption ?? "", s.icon, s.tintColor) { desk.open(.screen(s), show: true) }
    }

    private func row(_ title: String, _ subtitle: String, _ symbol: String, _ tint: Color, open: @escaping () -> Void) -> some View {
        Button { dismiss(); withAnimation(.snappy) { open() } } label: {
            HStack(spacing: 12) {
                IconTile(symbol: symbol, tint: tint, size: 30)
                VStack(alignment: .leading, spacing: 1) {
                    Text(title).font(.t14m).foregroundStyle(Color.primary).lineLimit(2)
                    if !subtitle.isEmpty { Text(subtitle).font(.t12).foregroundStyle(.secondary).lineLimit(2) }
                }
            }
        }
    }

    /// Gõ dừng 250 ms mới hỏi server; gõ tiếp thì lượt cũ huỷ (task theo q).
    private func search() async {
        let t = term
        guard t.count >= 2 else { found = []; return }
        try? await Task.sleep(for: .milliseconds(250))
        guard !Task.isCancelled else { return }
        searching = true
        defer { searching = false }
        guard case .card(let c)? = try? await desk.api.query("core.find", ["q": .string(t)]), !Task.isCancelled else { found = []; return }
        var out: [Hit] = []
        for case .list(let title, let items) in c.blocks {
            for (i, it) in items.enumerated() {
                guard let o = it.open else { continue }
                out.append(Hit(id: "\(title):\(i):\(it.title)", group: title, title: it.title,
                               subtitle: [it.subtitle, it.badge].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "), open: o))
            }
        }
        found = out
    }
}
