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

/// Bố cục khi có cột dọc bên phải. Rộng (mở, cầm ngang): ngăn trái là danh sách của mục đang chọn, mặc định 1/3 (rà 01/12: chia đôi thì Khung làm
/// việc chật), kéo vạch ngăn để đổi — nhớ lại lần sau, chạm đúp vạch về 1/3; ngăn phải là Khung làm việc. Hẹp (gập): một ngăn, Khung làm việc là sheet
/// như iPhone (``PhoneShell``).
/// Khoá nhớ menu đang ẩn (nút ☰ ở đầu khung chat, như web): cột menu khi iPhone cầm ngang, thanh tab khi cầm dọc.
let phoneRailHiddenKey = "phone.railHidden"

extension EnvironmentValues {
    /// Vùng đệm trên của cột trái trong ``PhoneRailShell``. NavigationStack (dựng trên UIKit) không nhận ``safeAreaPadding`` của SwiftUI ⇒
    /// đầu tự vẽ trong nó (``PhoneMessages``) tự chừa số này để thẳng hàng với Trợ lý / Việc (rà 03/12: nút ☰ nhảy 8 điểm khi đổi tab).
    @Entry var columnTopPadding: CGFloat = 0
}

struct PhoneRailShell: View {
    @Environment(Desk.self) private var desk
    let wide: Bool
    let width: CGFloat        // cả bề ngang, kể cả cột dọc
    let railInset: CGFloat    // bề ngang hệ thống chừa ở mép phải
    let statusBottom: CGFloat?   // đáy phần hệ thống vẽ ở đầu cột đó (``PhoneRail/statusBottom(_:)``)
    var canHideRail = false      // iPhone thường cầm ngang: nút ☰ ở đầu khung chat ẩn / hiện cột menu (iPhone gập không cần — cột nằm trong vùng hệ thống)
    @AppStorage("duo.leadFraction") private var fraction = Self.defaultFraction
    @AppStorage(phoneRailHiddenKey) private var railHidden = false   // ☰ ẩn cột menu (như web / Mac)
    @State private var dragFrom: CGFloat?   // bề ngang ngăn trái lúc bắt đầu kéo
    @State private var foundAt: (id: String, around: Int)?   // cuộc mở từ kết quả tìm: cuộn tới tin đó

    static let defaultFraction = 1.0 / 3
    static let minLead: CGFloat = 300, minCanvas: CGFloat = 360

    private var module: Workspace? {
        guard case .workspace(let key) = desk.section else { return nil }
        return desk.manifest?.workspaces.first { $0.key == key }
    }

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            if wide {
                let content = width - railWidth
                let lead = clampLead((content * fraction).rounded(), content)
                // neo TRÊN: máy cao (iPhone lớn nằm ngang) không đẩy cột xuống giữa — đầu cột thẳng hàng đầu Khung làm việc (rà 03/12)
                column.frame(width: lead).frame(maxHeight: .infinity, alignment: .top)
                divider(lead: lead, content: content)
                // thẻ kéo sát đáy màn (rà 01/12: chừa cả vùng thanh vuốt về nhà thì hở một khoảng trắng to); thẻ cuộn bên trong nên thanh vuốt nằm đè lên được
                if desk.section == .messages, desk.messagesPane != .list {
                    messageDetail.frame(maxWidth: .infinity, maxHeight: .infinity).background(WA.wall.ignoresSafeArea())
                } else {
                    // bàn phím (của ô chat cột trái) phủ lên khung, không ép khung co lại — rà 03/12: nằm ngang bàn phím chiếm nửa màn, cả khung bị đẩy xô
                    CanvasView(trailingEdge: 2).frame(maxWidth: .infinity, maxHeight: .infinity).padding(.top, 8)
                        .ignoresSafeArea(.container, edges: .bottom).ignoresSafeArea(.keyboard).background(Color.canvas.ignoresSafeArea())
                }
            } else {
                column.frame(maxWidth: .infinity)
            }
            if hidesRail {
                // cột ẩn (☰ ở đầu khung chat): chỉ chừa phần hệ thống vẽ ở mép phải nếu có
                Color.canvas.frame(width: railWidth).ignoresSafeArea()
            } else {
                PhoneRail(narrow: !wide, statusBottom: statusBottom).frame(width: railWidth).ignoresSafeArea(.keyboard)
                    .background((wide ? Color.canvas : Color.clear).ignoresSafeArea())
            }
        }
    }

    /// Ngăn phải khi đang ở "Tin nhắn" và đã chọn một cuộc / thông báo. Chưa chọn ⇒ Khung làm việc như các mục khác (phiếu chờ duyệt mở ở đó).
    @ViewBuilder private var messageDetail: some View {
        switch desk.messagesPane {
        case .thread(let item):
            let around = foundAt?.id == item.subject_id ? foundAt?.around : nil
            NavigationStack { PhoneThread(item: item, around: around).toolbar { closeDetail } }.id("\(item.subject_id)·\(around ?? -1)")
        case .notices:
            NavigationStack { PhoneNotices().toolbar { closeDetail } }
        case .list:
            EmptyView()
        }
    }

    /// Ngăn phải không có nút quay lại của hệ thống (gốc ngăn xếp) ⇒ nút đóng: về Khung làm việc, danh sách bên trái giữ nguyên.
    @ToolbarContentBuilder private var closeDetail: some ToolbarContent {
        ToolbarItem(placement: .topBarLeading) {
            Button { withAnimation(.snappy) { desk.closeTalk() } } label: { Image(systemName: "xmark") }
                .accessibilityLabel("Đóng cuộc trò chuyện")
        }
    }

    private var columnTop: CGFloat { canHideRail ? 8 : 18 }

    private var hidesRail: Bool { canHideRail && railHidden }
    private var railWidth: CGFloat { hidesRail ? railInset : max(PhoneRail.minWidth, railInset) }

    private func clampLead(_ lead: CGFloat, _ content: CGFloat) -> CGFloat {
        min(max(lead, Self.minLead), max(Self.minLead, content - Self.minCanvas))
    }

    /// Vạch ngăn kéo được (như chia màn của iPad): nét mảnh + tay nắm nhỏ ở giữa, vùng chạm rộng hơn nét.
    private func divider(lead: CGFloat, content: CGFloat) -> some View {
        Rectangle().fill(Color.hairline).frame(width: 1).ignoresSafeArea()
            .overlay {
                Capsule().fill(Color.primary.opacity(dragFrom == nil ? 0.22 : 0.45)).frame(width: 5, height: 40)
                    .frame(width: 24).frame(maxHeight: .infinity)
                    .contentShape(Rectangle())
                    .gesture(DragGesture(minimumDistance: 2, coordinateSpace: .global)
                        .onChanged { v in
                            let from = dragFrom ?? lead
                            if dragFrom == nil { dragFrom = lead }
                            fraction = Double(clampLead(from + v.translation.width, content) / content)
                        }
                        .onEnded { _ in dragFrom = nil })
                    .onTapGesture(count: 2) { withAnimation(.snappy) { fraction = Self.defaultFraction } }
                    .accessibilityElement()
                    .accessibilityLabel("Vạch chia hai ngăn")
                    .accessibilityValue("\(Int((fraction * 100).rounded())) phần trăm")
                    .accessibilityAdjustableAction { dir in
                        let step = dir == .increment ? 0.05 : -0.05
                        fraction = Double(clampLead(CGFloat(fraction + step) * content, content) / content)
                    }
            }
            .zIndex(1)
    }

    /// Cột danh sách của mục đang chọn. Cỡ ngang ép về hẹp: nội dung bên trong vẽ như trên iPhone.
    private var column: some View {
        Group {
            switch desk.section {
            case .assistant: ChatColumn()
            case .desk: DeskColumn()
            case .messages:
                // rộng (cầm ngang / màn mở): danh sách bên trái, cuộc đang mở bên phải như app Tin nhắn (03/12)
                if wide { PhoneMessages(splitOpen: { item, around in foundAt = around.map { (item.subject_id, $0) } }) } else { PhoneMessages() }
            case .workspace:
                if let module, module.direct == nil { PhoneModuleColumn(ws: module, highlightsOpen: wide).id(module.key) } else { PhoneHome() }
            }
        }
        .environment(\.horizontalSizeClass, .compact)
        .environment(\.personaElsewhere, !hidesRail)   // ảnh người dùng đã ở đáy cột mép phải (cột ẩn ⇒ hiện lại ở đầu khung chat)
        .environment(\.phoneMenuToggle, canHideRail ? { withAnimation(.snappy(duration: 0.25)) { railHidden.toggle() } } : nil)
        // trạng thái nằm ở cột phải ⇒ mép trên không có vùng an toàn; góc màn bo tròn cắt mất đầu chữ tiêu đề nếu sát mép (rà 01/12: "Việc" bị cấn)
        // vùng đệm (không phải padding) ⇒ nền của chính cột (phủ vùng an toàn) phủ luôn dải này — rà 03/12: padding để lộ dải trắng trên nền chat xám
        // iPhone thường nằm ngang (rà 03/12): đầu cột thẳng hàng đầu Khung làm việc (8, không cần né góc bo như iPhone gập — Island / góc đã có
        // vùng an toàn bên trái), ô nhập sát đáy (vạch vuốt về nằm giữa màn, không đè lên cột trái)
        .safeAreaPadding(.top, columnTop)
        .environment(\.columnTopPadding, columnTop)   // ngăn điều hướng (Tin nhắn) bỏ qua vùng đệm trên ⇒ tự chừa đúng số này
        .ignoresSafeArea(.container, edges: canHideRail ? .bottom : [])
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
                        HeaderIcon(symbol: item.pinned ? "pin.slash" : "pin", help: item.pinned ? "Bỏ ghim ứng dụng" : "Ghim ứng dụng") {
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

extension Desk {
    /// Mở một phân hệ từ cột. Hai ngăn (danh sách + Khung làm việc cạnh nhau) ⇒ mở luôn màn đầu của phân hệ, trừ khi đang xem sẵn một màn
    /// của nó; một ngăn thì chỉ hiện danh sách — tự bật khung sẽ che mất danh sách vừa mở.
    func openModule(_ ws: Workspace, showingFirst: Bool) {
        if let only = ws.direct { return open(.screen(only), show: true) }
        section = .workspace(ws.key)
        guard showingFirst, let first = ws.screens.first else { return }
        if case .screen(let a)? = active, ws.screens.contains(where: { $0.key == a.key && $0.query == a.query }) { return }
        open(.screen(first))
    }
}

/// Cột menu mép phải. Bốn mục đầu đứng yên, phân hệ cuộn (như web).
struct PhoneRail: View {
    @Environment(Desk.self) private var desk
    @Environment(\.verticalSizeClass) private var verticalSizeClass
    let narrow: Bool
    let statusBottom: CGFloat?
    @State private var searching = false
    @State private var browsing = false
    @State private var picking = false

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
        VStack(spacing: 8) {
            Color.clear.frame(height: statusHeight)
            // 03/12: kiểu thanh tab kính của iOS 26 dựng đứng — "Tìm" là viên tròn riêng (như nút tìm tách khỏi thanh tab), các mục còn lại chung
            // một viên kính, mục đang chọn là viên nhạt bên trong; không vạch ngăn (nhóm bằng viên kính thay đường kẻ)
            Button { searching = true } label: {
                Image(systemName: "magnifyingglass").font(.system(size: 18, weight: .medium)).foregroundStyle(Color.primary.opacity(0.85))
                    .frame(width: 50, height: 50).contentShape(Circle())
            }
            .buttonStyle(.plain).modifier(PhoneGlass(shape: Circle())).accessibilityLabel("Tìm")
            VStack(spacing: 2) {
            item("sparkles", "Trợ lý", on: desk.section == .assistant) { desk.section = .assistant }
            item("checklist", "Việc", on: desk.section == .desk, badge: desk.deskPage?.count ?? 0) { desk.section = .desk }
            item("bubble.left.and.bubble.right", "Tin nhắn", on: desk.section == .messages, badge: desk.unread + (desk.talk?.unread ?? 0)) {
                if desk.section == .messages { desk.messagesPane = .list }
                desk.section = .messages
            }
            ScrollViewReader { proxy in
                ScrollView(showsIndicators: false) {
                    VStack(spacing: 3) {
                        ForEach(modules, id: \.key) { w in
                            item(w.icon, Self.short(w.title), on: openModule == w.key) { desk.openModule(w, showingFirst: !narrow) }.id(w.key)
                        }
                        // phân hệ đang mở từ "Tất cả" mà cột không hiện sẵn ⇒ vẫn có một mục sáng
                        if let k = openModule, !modules.contains(where: { $0.key == k }), let w = desk.manifest?.workspaces.first(where: { $0.key == k }) {
                            item(w.icon, Self.short(w.title), on: true) {}.id(k)
                        }
                    }
                }
                .task(id: "\(openModule ?? "")·\(modules.count)") {   // lúc mở app danh sách chưa tải ⇒ chờ nhịp rồi mới cuộn tới mục đang mở
                    try? await Task.sleep(for: .milliseconds(250))
                    if let k = openModule { withAnimation { proxy.scrollTo(k, anchor: .center) } }
                }
            }
            // phân hệ cuối mờ dần ⇒ thấy là còn cuộn được, không như bị cắt
            .mask(LinearGradient(stops: [.init(color: .black, location: 0.86), .init(color: .clear, location: 1)], startPoint: .top, endPoint: .bottom))
            // "Tất cả" đứng yên dưới vùng cuộn (rà 01/12: nằm cuối danh sách cuộn thì bị mờ / khuất khi nhiều phân hệ). Mở rộng: bảng nhỏ bung cạnh
            // cột như web (mọi phân hệ, bấm tên mở, nút ghim); gập: bảng toàn màn như cũ (có cả tìm màn theo tên)
            item("square.grid.2x2", "Tất cả", on: browsing || picking) { if narrow { browsing = true } else { picking = true } }
            }
            .padding(4)
            .modifier(PhoneGlass(shape: RoundedRectangle(cornerRadius: 30, style: .continuous)))
            // iPhone xoay ngang: cột thấp, không đặt ảnh người dùng ở đây (đổi công ty / đăng xuất làm khi cầm dọc)
            if verticalSizeClass != .compact { PersonaMenu().padding(.top, 2) }
        }
        .padding(.bottom, 12)
        // neo TRÊN: máy cao hơn cột (iPhone lớn nằm ngang) thì cột không trôi xuống giữa — nút tìm thẳng hàng đầu các ngăn (rà 03/12)
        .frame(maxHeight: .infinity, alignment: .top)
        .ignoresSafeArea(.container, edges: .top)
        .sheet(isPresented: $searching) { PhoneSearch() }
        .sheet(isPresented: $browsing) { PhoneHome().padding(.top, 16) }
        // bảng bung từ cột (gắn vào cả cột: nút nằm trong vùng cuộn có mặt nạ mờ dần, gắn ở đó bảng không hiện)
        .popover(isPresented: $picking, attachmentAnchor: .point(UnitPoint(x: 0, y: 0.86)), arrowEdge: .trailing) {
            RailAllModules { picking = false }.presentationCompactAdaptation(.popover)
        }
        // chọn xong một màn trong "Tất cả" ⇒ đóng bảng để thấy màn
        .onChange(of: desk.activeId) { browsing = false }
        .task {   // dev: chụp trình giả lập
            if ProcessInfo.processInfo.environment["BARISTA_SEARCH"] != nil { searching = true }
            if ProcessInfo.processInfo.environment["BARISTA_ALL"] != nil { try? await Task.sleep(for: .seconds(2)); if narrow { browsing = true } else { picking = true } }
        }
    }

    /// Tên ngắn dưới biểu tượng: phần trước "&" / "—" (cùng luật web).
    static func short(_ title: String) -> String {
        title.components(separatedBy: " & ").first.map { $0.components(separatedBy: " — ").first ?? $0 } ?? title
    }


    private func item(_ symbol: String, _ title: String, on: Bool, badge: Int = 0, action: @escaping () -> Void) -> some View {
        Button { withAnimation(.snappy(duration: 0.2)) { action() } } label: {
            VStack(spacing: 2) {
                Image(systemName: SymbolMap.name(symbol)).font(.system(size: 16, weight: on ? .semibold : .regular)).frame(height: 19)
                Text(title).font(.system(size: 11, weight: on ? .semibold : .regular)).lineLimit(1).minimumScaleFactor(0.75)
            }
            .frame(width: 62, height: 44)
            .foregroundStyle(on ? Color.accent : Color.primary.opacity(0.8))
            .background(on ? Color.primary.opacity(0.08) : Color.clear, in: RoundedRectangle(cornerRadius: 26, style: .continuous))   // viên chọn như thanh tab iOS 26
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

/// "Tất cả mục" của cột mép phải khi mở rộng (như web, ADR 0255): MỌI phân hệ người này thấy — bấm tên ⇒ mở phân hệ ở ngăn trái, nút ghim ⇒ ghim /
/// bỏ ghim lên cột. Nhiều phân hệ ⇒ danh sách cuộn, có ô lọc theo tên. Tìm màn / dữ liệu là nút "Tìm" ở đầu cột.
struct RailAllModules: View {
    @Environment(Desk.self) private var desk
    let done: () -> Void
    @State private var q = ""

    private var items: [RailLayout.Item] {
        let t = q.trimmingCharacters(in: .whitespaces)
        return desk.rail.all.filter { t.isEmpty || $0.ws.title.localizedStandardContains(t) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Tất cả ứng dụng").font(.t16).padding(.horizontal, 16).padding(.top, 14).padding(.bottom, 6)
            if desk.rail.all.count > 8 {
                TextField("Lọc theo tên", text: $q).textFieldStyle(.roundedBorder).padding(.horizontal, 12).padding(.bottom, 6)
            }
            ScrollView {
                VStack(spacing: 2) {
                    ForEach(items) { i in row(i) }
                    if items.isEmpty { Text("Không có ứng dụng nào khớp").font(.t14).foregroundStyle(.secondary).padding(16) }
                }
                .padding(.horizontal, 6).padding(.bottom, 8)
            }
            .scrollBounceBehavior(.basedOnSize)
        }
        .frame(width: 320)
        .frame(maxHeight: 520)
        .fixedSize(horizontal: false, vertical: true)
    }

    private func row(_ i: RailLayout.Item) -> some View {
        let on: Bool = { if case .workspace(let k) = desk.section { k == i.ws.key } else { false } }()
        return HStack(spacing: 10) {
            Button {
                withAnimation(.snappy(duration: 0.2)) { desk.openModule(i.ws, showingFirst: true) }
                done()
            } label: {
                HStack(spacing: 10) {
                    IconTile(symbol: i.ws.icon, tint: i.ws.screens.first?.tintColor ?? .accent, size: 30)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(i.ws.title).font(.t14m).foregroundStyle(Color.primary).lineLimit(1)
                        Text("\(i.ws.screens.count) màn").font(.t12).foregroundStyle(.secondary)
                    }
                    Spacer(minLength: 4)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            Button { Task { await desk.togglePin(i) } } label: {
                Image(systemName: i.pinned ? "pin.fill" : "pin").font(.system(size: 15, weight: .medium))
                    .foregroundStyle(i.pinned ? Color.accent : Color.secondary).frame(width: 36, height: 36)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(i.pinned ? "Bỏ ghim \(i.ws.title)" : "Ghim \(i.ws.title) lên cột menu")
        }
        .padding(.horizontal, 10).padding(.vertical, 6)
        .background(on ? Color.accent.opacity(0.12) : Color.clear, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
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
            .toolbar { ToolbarItem(placement: .cancellationAction) { CloseButton { dismiss() } } }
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
        guard t.count >= 2 else { searching = false; found = []; return }
        try? await Task.sleep(for: .milliseconds(250))
        guard !Task.isCancelled else { return }
        searching = true
        let result = try? await desk.api.query("core.find", ["q": .string(t)])
        guard !Task.isCancelled else { return }
        searching = false
        guard case .card(let c)? = result else { found = []; return }
        var out: [Hit] = []
        for case .list(let title, let items, _) in c.blocks {
            for (i, it) in items.enumerated() {
                guard let o = it.open else { continue }
                out.append(Hit(id: "\(title):\(i):\(it.title)", group: title, title: it.title,
                               subtitle: [it.subtitle, it.badge].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "), open: o))
            }
        }
        found = out
    }
}
