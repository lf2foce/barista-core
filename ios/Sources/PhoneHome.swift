import SwiftUI
import UniformTypeIdentifiers

// MÀN HÌNH CHÍNH ("Tất cả"): mọi ứng dụng người xem được dùng nằm chung một lưới như màn hình iPhone. Mỗi ứng dụng là biểu tượng hoặc ô có số liệu; giữ
// vào ô để đổi cỡ, chọn số, đưa xuống thanh dưới, sắp xếp. Bố cục và số đều từ server (``Manifest.home``, ``Module.glance``).

struct PhoneHome: View {
    @Environment(Desk.self) private var desk
    @Environment(\.phoneBarInset) private var barInset
    @Environment(\.scenePhase) private var phase
    @State private var numbers: [String: GlanceData] = [:]
    @State private var failed: Set<String> = []
    @State private var path: [String] = []
    @State private var arranging = false
    @State private var dragging: String?
    @State private var order: [HomeTile]?   // đang sắp xếp: chưa lưu cho tới khi bấm Xong
    @State private var toDock: String?      // thanh dưới đầy: đang hỏi đổi chỗ với cái nào
    @State private var searching = false

    private var spaces: [Workspace] { desk.manifest?.workspaces ?? [] }
    private var home: HomeLayout? { desk.manifest?.home }
    private var tiles: [HomeTile] { order ?? home?.tiles ?? [] }
    private var store: ScreenSpec? { spaces.first { $0.key == "plugins" }?.screens.first { $0.key == "app_store" } }

    var body: some View {
        NavigationStack(path: $path) {
            VStack(spacing: 0) {
                PhoneTabHeader(title: arranging ? "Kéo để sắp xếp" : "Tất cả", hasActions: arranging) {
                    Button("Xong") { finish() }.font(.t16).buttonStyle(.plain).padding(.horizontal, 14).frame(height: 40)
                }
                ScrollView {
                    HomeGrid {
                        ForEach(tiles) { t in cell(t).layoutValue(key: HomeGrid.Span.self, value: size(t)) }
                        if let store, !arranging { add(store) }
                    }
                    .padding(.horizontal, 18).padding(.top, 6).padding(.bottom, 20)
                }
                .refreshable { await load() }
            }
            .background(HomeBackdrop())
            .toolbarVisibility(.hidden, for: .navigationBar)
            .navigationDestination(for: String.self) { key in if let w = spaces.first(where: { $0.key == key }) { PhoneScreens(ws: w, back: { path.removeAll() }) } }
            .modifier(FloatingBottom { if !arranging { searchField.padding(.bottom, barInset) } })
        }
        .task(id: Need(queries: queries, active: phase == .active)) { if phase == .active { await load() } }
        .confirmationDialog("Thanh dưới đã đủ hai ứng dụng. Thay ứng dụng nào?", isPresented: .init(get: { toDock != nil }, set: { if !$0 { toDock = nil } }), titleVisibility: .visible) {
            ForEach(home?.dock ?? [], id: \.self) { k in Button(title(k)) { if let new = toDock { dock(new, replacing: k) } } }
        }
        .task {   // dev: chụp trình giả lập
            if ProcessInfo.processInfo.environment["BARISTA_HOME"] == "arrange" { try? await Task.sleep(for: .seconds(3)); arrange() }
        }
    }

    // MARK: ô

    private func space(_ key: String) -> Workspace? { spaces.first { $0.key == key } }
    private func title(_ key: String) -> String { key == HomeLayout.messages ? "Tin nhắn" : space(key)?.title ?? "" }
    private func unread(_ key: String) -> Int { key == HomeLayout.messages ? desk.unread + (desk.talk?.unread ?? 0) : 0 }

    /// Ứng dụng không có số nào để xem (hoặc không còn quyền xem) thì luôn là biểu tượng.
    private func size(_ t: HomeTile) -> HomeTile.Size { t.key == HomeLayout.messages || glance(t) != nil ? t.size : .icon }
    private func glance(_ t: HomeTile) -> Glance? {
        let all = space(t.key)?.glances ?? []
        return all.first { $0.query == t.glance } ?? all.first
    }

    private func content(_ t: HomeTile) -> GlanceData? {
        guard t.key == HomeLayout.messages else { return glance(t).flatMap { numbers[$0.query] } }
        let rows = (desk.talk?.items ?? []).filter { $0.unread > 0 }.prefix(3).map { GlanceData.Row(title: $0.title, note: "\($0.unread)") }
        return GlanceData(value: .number(Double(unread(t.key))), format: "number", label: "Tin chưa đọc", rows: rows, bars: [])
    }

    private func cell(_ t: HomeTile) -> some View {
        let size = size(t), ws = space(t.key)
        return VStack(spacing: 5) {
            Group {
                if size == .icon {
                    AppIconView(image: ws?.image ?? (t.key == HomeLayout.messages ? home?.messages : nil), symbol: ws?.icon ?? "bubble.left.and.bubble.right",
                                tint: ws?.screens.first?.tintColor ?? .accent, size: HomeGrid.icon)
                        .overlay(alignment: .topTrailing) { badge(unread(t.key)) }
                } else {
                    HomeNumber(data: content(t), failed: glance(t).map { failed.contains($0.query) } ?? false, wide: size == .wide, tint: ws?.screens.first?.tintColor ?? .accent)
                }
            }
            .contentShape([.contextMenuPreview, .dragPreview, .interaction], RoundedRectangle(cornerRadius: size == .icon ? HomeGrid.icon * 0.235 : 24, style: .continuous))
            .modifier(Jiggle(on: arranging))
            .onTapGesture { if !arranging { open(t.key) } }
            .modifier(HomeMenu(on: !arranging) { menu(t) })
            .modifier(HomeDrag(on: arranging, key: t.key, dragging: $dragging, move: move))
            Text(title(t.key)).font(.system(size: 12, weight: .medium)).lineLimit(1).minimumScaleFactor(0.85).frame(height: HomeGrid.label).padding(.horizontal, -8)
        }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { open(t.key) }
        .accessibilityActions {
            if arranging {
                Button("Đưa lên trước") { shift(t.key, by: -1) }
                Button("Đưa ra sau") { shift(t.key, by: 1) }
            }
        }
    }

    private func badge(_ n: Int) -> some View {
        Group {
            if n > 0 {
                Text(n > 99 ? "99+" : "\(n)").font(.system(size: 13, weight: .semibold)).monospacedDigit().foregroundStyle(.white)
                    .padding(.horizontal, 6).frame(minWidth: 23, minHeight: 23).background(Capsule().fill(Color.bad)).offset(x: 8, y: -8)
            }
        }
    }

    private func add(_ store: ScreenSpec) -> some View {
        Button { desk.open(.screen(store), show: true) } label: {
            VStack(spacing: 5) {
                Image(systemName: "plus").font(.system(size: 22, weight: .medium)).foregroundStyle(.secondary)
                    .frame(width: HomeGrid.icon, height: HomeGrid.icon)
                    .background(RoundedRectangle(cornerRadius: HomeGrid.icon * 0.235, style: .continuous).strokeBorder(Color.primary.opacity(0.28), style: .init(lineWidth: 1, dash: [4, 3])))
                Text("Thêm").font(.system(size: 12, weight: .medium)).frame(height: HomeGrid.label)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain).accessibilityLabel("Thêm ứng dụng")
    }

    // MARK: việc

    private func open(_ key: String) {
        if key == HomeLayout.messages { desk.section = .messages; return }
        guard let ws = space(key) else { return }
        if let s = ws.direct { desk.open(.screen(s), show: true) } else { path = [key] }
    }

    @ViewBuilder private func menu(_ t: HomeTile) -> some View {
        let ws = space(t.key), glances = ws?.glances ?? []
        if t.key == HomeLayout.messages || !glances.isEmpty {
            ControlGroup {
                resize(t, .icon, "Biểu tượng", "app")
                resize(t, .small, "Ô nhỏ", "square")
                resize(t, .wide, "Ô rộng", "rectangle")
            }
        }
        if glances.count > 1, size(t) != .icon {
            Picker(selection: .init(get: { glance(t)?.query ?? "" }, set: { q in change(t.key) { $0.glance = q } })) {
                ForEach(glances, id: \.query) { Text($0.title).tag($0.query) }
            } label: { Label("Hiện trên ô", systemImage: "number") }.pickerStyle(.menu)
        }
        if ws?.direct != nil, let more = ws?.menu.dropFirst(), !more.isEmpty {
            SwiftUI.Menu("Mở màn khác", systemImage: "list.bullet") {
                ForEach(Array(more)) { s in Button(s.title, systemImage: SymbolMap.name(s.icon)) { desk.open(.screen(s), show: true) } }
            }
        }
        if home?.dock.contains(t.key) == true {
            Button("Bỏ khỏi thanh dưới", systemImage: "dock.arrow.up.rectangle") { save { $0.dock.removeAll { $0 == t.key } } }
        } else {
            Button("Đưa xuống thanh dưới", systemImage: "dock.arrow.down.rectangle") { dock(t.key) }
        }
        Button("Sắp xếp màn này", systemImage: "square.grid.2x2") { arrange() }
    }

    private func resize(_ t: HomeTile, _ to: HomeTile.Size, _ name: String, _ symbol: String) -> some View {
        Button { change(t.key) { $0.size = to } } label: { Label(name, systemImage: size(t) == to ? symbol + ".fill" : symbol) }
            .accessibilityAddTraits(size(t) == to ? .isSelected : [])
    }

    private func change(_ key: String, _ edit: (inout HomeTile) -> Void) {
        save { h in if let i = h.tiles.firstIndex(where: { $0.key == key }) { edit(&h.tiles[i]) } }
    }

    private func save(_ edit: (inout HomeLayout) -> Void) {
        guard var next = home else { return }
        edit(&next)
        withAnimation(.snappy) { Task { await desk.setHome(next) } }
    }

    private func dock(_ key: String, replacing old: String? = nil) {
        guard let home else { return }
        if let old { save { h in h.dock = h.dock.map { $0 == old ? key : $0 } } } else if home.dock.count < HomeLayout.dockSlots { save { $0.dock.append(key) } } else { toDock = key }
    }

    private func arrange() { withAnimation(.snappy) { order = home?.tiles; arranging = true } }

    private func finish() {
        let new = tiles
        save { $0.tiles = new }
        withAnimation(.snappy) { arranging = false; order = nil; dragging = nil }
    }

    /// Ô đang kéo chen vào chỗ của ô ``over``.
    private func move(_ key: String, over: String) {
        guard var list = order, let from = list.firstIndex(where: { $0.key == key }), let to = list.firstIndex(where: { $0.key == over }), from != to else { return }
        list.move(fromOffsets: [from], toOffset: to > from ? to + 1 : to)
        withAnimation(.snappy) { order = list }
    }

    private func shift(_ key: String, by step: Int) {
        guard let i = tiles.firstIndex(where: { $0.key == key }), tiles.indices.contains(i + step) else { return }
        move(key, over: tiles[i + step].key)
    }

    // MARK: số

    private struct Need: Equatable { let queries: Set<String>, active: Bool }
    private var queries: Set<String> { Set(tiles.filter { size($0) != .icon }.compactMap { glance($0)?.query }) }

    /// Mỗi ô một truy vấn, chạy song song: ô nào xong hiện ô đó.
    private func load() async {
        await withTaskGroup(of: (String, GlanceData?).self) { group in
            for q in queries { group.addTask { [api = desk.api] in (q, try? await api.data(q)) } }
            for await (q, got) in group where !Task.isCancelled {
                if let got { numbers[q] = got; failed.remove(q) } else if numbers[q] == nil { failed.insert(q) }
            }
        }
    }

    private var searchField: some View {
        Button { searching = true } label: {
            HStack(spacing: 10) {
                Image(systemName: "magnifyingglass")
                Text("Tìm màn, khách, giao dịch…").font(.t14).lineLimit(1)
                Spacer(minLength: 0)
            }
            .foregroundStyle(.secondary).padding(.horizontal, 16).frame(height: 46).contentShape(Capsule())
        }
        .buttonStyle(.plain).modifier(PhoneGlass(shape: Capsule()))
        .padding(.horizontal, 16).padding(.bottom, 6)
        .sheet(isPresented: $searching) { PhoneSearch() }
    }
}

// MARK: - Lưới

/// Bốn cột như màn hình iPhone: biểu tượng một chỗ, ô nhỏ 2×2, ô rộng hết bề ngang hai hàng. Ô sau lấp vào chỗ trống đầu tiên còn vừa.
private struct HomeGrid: Layout {
    struct Span: LayoutValueKey { static let defaultValue = HomeTile.Size.icon }
    static let icon: CGFloat = 62, label: CGFloat = 16
    private static let columns = 4, gap: CGFloat = 16, row: CGFloat = icon + 5 + label

    private func span(_ s: HomeTile.Size) -> (w: Int, h: Int) { s == .icon ? (1, 1) : s == .small ? (2, 2) : (4, 2) }

    private func slots(_ sizes: [HomeTile.Size]) -> [(x: Int, y: Int)] {
        var taken = Set<Int>()
        return sizes.map { size in
            let (w, h) = span(size)
            var at = 0
            while true {
                let x = at % Self.columns, y = at / Self.columns
                let cells = (0..<h).flatMap { r in (0..<w).map { (y + r) * Self.columns + x + $0 } }
                if x + w <= Self.columns, taken.isDisjoint(with: cells) { taken.formUnion(cells); return (x, y) }
                at += 1
            }
        }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout Void) -> CGSize {
        let sizes = subviews.map { $0[Span.self] }
        let rows = zip(slots(sizes), sizes).map { $0.y + span($1).h }.max() ?? 0
        return CGSize(width: proposal.width ?? 340, height: CGFloat(rows) * Self.row + CGFloat(max(rows - 1, 0)) * Self.gap)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout Void) {
        let sizes = subviews.map { $0[Span.self] }, column = (bounds.width - Self.gap * 3) / 4
        for (view, (at, size)) in zip(subviews, zip(slots(sizes), sizes)) {
            let (w, h) = span(size)
            let box = CGSize(width: CGFloat(w) * column + CGFloat(w - 1) * Self.gap, height: CGFloat(h) * Self.row + CGFloat(h - 1) * Self.gap)
            view.place(at: CGPoint(x: bounds.minX + CGFloat(at.x) * (column + Self.gap) + box.width / 2, y: bounds.minY + CGFloat(at.y) * (Self.row + Self.gap)),
                       anchor: .top, proposal: .init(box))
        }
    }
}

/// Nền chuyển màu nhẹ ở đầu màn, về màu nền chung ở nửa dưới để khớp thanh dưới.
private struct HomeBackdrop: View {
    var body: some View {
        LinearGradient(stops: [.init(color: Color(light: 0xDDE4FA, dark: 0x1C2242), location: 0), .init(color: .canvas, location: 0.6)], startPoint: .top, endPoint: .bottom)
            .background(Color.canvas).ignoresSafeArea()
    }
}

// MARK: - Ô số liệu

private struct HomeNumber: View {
    let data: GlanceData?
    let failed: Bool
    let wide: Bool
    let tint: Color

    var body: some View {
        Group {
            if let data {
                GlanceFace(data: data, wide: wide, tint: tint)
            } else if failed {
                Text("Chưa tải được. Kéo xuống để thử lại.").font(.t12).foregroundStyle(.secondary)
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Đang tải số").font(.t12m)
                    Text("000").font(.system(size: 28, weight: .semibold))
                }.redacted(reason: .placeholder)
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: 24, style: .continuous).fill(Color(light: 0xFFFFFF, dark: 0x2A2D3A)))
    }
}

// MARK: - Giữ, kéo, rung

private struct HomeMenu<Items: View>: ViewModifier {
    let on: Bool
    @ViewBuilder let items: () -> Items
    func body(content: Content) -> some View { if on { content.contextMenu { items() } } else { content } }
}

private struct HomeDrag: ViewModifier {
    let on: Bool
    let key: String
    @Binding var dragging: String?
    let move: (String, String) -> Void

    func body(content: Content) -> some View {
        if on {
            content.onDrag { dragging = key; return NSItemProvider(object: key as NSString) }
                .onDrop(of: [UTType.text], delegate: Over(key: key, dragging: $dragging, move: move))
        } else { content }
    }

    private struct Over: DropDelegate {
        let key: String
        @Binding var dragging: String?
        let move: (String, String) -> Void
        func dropEntered(info: DropInfo) { if let dragging, dragging != key { move(dragging, key) } }
        func dropUpdated(info: DropInfo) -> DropProposal? { DropProposal(operation: .move) }
        func performDrop(info: DropInfo) -> Bool { dragging = nil; return true }
    }
}

private struct Jiggle: ViewModifier {
    let on: Bool
    @Environment(\.accessibilityReduceMotion) private var still
    @State private var tilt = false
    func body(content: Content) -> some View {
        content.rotationEffect(.degrees(on && !still ? (tilt ? 1.1 : -1.1) : 0))
            .animation(on && !still ? .easeInOut(duration: 0.13).repeatForever(autoreverses: true) : .default, value: tilt)
            .onChange(of: on, initial: true) { tilt = on }
    }
}

// MARK: - Các màn của một ứng dụng

/// Danh sách màn của ứng dụng nhiều màn, xếp theo nhóm. ``back`` nil: đang là một mục của thanh dưới.
struct PhoneScreens: View {
    let ws: Workspace
    var back: (() -> Void)? = nil

    private var groups: [String] { ws.menu.reduce(into: []) { if !$0.contains($1.group) { $0.append($1.group) } } }

    var body: some View {
        VStack(spacing: 0) {
            if let back {
                HStack(spacing: 12) {
                    Button(action: back) { Image(systemName: "chevron.left").font(.system(size: 17, weight: .semibold)).frame(width: 40, height: 40).contentShape(Circle()) }
                        .buttonStyle(.plain).modifier(PhoneGlass(shape: Circle())).accessibilityLabel("Quay lại")
                    Text(ws.title).font(.t20).lineLimit(1)
                    Spacer(minLength: 4)
                }.padding(.horizontal, 14).padding(.bottom, 10)
            } else {
                PhoneTabHeader(title: ws.title, hasActions: false) { EmptyView() }
            }
            List {
                ForEach(groups, id: \.self) { g in
                    Section { ForEach(ws.menu.filter { $0.group == g }) { PhoneScreenRow(screen: $0, workspace: ws.key, caption: "") } } header: { if !g.isEmpty { Text(g) } }
                }
            }
        }
        .background(Color(uiColor: .systemGroupedBackground).ignoresSafeArea())
        .toolbarVisibility(.hidden, for: .navigationBar)
    }
}
