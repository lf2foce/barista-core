import SwiftUI

/// Khung iPhone (0041): thanh tab dưới đáy Trợ lý · Việc · Tin nhắn — cùng ba mục đầu của thanh bên trái trên Mac (Rail.swift). Khung làm việc
/// (thẻ / màn vừa mở) phủ lên trên các tab, có nút quay lại; các tab vẫn sống bên dưới nên cuộc trò chuyện đang mở, chữ đang gõ còn nguyên khi quay về.
/// iPhone gập — hệ thống đặt thanh điều khiển DỌC ở mép phải (màn ngoài, màn trong cầm ngang): mọi menu vào cột đó (``PhoneRailShell``, PhoneRail.swift).
/// Còn lại theo bề ngang: RỘNG (iPad, iPhone Max xoay ngang) ⇒ tab bên trái, khung làm việc bên phải; HẸP (iPhone thường, màn trong cầm dọc 669 điểm)
/// ⇒ một ngăn. Không dựa vào loại máy / hướng xoay. Mọi thứ trong tab là mã dùng chung với Mac — file này chỉ xếp chỗ.
struct PhoneShell: View {
    @Environment(Desk.self) private var desk
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Environment(\.verticalSizeClass) private var verticalSizeClass
    @State private var canvasDetent: PresentationDetent = .large
    @State private var islandTrailing = Self.islandOnTrailing()   // cầm ngang: Dynamic Island đang ở mép phải

    /// Hướng máy: xoay ngang sang trái (đầu máy — camera — ở bên phải) ⇒ Island mép phải. Úp / ngửa / chưa rõ ⇒ theo hướng giao diện của cửa sổ.
    static func islandOnTrailing() -> Bool {
        switch UIDevice.current.orientation {
        case .landscapeLeft: return false
        case .landscapeRight: return true
        default:
            let scene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first
            return scene?.effectiveGeometry.interfaceOrientation == .landscapeLeft
        }
    }

    static let minWide: CGFloat = 700   // dưới mức này hai ngăn chật (màn trong iPhone Duo cầm dọc: 669)

    var body: some View {
        SideBarsReader { trailingBars in
            GeometryReader { g in
                let inset = g.safeAreaInsets.trailing
                let full = g.size.width + (trailingBars ? inset : 0)
                // màn trong cầm dọc (cao hơn rộng, không phải màn ngoài) giữ thanh ngang của hệ thống
                let rail = trailingBars && !(g.size.height > g.size.width && full >= 600)
                // iPhone thường cầm ngang (03/12): cột menu dọc bên phải như iPhone gập, thay thanh tab nằm dưới cột chat
                let phoneLandscape = !rail && verticalSizeClass == .compact && g.size.width >= Self.minWide
                let wide = rail ? full >= Self.minWide : phoneLandscape || (sizeClass == .regular && g.size.width >= Self.minWide)
                let _ = updateNarrow(!wide)
                if rail {
                    if wide {
                        PhoneRailShell(wide: true, width: full, railInset: inset, statusBottom: PhoneRail.statusBottom(g))
                            .frame(width: full).ignoresSafeArea(.container, edges: .trailing)
                    } else {
                        canvasSheet(PhoneRailShell(wide: false, width: full, railInset: inset, statusBottom: PhoneRail.statusBottom(g))
                            .frame(width: full).ignoresSafeArea(.container, edges: .trailing))
                    }
                } else if phoneLandscape {
                    // cầm ngang không có thanh trạng thái ở đầu cột. Rà 03/12: cột nằm trong vùng an toàn thì mép phải hở một khoảng (iOS chừa đều hai
                    // bên). Dynamic Island ở mép TRÁI ⇒ cột ra sát mép phải; Island ở mép phải ⇒ giữ trong vùng an toàn để khỏi đè lên camera.
                    let edge = islandTrailing ? 0 : g.safeAreaInsets.trailing
                    PhoneRailShell(wide: true, width: g.size.width + edge, railInset: 0, statusBottom: edge > 0 ? 16 : 8, canHideRail: true)
                        .frame(width: g.size.width + edge).ignoresSafeArea(.container, edges: edge > 0 ? .trailing : [])
                        .background(Color.canvas.ignoresSafeArea())   // khe giữa các cột / vùng an toàn: cùng nền, không lộ trắng
                } else if wide {
                    HStack(spacing: 0) {
                        // cột hẹp bên trái: ép cỡ ngang hẹp để thanh tab nằm dưới đáy đủ mục (iPad đưa nó lên đầu và giấu mất mục)
                        PhoneTabs().environment(\.horizontalSizeClass, .compact).frame(width: min(460, max(320, g.size.width * 0.4)))
                        Rectangle().fill(Color.hairline).frame(width: 1)
                        CanvasView().frame(maxWidth: .infinity, maxHeight: .infinity)
                    }
                } else {
                    canvasSheet(PhoneTabs().overlay(alignment: .bottom) { if !desk.narrowShowsCanvas { PhoneToast() } })
                }
            }
        }
        // giọng nói = MÀN RIÊNG (rà 25/11, theo tab "Trợ lý AI" của app Phê Nâu): không chung với lịch sử chat; Desk bật ``voiceMode`` qua ``present``.
        // Lớp phủ tự vẽ thay fullScreenCover (rà 25/11: trượt cả trang từ dưới lên thấy giật) ⇒ nền mờ dần vào, khối Siri nở từ nút sóng âm theo
        // nhịp lò xo như khối nổi của bản Mac.
        .overlay {
            if desk.voiceMode {
                PhoneVoice()
                    .transition(.opacity)
                    .accessibilityAddTraits(.isModal)
            }
        }
        .animation(PhoneVoice.spring, value: desk.voiceMode)
        // xoay 180° giữa hai hướng ngang không đổi kích thước ⇒ phải nghe hướng máy
        .onReceive(NotificationCenter.default.publisher(for: UIDevice.orientationDidChangeNotification)) { _ in
            let now = Self.islandOnTrailing()
            if now != islandTrailing { islandTrailing = now }
        }
        // bật giọng nói khi Khung làm việc đang mở ⇒ thu sheet trước (như barista_bds), thẻ đang xem vẫn còn ở khung
        .onChange(of: desk.voiceMode) { if desk.voiceMode { desk.narrowShowsCanvas = false } }
        .onChange(of: desk.narrowShowsCanvas) { if desk.narrowShowsCanvas { canvasDetent = .large } }
        .task {
            UIDevice.current.beginGeneratingDeviceOrientationNotifications()
            islandTrailing = Self.islandOnTrailing()
            desk.present = { _ in }
            // dev / chụp trình giả lập: BARISTA_SECTION=desk | messages | notices | all | ws:<khoá phân hệ> ⇒ mở thẳng mục đó (không cần bấm)
            switch ProcessInfo.processInfo.environment["BARISTA_SECTION"] {
            case "desk": desk.section = .desk
            case "messages": desk.section = .messages
            case "notices": desk.section = .messages; desk.messagesPane = .notices
            case let s? where s.hasPrefix("ws:"): desk.section = .workspace(String(s.dropFirst(3)))
            default: break
            }
            // dev: BARISTA_FOCUS=1 ⇒ đặt con trỏ vào ô chat (bàn phím lên) — chụp bố cục khi có bàn phím
            if ProcessInfo.processInfo.environment["BARISTA_FOCUS"] != nil { try? await Task.sleep(for: .seconds(7)); desk.focusChat += 1 }
        }
    }

    /// Một ngăn: nơi để làm việc (``Desk.activeIsPlace``) phủ kín màn; còn lại Khung làm việc = SHEET gốc của iOS (như barista_bds `PhoneCanvas`, app Phê Nâu chép theo): nấc nửa màn ↔ toàn màn, thanh kéo, nửa
    /// màn vẫn bấm được chat phía sau (khối giọng nói, ô nhập). Rà iPhone 25/11: lớp phủ tự vẽ trước đây nặng và lạc chuẩn iOS.
    private func canvasSheet(_ content: some View) -> some View {
        // đang ở màn giọng nói ⇒ không bật sheet (hai lớp phủ tranh nhau): thẻ trợ lý mở hiện ngay trong màn giọng nói
        // mở là TOÀN MÀN (như app Phê Nâu — rà 01/12: nửa màn chỉ thấy đầu thẻ); kéo xuống nửa màn để vừa xem thẻ vừa chat
        let shown = { (place: Bool) in
            Binding(get: { desk.narrowShowsCanvas && !desk.voiceMode && desk.activeIsPlace == place },
                    set: { if desk.activeIsPlace == place { desk.narrowShowsCanvas = $0 } })   // đổi từ thẻ sang màn riêng không phải là đóng
        }
        return content.fullScreenCover(isPresented: shown(true)) { PhoneCanvas().environment(desk) }
        .sheet(isPresented: shown(false)) {
            PhoneCanvas()
                .environment(desk)
                .presentationDetents([.medium, .large], selection: $canvasDetent)
                .presentationDragIndicator(.visible)
                .presentationBackgroundInteraction(.enabled(upThrough: .medium))
        }
    }

    private func updateNarrow(_ narrow: Bool) {
        if desk.isNarrow != narrow { DispatchQueue.main.async { desk.isNarrow = narrow } }
    }
}

/// Dòng báo ngắn (``Desk.show``) khi khung làm việc đang đóng — trên Mac / khung làm việc nó nằm ở đáy khung.
struct PhoneToast: View {
    @Environment(Desk.self) private var desk

    var body: some View {
        if let t = desk.toast {
            Text(t.text)
                .font(.t14m).multilineTextAlignment(.center)
                .padding(.horizontal, 14).padding(.vertical, 8)
                .foregroundStyle(t.isError ? Color.white : Color.primary)
                .background(t.isError ? AnyShapeStyle(Color.bad) : AnyShapeStyle(.regularMaterial), in: Capsule())
                .padding(.horizontal, 16).padding(.bottom, 64)
                .transition(.move(edge: .bottom).combined(with: .opacity))
                .allowsHitTesting(false)
        }
    }
}

/// Tab dưới đáy: Trợ lý · Việc · [hai chỗ ghim] · Tất cả (thay chính thanh bên — iPhone không có chỗ, ADR 0255).
/// iPhone chỉ hiện 5 mục ở thanh dưới (thừa ⇒ iOS gom vào "More", thanh không cuộn được như web) ⇒ HAI chỗ ghim (anh Anh 25/11): "Tin nhắn" là một
/// mục ghim sẵn, bỏ ghim được; còn lại là các phân hệ ghim GẦN NHẤT — ghim thêm thì phân hệ cũ hơn đứng đầu "Tất cả".
private enum PhoneTab: Hashable {
    case rail(RailSection)
    case pinned(String)
    case all
}

/// Tin nhắn có nằm ở thanh dưới không — tuỳ chọn của người dùng trên máy này (chỉ là cách bày tab của iPhone; Mac luôn có cột Tin nhắn).
let phoneMessagesPinnedKey = "phone.messagesPinned"
private let phonePinSlots = 2

private struct PhoneTabs: View {
    @Environment(Desk.self) private var desk
    @AppStorage(phoneMessagesPinnedKey) private var messagesPinned = true
    @State private var local: PhoneTab?   // tab không phải ``RailSection`` (Mac không có): phân hệ ghim / "Tất cả"
    @State private var inThread = false     // đang mở một cuộc trò chuyện ⇒ cất thanh, ô soạn nằm ở đáy (như thanh tab hệ thống trước đây)
    @State private var keyboardUp = false   // bàn phím lên ⇒ cất thanh dưới, ô nhập nằm sát bàn phím
    @AppStorage(phoneRailHiddenKey) private var menuHidden = false   // ☰ ở đầu khung chat ẩn thanh tab (như web ẩn thanh bên)

    /// Tin nhắn hiện ở thanh dưới khi được ghim, hoặc khi đang mở nó (từ "Tất cả" / thông báo đẩy) — lúc đó nó tạm lấy một chỗ ghim.
    private var showsMessages: Bool { messagesPinned || desk.section == .messages }

    /// Các phân hệ ghim gần nhất vừa chỗ còn lại (server trả theo thứ tự ghim) — không có thì phân hệ mang cờ ghim (vd phân hệ theo vai).
    private var pinnedSpaces: [Workspace] {
        let spaces = desk.manifest?.workspaces ?? []
        let byPin = (desk.manifest?.rail?.pinned ?? []).compactMap { k in spaces.first { $0.key == k } }
        let all = byPin.isEmpty ? spaces.filter { $0.pinned == true } : byPin
        return Array(all.suffix(phonePinSlots - (showsMessages ? 1 : 0)))
    }

    /// Phân hệ (``.workspace``) chỉ có trên thanh bên trái của Mac; trên iPhone mở qua khung làm việc ⇒ coi như đang ở trợ lý.
    /// Có nơi khác đổi mục (thông báo đẩy mở Tin nhắn…) thì rời tab riêng của iPhone.
    private var selection: Binding<PhoneTab> {
        Binding(get: {
            if let local {
                if case .pinned(let k) = local, !pinnedSpaces.contains(where: { $0.key == k }) { return .all }   // vừa bỏ ghim phân hệ đang mở ⇒ về "Tất cả"
                return local
            }
            if case .workspace = desk.section { return .rail(.assistant) }
            return .rail(desk.section)
        }, set: { t in
            if case .pinned(let k) = t, let w = pinnedSpaces.first(where: { $0.key == k }), w.screens.count == 1 { return desk.open(.screen(w.screens[0]), show: true) }   // một màn: mở luôn
            if case .rail(let s) = t { local = nil; desk.section = s } else { local = t }
        })
    }

    /// Mọi tab: nút ☰ ở đầu ẩn / hiện thanh tab (một trạng thái chung — rà 03/12).
    private func menuHideable(_ content: some View) -> some View {
        content.environment(\.phoneMenuToggle, { withAnimation(.snappy(duration: 0.25)) { menuHidden.toggle() } })
    }

    /// Thanh hệ thống luôn ẩn — thanh dưới là ``PhoneBar`` (không khung kính, không thu nhỏ khi cuộn).
    private func page(_ content: some View) -> some View {
        content
            .modifier(FloatingBottom { if !barHidden { PhoneBar(items: items, selection: selection) } })
            .environment(\.phoneBarInset, barHidden ? 0 : PhoneBar.height)
            .environment(\.phoneHideBar, { inThread = $0 })
            .toolbarVisibility(.hidden, for: .tabBar)
    }

    /// Trang nằm trong ``NavigationStack`` (Tin nhắn, phân hệ ghim, Tất cả): vùng an toàn của thanh dưới không lọt vào trong ⇒ chừa đáy cho
    /// phần cuộn, để dòng cuối cuộn lên được khỏi thanh.
    private func stackPage(_ content: some View) -> some View {
        page(content.contentMargins(.bottom, barHidden ? 0 : PhoneBar.height, for: .scrollContent))
    }

    private var items: [PhoneBarItem] {
        let unread = desk.unread + (desk.talk?.unread ?? 0)
        var r = [PhoneBarItem(tab: .rail(.assistant), title: "Trợ lý", symbol: "sparkles", badge: 0),
                 PhoneBarItem(tab: .rail(.desk), title: "Việc", symbol: "checklist", badge: desk.deskPage?.count ?? 0)]
        if showsMessages { r.append(PhoneBarItem(tab: .rail(.messages), title: "Tin nhắn", symbol: "bubble.left.and.bubble.right", badge: unread)) }
        r += pinnedSpaces.map { PhoneBarItem(tab: .pinned($0.key), title: $0.title, symbol: SymbolMap.name($0.icon), badge: 0) }
        r.append(PhoneBarItem(tab: .all, title: "Tất cả", symbol: "square.grid.2x2", badge: showsMessages ? 0 : unread))   // Tin nhắn bỏ ghim ⇒ số dồn về đây
        return r
    }

    private var barHidden: Bool {
        keyboardUp || inThread || menuHidden
    }

    var body: some View {
        TabView(selection: selection) {
            Tab(value: PhoneTab.rail(.assistant)) { page(menuHideable(ChatColumn())) }
            Tab(value: PhoneTab.rail(.desk)) { page(menuHideable(DeskColumn())) }
            if showsMessages {
                Tab(value: PhoneTab.rail(.messages)) { stackPage(menuHideable(PhoneMessages())) }
            }
            ForEach(pinnedSpaces, id: \.key) { w in
                Tab(value: PhoneTab.pinned(w.key)) { stackPage(menuHideable(PhoneWorkspaceTab(ws: w))) }
            }
            Tab(value: PhoneTab.all) { stackPage(menuHideable(PhoneAllItems(tabHeader: true))) }
        }
        .background(Color.canvas.ignoresSafeArea())
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { _ in keyboardUp = true }
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillHideNotification)) { _ in keyboardUp = false }
        .onChange(of: desk.section) { local = nil }
        .task { if ProcessInfo.processInfo.environment["BARISTA_SECTION"] == "all" { local = .all } }   // dev: chụp trình giả lập
    }
}

/// Phần đáy NỔI trên nội dung (menu, ô tìm): nội dung cuộn chạy xuống dưới nó và mờ dần — không còn dải nền riêng cắt ngang danh sách.
/// iOS 26 có sẵn hiệu ứng mép cuộn; bản cũ phủ một lớp chuyển sắc.
struct FloatingBottom<Bar: View>: ViewModifier {
    @ViewBuilder var bar: () -> Bar

    func body(content: Content) -> some View {
        #if compiler(>=6.2)
        if #available(iOS 26, *) {
            content.safeAreaBar(edge: .bottom, spacing: 0) { faded }.scrollEdgeEffectStyle(.soft, for: .bottom)
        } else { content.safeAreaInset(edge: .bottom, spacing: 0) { faded } }
        #else
        content.safeAreaInset(edge: .bottom, spacing: 0) { faded }
        #endif
    }

    /// Mép cuộn của hệ thống mờ nhẹ quá, chữ phía sau vẫn đọc được ⇒ thêm lớp chuyển sang màu nền.
    private var faded: some View {
        bar().background(LinearGradient(stops: [.init(color: Color.canvas.opacity(0), location: 0),
                                                .init(color: Color.canvas.opacity(0.85), location: 0.45),
                                                .init(color: Color.canvas, location: 1)], startPoint: .top, endPoint: .bottom)
            .ignoresSafeArea(edges: .bottom))
    }
}

extension EnvironmentValues {
    /// Chiều cao thanh dưới đang hiện (0 = ẩn / không có) — cho phần đáy vẽ bên trong ``NavigationStack``.
    @Entry var phoneBarInset: CGFloat = 0
    /// Màn đẩy vào (cuộc trò chuyện) xin cất thanh dưới.
    @Entry var phoneHideBar: (Bool) -> Void = { _ in }
}

private struct PhoneBarItem: Identifiable {
    let tab: PhoneTab
    let title: String
    let symbol: String
    let badge: Int
    var id: PhoneTab { tab }
}

/// Thanh dưới gọn: không khung kính, không thu nhỏ; biểu tượng + chữ (chữ giữ cho dễ hiểu). Đứng yên thì mục đang chọn chỉ có biểu tượng đặc,
/// không nền. Chạm mục khác thì MỘT giọt nước hiện ra, chạy sang, giãn như nước rồi tan; giữ rồi rê ngón tay thì giọt đi theo, thả ở đâu chọn ở đó.
/// Máy bật "Giảm chuyển động" ⇒ đổi thẳng, không có giọt nước.
private struct PhoneBar: View {
    let items: [PhoneBarItem]
    @Binding var selection: PhoneTab
    @Environment(\.accessibilityReduceMotion) private var still
    @State private var width: CGFloat = 0
    @State private var finger: CGFloat?   // đang rê: chỗ ngón tay
    @State private var flowing = false    // giọt nước chỉ hiện khi đang chạy

    static let height: CGFloat = 42   // mục 48 + đệm trên 4 − lấn đáy 10
    private static let drop = CGSize(width: 76, height: 48)

    private var slot: CGFloat { width / CGFloat(max(items.count, 1)) }
    private var chosen: Int? { items.firstIndex { $0.tab == selection } }
    /// Mục nằm dưới giọt nước lúc này (khi rê thì theo ngón tay, chưa đổi màn).
    private var under: Int? { finger.map { min(items.count - 1, max(0, Int($0 / max(slot, 1)))) } ?? chosen }

    var body: some View {
        HStack(spacing: 0) {
            ForEach(Array(items.enumerated()), id: \.element.id) { i, item in
                let on = under == i
                Button { pick(item.tab) } label: {
                    VStack(spacing: 2) {
                        Image(systemName: item.symbol)
                            .symbolVariant(on ? .fill : .none)
                            .font(.system(size: 17, weight: .medium))
                            .frame(height: 21)
                        Text(item.title).font(.system(size: 12, weight: on ? .semibold : .medium)).lineLimit(1).minimumScaleFactor(0.75)
                    }
                        .foregroundStyle(on ? Color.primary : Color.secondary)
                        .padding(.horizontal, 4)
                        .frame(width: min(Self.drop.width, max(slot, 44)), height: Self.drop.height)
                        .overlay(alignment: .topTrailing) {
                            if item.badge > 0 {
                                Text(item.badge > 99 ? "99+" : "\(item.badge)")
                                    .font(.system(size: 11, weight: .semibold)).foregroundStyle(.white)
                                    .padding(.horizontal, 5).frame(minWidth: 17, minHeight: 17)
                                    .background(Capsule().fill(Color.bad))
                                    .offset(x: -8, y: 1)
                            }
                        }
                        .frame(maxWidth: .infinity)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(item.title)
                .accessibilityValue(item.badge > 0 ? "\(item.badge) mới" : "")
                .accessibilityAddTraits(chosen == i ? .isSelected : [])
            }
        }
        .background(alignment: .leading) { if width > 0, let under { waterDrop(at: under) } }
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
        .highPriorityGesture(DragGesture(minimumDistance: 8)   // rê thì nút bên dưới nhường, không bật ngược về mục cũ
            .onChanged { g in withAnimation(still ? nil : .interactiveSpring(response: 0.22, dampingFraction: 0.75)) { finger = min(max(g.location.x, slot / 2), width - slot / 2) } }
            .onEnded { _ in
                let to = under
                withAnimation(still ? nil : .spring(response: 0.36, dampingFraction: 0.7)) {
                    finger = nil
                    if let to { selection = items[to].tab }
                }
            })
        .sensoryFeedback(.selection, trigger: under)
        .onChange(of: under) { old, new in if old != nil && new != nil && !still { flowing = true } }
        .task(id: Flow(on: flowing, at: under, held: finger != nil)) {
            guard flowing, finger == nil else { return }
            try? await Task.sleep(for: .milliseconds(420))   // chạy xong thì tan
            if !Task.isCancelled { flowing = false }
        }
        .padding(.horizontal, 20).padding(.top, 4)
        .padding(.bottom, -10)   // hạ sát đáy như ChatGPT: lấn một phần vùng an toàn, vẫn trên vạch home
    }

    private struct Flow: Equatable { let on: Bool, at: Int?, held: Bool }

    private func pick(_ tab: PhoneTab) { withAnimation(still ? nil : .spring(response: 0.36, dampingFraction: 0.7)) { selection = tab } }

    /// Chỗ đứng chạy bằng lò xo; mỗi lần sang mục khác thì giãn ngang, dẹt xuống rồi đàn hồi về dáng cũ.
    private func waterDrop(at i: Int) -> some View {
        let w = min(Self.drop.width, max(slot, 44))
        let x = finger ?? slot * (CGFloat(i) + 0.5)
        return Color.clear
            .frame(width: w, height: Self.drop.height)
            .modifier(WaterDrop())
            .keyframeAnimator(initialValue: CGSize(width: 1, height: 1), trigger: i) { drop, size in
                drop.scaleEffect(x: still ? 1 : size.width, y: still ? 1 : size.height)
            } keyframes: { _ in
                KeyframeTrack(\.width) { CubicKeyframe(1.24, duration: 0.12); SpringKeyframe(1, duration: 0.4, spring: .init(response: 0.3, dampingRatio: 0.55)) }
                KeyframeTrack(\.height) { CubicKeyframe(0.86, duration: 0.12); SpringKeyframe(1, duration: 0.4, spring: .init(response: 0.3, dampingRatio: 0.55)) }
            }
            .scaleEffect(finger == nil || still ? 1 : 1.1)
            .offset(x: x - w / 2)
            .opacity(flowing ? 1 : 0).animation(.easeOut(duration: flowing ? 0.06 : 0.22), value: flowing)
            .allowsHitTesting(false).accessibilityHidden(true)
    }
}

/// Mặt nước: kính trong của iOS 26 trở lên; máy cũ hơn là viên xám nhạt.
private struct WaterDrop: ViewModifier {
    func body(content: Content) -> some View {
        #if compiler(>=6.2)
        if #available(iOS 26, *) { content.glassEffect(.regular.tint(Color.primary.opacity(0.07)), in: Capsule()) } else { plain(content) }
        #else
        plain(content)
        #endif
    }
    private func plain(_ content: Content) -> some View { content.background(Capsule().fill(Color.primary.opacity(0.11))) }
}

/// Tab của phân hệ đã ghim: các màn của phân hệ đó (đúng quyền người xem), bấm ⇒ khung làm việc trượt lên. Bỏ ghim ở đầu tab.
struct PhoneWorkspaceTab: View {
    @Environment(Desk.self) private var desk
    let ws: Workspace

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                let item = desk.rail.all.first { $0.ws.key == ws.key }
                PhoneTabHeader(title: ws.title, subtitle: "\(ws.screens.count) màn", hasActions: item != nil) {
                    if let item {
                        Button { Task { await desk.togglePin(item) } } label: { PhoneHeaderGlyph(symbol: item.pinned ? "pin.slash" : "pin") }
                            .buttonStyle(.plain).accessibilityLabel(item.pinned ? "Bỏ ghim ứng dụng" : "Ghim ứng dụng")
                    }
                }
                List { ForEach(ws.screens) { PhoneScreenRow(screen: $0, workspace: ws.key) } }
            }
            .background(Color(uiColor: .systemGroupedBackground).ignoresSafeArea())
            .toolbarVisibility(.hidden, for: .navigationBar)
        }
    }
}

/// Một màn trong danh sách ("Tất cả", tab phân hệ ghim): ô biểu tượng + tên (+ nhóm). Bấm ⇒ mở ở khung làm việc.
/// Luật ghim (anh Anh 25/11): ghim MÀN (menu con) ⇒ hàng ô nhanh của Khung làm việc; ghim PHÂN HỆ (menu chính) ⇒ thanh dưới / thanh bên.
struct PhoneScreenRow: View {
    @Environment(Desk.self) private var desk
    let screen: ScreenSpec
    var workspace: String? = nil   // nil (vd hộp phiếu duyệt) ⇒ không ghim được
    var caption: String? = nil   // "" ⇒ không dòng phụ
    var titleLines = 1

    var body: some View {
        let pinned = workspace.map { desk.isPinned(screen, in: $0) } ?? false
        Button { withAnimation(.snappy) { desk.open(.screen(screen), show: true) } } label: {
            HStack(spacing: 12) {
                IconTile(symbol: screen.icon, tint: screen.tintColor, size: 30)
                VStack(alignment: .leading, spacing: 1) {
                    Text(screen.title).font(.t16).foregroundStyle(Color.primary).lineLimit(titleLines)
                    let c = caption ?? screen.group
                    if !c.isEmpty { Text(c).font(.t12).foregroundStyle(.secondary).lineLimit(1) }
                }
                Spacer(minLength: 8)
                if pinned { Image(systemName: "pin.fill").font(.system(size: 12)).foregroundStyle(Color.accent) }
            }
        }
        .swipeActions(edge: .trailing) { pinButton(pinned) }
        .contextMenu { pinButton(pinned) }
    }

    @ViewBuilder private func pinButton(_ pinned: Bool) -> some View {
        if let workspace {
            Button { Task { await desk.togglePin(screen: screen, in: workspace) } } label: {
                Label(pinned ? "Bỏ ghim" : "Ghim vào Khung làm việc", systemImage: pinned ? "pin.slash" : "pin")
            }
            .tint(pinned ? .gray : .accent)
        }
    }
}

// MARK: - Tất cả

/// Tab "Tất cả" (rà iPhone 25/11): mọi màn theo phân hệ — đúng quyền người xem, cùng luật với thanh bên của Mac (``RailLayout``): phân hệ theo vai
/// + đã ghim lên đầu, mọi phân hệ khác gấp trong "Tất cả mục" có nút ghim / bỏ ghim. Bấm một màn ⇒ khung làm việc trượt lên.
struct PhoneAllItems: View {
    @Environment(Desk.self) private var desk
    @Environment(\.phoneBarInset) private var barInset
    @State private var searching = false
    var tabHeader = false   // là tab dưới ⇒ đầu khung chung; trong tờ / cột bên khi cầm ngang ⇒ thanh tiêu đề hệ thống như cũ

    var body: some View {
        let layout = desk.rail
        NavigationStack {
            VStack(spacing: 0) {
            if tabHeader {
                PhoneTabHeader(title: "Tất cả", subtitle: "Mọi ứng dụng bạn được xem", hasActions: false) { EmptyView() }
            }
            List {
                    // rà 25/11: "Tất cả" chỉ còn MỘT danh sách — Tin nhắn + mọi phân hệ (gấp / mở xem màn, ghim / bỏ ghim). Màn theo vai đã ở
                    // thanh dưới / Khung làm việc, phiếu duyệt ở ô nhanh của Khung làm việc ⇒ không lặp ở đây.
                    Section("Tất cả mục") {
                        PhoneMessagesRow()
                        ForEach(layout.all) { i in
                            if i.ws.screens.count == 1, let only = i.ws.screens.first {   // một màn duy nhất: bấm là mở, không xổ ra thêm một dòng trùng tên
                                moduleLabel(i) { desk.open(.screen(only), show: true) }
                            } else {
                                DisclosureGroup {
                                    if i.ws.key == "settings" {
                                        let groups = i.ws.screens.reduce(into: [String]()) { if !$0.contains($1.group) { $0.append($1.group) } }
                                        ForEach(groups, id: \.self) { group in
                                            DisclosureGroup(group) {
                                                ForEach(i.ws.screens.filter { $0.group == group }) { PhoneScreenRow(screen: $0, workspace: i.ws.key) }
                                            }
                                        }
                                    } else {
                                        ForEach(i.ws.screens) { PhoneScreenRow(screen: $0, workspace: i.ws.key) }
                                    }
                                } label: {
                                    moduleLabel(i)
                                }
                            }
                        }
                    }
            }
            }
            .background(Color(uiColor: .systemGroupedBackground).ignoresSafeArea())
            .navigationTitle("Tất cả")
            .navigationBarTitleDisplayMode(.inline)
            .toolbarVisibility(tabHeader ? .hidden : .automatic, for: .navigationBar)
            // ô tìm ở ĐÁY, ngay trên thanh menu (vừa tầm ngón cái). Tự vẽ: thanh tab hệ thống ẩn thì ``searchable`` vẫn đứng ở đầu trang
            .modifier(FloatingBottom { searchField.padding(.bottom, barInset) })
        }
    }

    private func moduleLabel(_ i: RailLayout.Item, open: (() -> Void)? = nil) -> some View {
        let name = HStack(spacing: 12) {
            IconTile(symbol: i.ws.icon, tint: i.ws.screens.first?.tintColor ?? .accent, size: 30)
            Text(i.ws.title).font(.t16).foregroundStyle(Color.primary).lineLimit(1)
            Spacer(minLength: 8)
        }
        return HStack(spacing: 12) {
            if let open { Button(action: open) { name.contentShape(Rectangle()) }.buttonStyle(.plain) } else { name }
            Button { Task { await desk.togglePin(i) } } label: {
                Image(systemName: i.pinned ? "pin.fill" : "pin")
                    .font(.system(size: 17, weight: .medium))
                    .foregroundStyle(i.pinned ? Color.accent : Color.secondary)
                    .frame(width: 40, height: 36)
            }
            .buttonStyle(.borderless)
            .accessibilityLabel(i.pinned ? "Bỏ ghim \(i.ws.title)" : "Ghim \(i.ws.title) xuống thanh dưới")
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

/// Dòng "Tin nhắn" đầu "Tất cả": bấm ⇒ mở Tin nhắn (tạm lên thanh dưới nếu đã bỏ ghim); nút ghim ⇒ giữ / bỏ Tin nhắn ở thanh dưới.
private struct PhoneMessagesRow: View {
    @Environment(Desk.self) private var desk
    @AppStorage(phoneMessagesPinnedKey) private var pinned = true

    var body: some View {
        let unread = desk.unread + (desk.talk?.unread ?? 0)
        HStack(spacing: 12) {
            Button { desk.section = .messages } label: {
                HStack(spacing: 12) {
                    IconTile(symbol: "bubble.left.and.bubble.right", tint: .accent, size: 30)
                    Text("Tin nhắn").font(.t16).foregroundStyle(Color.primary).lineLimit(1)
                    Spacer(minLength: 8)
                    if unread > 0 {
                        Text("\(unread)").font(.t12m).monospacedDigit().foregroundStyle(.white)
                            .padding(.horizontal, 7).frame(minWidth: 22, minHeight: 22).background(Capsule().fill(Color.bad))
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            Button { withAnimation(.snappy) { pinned.toggle() } } label: {
                Image(systemName: pinned ? "pin.fill" : "pin")
                    .font(.system(size: 17, weight: .medium))
                    .foregroundStyle(pinned ? Color.accent : Color.secondary)
                    .frame(width: 40, height: 36)
            }
            .buttonStyle(.borderless)
            .accessibilityLabel(pinned ? "Bỏ ghim Tin nhắn khỏi thanh dưới" : "Ghim Tin nhắn xuống thanh dưới")
        }
    }
}

// MARK: - Giọng nói (màn riêng)

/// Chạm quả cầu / nút sóng âm: màn RIÊNG, nền sáng như app Phê Nâu ("Trợ lý AI") — tên + một dòng hướng dẫn ở đầu, thẻ trợ lý mở trong lúc nói ở
/// giữa (nhiều thẻ ⇒ chip), khối Siri NỔI ở đáy. Không lẫn với lịch sử chat; ✕ ⇒ ``Desk.stopVoiceMode`` ⇒ về chat, thẻ vẫn ở Khung làm việc.
struct PhoneVoice: View {
    @Environment(Desk.self) private var desk
    @State private var picked: String?
    @State private var grown = false   // khối Siri nở ra sau khi nền đã vào

    static let spring = Animation.spring(response: 0.5, dampingFraction: 0.84)

    private var items: [CanvasItem] { desk.voiceOpened.compactMap { id in desk.canvas.first { $0.id == id } } }

    var body: some View {
        let items = self.items
        let current = items.first { $0.id == picked } ?? items.last
        // như màn "Trợ lý AI" của app Phê Nâu: thẻ ở trên, khối Siri ở DƯỚI (không nổi đè lên thẻ ⇒ không phải đo / chừa chỗ theo chiều cao khối);
        // có thẻ thì nền đổi sang màu thẻ. Bàn phím (gõ thay nói) đẩy khối Siri lên theo vùng an toàn của SwiftUI.
        VStack(alignment: .leading, spacing: 8) {
            if current == nil {   // có thẻ ⇒ thẻ chiếm cả màn, không còn dòng tên / hướng dẫn
                VStack(alignment: .leading, spacing: 4) {
                    Text("Trợ lý AI").font(.t20)
                    Text("Nói chuyện với trợ lý của bạn — hoặc gõ / bấm một gợi ý bên dưới.").font(.t14).foregroundStyle(.secondary)
                }
                .padding(.horizontal, 16).padding(.top, 12)
            }
            if items.count > 1 {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(items) { it in
                            Button { withAnimation(.snappy) { picked = it.id } } label: {
                                Text(it.title).font(.t12m).lineLimit(1).frame(maxWidth: 180)
                                    .padding(.horizontal, 10).padding(.vertical, 6)
                                    .background(Capsule().fill(it.id == current?.id ? Color.surface : Color.primary.opacity(0.05)))
                                    .foregroundStyle(it.id == current?.id ? Color.primary : Color.secondary)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .padding(.horizontal, 12)
                }
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 4)
            }
            if let current {
                CardFrame(item: current, onClose: { withAnimation(.snappy) { desk.voiceOpened.removeAll { $0 == current.id } } })
                    .id(current.id)
                    .frame(maxHeight: .infinity)
                    .padding(.horizontal, 8)
                    .padding(.top, items.count > 1 ? 0 : 4)
                    .transition(.opacity)
            } else {
                Spacer(minLength: 0)
            }
            SiriPill()
                .shadow(color: .black.opacity(0.18), radius: 14, y: 4)
                .padding(.horizontal, 10).padding(.bottom, 8)
                .scaleEffect(grown ? 1 : 0.2, anchor: .bottomTrailing)   // nút sóng âm ở góc phải ô nhập ⇒ nở từ đó
                .opacity(grown ? 1 : 0)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(Color.canvas.ignoresSafeArea())
        .animation(.snappy, value: desk.voiceOpened)
        .onAppear {
            UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)   // bàn phím chat không nằm dưới lớp phủ
            withAnimation(Self.spring.delay(0.05)) { grown = true }
        }
    }
}

// MARK: - Khung làm việc (sheet)

/// Khung làm việc trên iPhone: đầu khung một hàng (tên phân hệ đang xem · thẻ đã mở · tải lại · thu), rồi MENU CON của phân hệ đó (chip kéo ngang,
/// đủ tên, màn đang mở tô viền — như menu con trên web), còn lại dành hết cho thẻ. Thẻ không thuộc phân hệ nào (thẻ trợ lý) ⇒ hàng chip là bộ ghim
/// chung. Rà 01/12 (anh Anh): hàng 4 ô nhanh cũ cắt chữ ("Khách & l…") và là lối tắt của phân hệ KHÁC nằm trên thẻ của phân hệ này; hàng chip thẻ
/// đã mở thứ hai gây rối ⇒ gom vào nút "thẻ đã mở" ở đầu khung.
struct PhoneCanvas: View {
    @Environment(Desk.self) private var desk
    @Environment(\.dismiss) private var dismiss

    /// Phân hệ chứa màn đang mở (nil: thẻ trợ lý / trình tạo app).
    private var module: Workspace? {
        guard case .screen(let s)? = desk.active else { return nil }
        return desk.manifest?.workspaces.first { ws in ws.screens.contains { $0.key == s.key && $0.query == s.query } }
    }

    var body: some View {
        if desk.builder == nil, let hero = desk.active, desk.fills(hero) {
            CardFrame(item: hero, headless: true, bare: true).id(hero.id).environment(\.stageClose, { dismiss() })
                .background(Color.surface.ignoresSafeArea())
        } else { framed }
    }

    private var framed: some View {
        let ws = module
        return VStack(spacing: 10) {
            // Đầu khung: tên phân hệ, "…" và nút THU XUỐNG (thẻ vẫn còn đó ⇒ "v", không phải "✕"); ngay dưới là hàng màn cuộn ngang
            HStack(spacing: 8) {
                Text(ws?.title ?? heading).font(.t20).lineLimit(1).minimumScaleFactor(0.8)
                Spacer(minLength: 4)
                SwiftUI.Menu {
                    if desk.activeScreenMenu.isEmpty {
                        Button("Tải lại", systemImage: "arrow.clockwise") { desk.canvasRev += 1 }
                    } else {
                        ForEach(desk.activeScreenMenu) { a in Button(a.title, role: a.destructive ? .destructive : nil) { a.run() } }
                    }
                    if desk.canvas.count > 1 {
                        Section("Đã mở") {
                            ForEach(desk.canvas) { c in
                                Button { withAnimation(.snappy) { desk.activeId = c.id } } label: {
                                    Label(c.title, systemImage: c.id == desk.activeId ? "checkmark" : SymbolMap.name(c.style.symbol))
                                }
                            }
                        }
                        Button("Đóng các thẻ khác", systemImage: "xmark.square", role: .destructive) {
                            withAnimation(.snappy) { for c in desk.canvas where c.id != desk.activeId { desk.close(c.id) } }
                        }
                    }
                } label: {
                    Image(systemName: "ellipsis").font(.system(size: 17, weight: .medium)).foregroundStyle(Color.primary)
                        .frame(width: 40, height: 40).contentShape(Circle())
                }
                .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden)
                .modifier(PhoneGlass(shape: Circle())).accessibilityLabel("Thêm")
                Button { dismiss() } label: {
                    Image(systemName: "chevron.down").font(.system(size: 17, weight: .medium)).foregroundStyle(Color.primary)
                        .frame(width: 40, height: 40).contentShape(Circle())
                }
                .buttonStyle(.plain).modifier(PhoneGlass(shape: Circle())).accessibilityLabel("Về trò chuyện")
            }
            .padding(.leading, 16).padding(.trailing, 12).padding(.top, 14)

            if desk.builder == nil { screenStrip(ws) }

            if let hero = desk.active {
                CardFrame(item: hero, headless: true)
                    .id(hero.id)
                    .padding(.horizontal, 12).padding(.bottom, 8)
                    .transition(.opacity)
            } else {
                Spacer()
                Text("Hỏi trợ lý hoặc bấm một mục ở trên — thông tin sẽ hiện ở đây.")
                    .font(.t14).foregroundStyle(.secondary).multilineTextAlignment(.center).padding(32)
                Spacer()
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(Color.canvas)
        .animation(.snappy, value: desk.activeId)
    }

    /// Đầu khung nói tên MÀN đang xem; thẻ đề xuất / kết quả tự có đầu riêng bên trong ⇒ giữ tên chung.
    private var heading: String {
        if desk.builder != nil { return "Xem trước app" }
        if case .screen(let s)? = desk.active { return s.title }
        return "Khung làm việc"
    }

    /// Hàng màn của phân hệ, cuộn ngang. Màn đã được máy chủ gộp thành tab chỉ đứng MỘT viên (một tầng); các tab nằm trong màn.
    @ViewBuilder private func screenStrip(_ ws: Workspace?) -> some View {
        let all = ws?.screens ?? desk.contextPins
        let current: ScreenSpec? = { if case .screen(let s)? = desk.active { return s }; return nil }()
        // màn là tab của mục khác không đứng riêng; mục gốc không có trong quyền của người này thì vẫn hiện
        let entries = all.filter { s in s.tab_of == nil || !all.contains { $0.key == s.tab_of } }
        let waiting = desk.inboxCount > 0 ? desk.manifest?.inbox : nil
        if entries.count > 1 || waiting != nil || (current == nil && !entries.isEmpty) {   // một màn duy nhất: tên đã ở đầu khung
            ScrollViewReader { proxy in
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        if let inbox = waiting {
                            chip("checkmark.seal.fill", "\(desk.inboxCount) chờ duyệt", .white, fill: .ok, on: desk.activeId == CanvasItem.screen(inbox).id) {
                                desk.open(.screen(inbox), show: true)
                            }
                        }
                        ForEach(entries) { s in
                            let here = current.map { $0.key == s.key || $0.tab_of == s.key } ?? false
                            chip(s.icon, s.title, s.tintColor, on: here) { show(s, from: current) }.id(s.key)
                        }
                    }
                    .padding(.horizontal, 12)
                }
                .onAppear { proxy.scrollTo(current?.tab_of ?? current?.key, anchor: .center) }
                .onChange(of: current?.key) { withAnimation(.snappy) { proxy.scrollTo(current?.tab_of ?? current?.key, anchor: .center) } }
            }
        }
    }

    /// Cùng nhóm tab ⇒ đổi tại chỗ (thẻ giữ chỗ trên khung); khác ⇒ mở màn.
    private func show(_ screen: ScreenSpec, from current: ScreenSpec?) {
        if screen.key == current?.key { return }
        if let current, current.tab_group?.contains(where: { $0.key == screen.key }) == true {
            desk.switchScreen(from: current, to: screen)
        } else {
            desk.open(.screen(screen), show: true)
        }
    }

    /// Một mục: biểu tượng tô màu + đủ tên; mục đang mở tô nền + viền.
    private func chip(_ icon: String, _ label: String, _ tint: Color, fill: Color? = nil, on: Bool, _ action: @escaping () -> Void) -> some View {
        Button { withAnimation(.snappy) { action() } } label: {
            HStack(spacing: 6) {
                Image(systemName: SymbolMap.name(icon)).font(.system(size: 13, weight: .semibold)).foregroundStyle(tint)
                Text(label).font(.t14m).lineLimit(1)
                    .foregroundStyle(fill != nil ? Color.white : on ? Color.primary : Color.secondary)
            }
            .padding(.horizontal, 12).frame(height: 34)
            .background(Capsule().fill(fill ?? (on ? Color.surface : Color.primary.opacity(0.05))))
            .overlay(Capsule().strokeBorder(on ? Color.accent : Color.clear, lineWidth: 1.2))
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

}

// MARK: - Tin nhắn

/// Đường đi trong tab "Tin nhắn": danh sách → một cuộc trò chuyện (``around`` = mở quanh một tin, từ kết quả tìm) / thông báo hệ thống.
enum PhoneRoute: Hashable {
    case thread(TalkInbox.Item, around: Int?)
    case notices
}

/// Tab "Tin nhắn" — cùng nội dung cột "Tin nhắn" của Mac (MessagesColumn): thông báo, phiếu chờ duyệt, tin riêng, phòng, trao đổi trên hồ sơ;
/// server quyết nhóm (``section``) và số chưa đọc. Đường đi đồng bộ với ``Desk.messagesPane`` ⇒ thông báo đẩy / kết quả tìm / "Nhắn riêng"
/// mở đúng cuộc như trên Mac.
struct PhoneMessages: View {
    @Environment(Desk.self) private var desk
    /// Cầm ngang / màn mở (03/12, như app Tin nhắn): cột này CHỈ là danh sách, cuộc đang mở hiện ở ngăn phải (``PhoneRailShell``).
    /// Không nil ⇒ chế độ chia đôi; nhận cuộc mở từ kết quả tìm kèm số tin cần cuộn tới.
    var splitOpen: ((TalkInbox.Item, Int?) -> Void)? = nil
    @Environment(\.columnTopPadding) private var columnTop
    @State private var path: [PhoneRoute] = []
    @State private var newDirect = false
    @State private var newRoom = false
    @State private var q = ""
    @FocusState private var searchOn: Bool
    @State private var found: [Hit] = []
    @State private var searching = false

    struct Hit: Identifiable {
        let id: String
        let group, title, subtitle: String
        let open: CardPage.Open
    }

    var body: some View {
        NavigationStack(path: $path) {
            // đầu cột TỰ VẼ, cùng dáng Trợ lý / Việc (☰ · tên căn trái + dòng phụ · viên kính hai nút), cùng cao 40 ⇒ thẳng hàng đầu Khung
            // làm việc khi nằm ngang (rà 03/12: thanh điều hướng của hệ thống cao / lề khác, tiêu đề giữa ⇒ lệch). Vào một cuộc ⇒ thanh hệ thống có nút quay lại.
            VStack(spacing: 0) {
                header
                searchField
                Group {
                    if q.trimmingCharacters(in: .whitespaces).isEmpty { inbox } else { results }
                }
                // chạm / kéo ngoài ô tìm ⇒ cất bàn phím (cử chỉ song song: dòng trong danh sách vẫn bấm được)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top).contentShape(Rectangle())
                .scrollDismissesKeyboard(.immediately)
                .simultaneousGesture(TapGesture().onEnded { searchOn = false })
            }
            .background(WA.wall.ignoresSafeArea())
            .toolbarVisibility(.hidden, for: .navigationBar)
            .navigationDestination(for: PhoneRoute.self) { r in
                switch r {
                case .thread(let item, let around): PhoneThread(item: item, around: around)
                case .notices: PhoneNotices()
                }
            }
        }
        .onAppear { sync() }
        .onChange(of: desk.messagesPane) { sync() }
        .onChange(of: path) { if splitOpen == nil && path.isEmpty && desk.messagesPane != .list { desk.closeTalk() } }
        .sheet(isPresented: $newDirect) { PhoneNewDirect().environment(desk) }
        .sheet(isPresented: $newRoom) { PhoneNewRoom().environment(desk) }
        .task {
            // tin mới tới qua kênh hộp tin (Desk.startTalk); đọc lại thưa định kỳ chỉ để đỡ khi kênh rớt
            while !Task.isCancelled {
                await desk.refreshTalk()
                try? await Task.sleep(for: .seconds(120))
            }
        }
        .task(id: q) { await search() }
        .task {   // dev: chụp trình giả lập
            if ProcessInfo.processInfo.environment["BARISTA_NEW_DIRECT"] != nil { newDirect = true }
            if ProcessInfo.processInfo.environment["BARISTA_NEW_ROOM"] != nil { newRoom = true }
        }
    }

    /// ``Desk.messagesPane`` (ai cũng đặt được: bấm thông báo, đẩy, form "Nhắn riêng") ⇒ đường đi của tab.
    private var header: some View {
        let unread = desk.unread + (desk.talk?.unread ?? 0)
        return PhoneTabHeader(title: "Tin nhắn", subtitle: unread > 0 ? "\(unread) chưa đọc" : "Riêng · phòng · hồ sơ", top: columnTop, hasActions: desk.talk != nil) {
            // hai nút cùng nét, cùng cỡ: bút = nhắn riêng, hai ô vuông + dấu cộng = lập phòng
            if desk.talk?.can_start_direct == true {
                Button { newDirect = true } label: { PhoneHeaderGlyph(symbol: "square.and.pencil") }
                    .buttonStyle(.plain).accessibilityLabel("Nhắn riêng")
            }
            Button { newRoom = true } label: { PhoneHeaderGlyph(symbol: "plus.square.on.square") }
                .buttonStyle(.plain).accessibilityLabel("Tạo phòng nhắn tin")
        }
    }

    private var searchField: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
            TextField("", text: $q, prompt: Text("Tìm tin nhắn, tệp, khách…").foregroundStyle(Color.secondary))
                .focused($searchOn).submitLabel(.search).autocorrectionDisabled()
            if !q.isEmpty {
                Button { q = "" } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary) }
                    .buttonStyle(.plain).accessibilityLabel("Xoá chữ tìm")
            }
        }
        .font(.t14)
        .padding(.horizontal, 12).frame(height: 38)
        .background(Capsule().fill(Color.primary.opacity(0.06)))
        .padding(.horizontal, 14).padding(.bottom, 6)
    }

    private func sync() {
        if splitOpen != nil { if !path.isEmpty { path = [] }; return }   // chia đôi: không đẩy màn, ngăn phải vẽ cuộc đang mở
        switch desk.messagesPane {
        case .list:
            if !path.isEmpty { path = [] }
        case .notices:
            if path.last != .notices { path = [.notices] }
        case .thread(let item):
            if case .thread(let cur, _)? = path.last, cur.subject_id == item.subject_id { return }
            path = [.thread(item, around: nil)]
        }
    }

    // MARK: danh sách

    private var inbox: some View {
        List {
            Section {
                row(title: "Thông báo", tag: ("Hệ thống", .orange), preview: desk.notices.first?.title ?? "Chưa có thông báo",
                    stamp: desk.notices.first.map { Fmt.stamp($0.created_at) } ?? "", unread: desk.unread) {
                    IconTile(symbol: "bell.fill", tint: .orange, size: 44)
                } action: { desk.messagesPane = .notices }
                if let inbox = desk.manifest?.inbox, desk.inboxCount > 0 {
                    row(title: "Phiếu chờ duyệt", tag: ("Hệ thống", .orange), preview: "\(desk.inboxCount) phiếu chờ anh/chị duyệt",
                        stamp: "", unread: desk.inboxCount) {
                        IconTile(symbol: "checkmark.seal.fill", tint: .green, size: 44)
                    } action: { withAnimation(.snappy) { desk.open(.screen(inbox), show: true) } }
                }
            }
            if let talk = desk.talk {
                let directs = talk.items.filter { $0.section == "direct" }
                let rooms = talk.items.filter { $0.section == "room" }
                let records = talk.items.filter { $0.section != "direct" && $0.section != "room" }
                if !directs.isEmpty {
                    Section {
                        ForEach(directs) { item in
                            thread(item) { Initials(name: item.title, size: 44) }
                        }
                    } header: { header("Tin riêng") }
                }
                Section {
                    if rooms.isEmpty { hint("Chưa ở phòng nào. Bấm ＋ ở góc trên để lập phòng đội / dự án.") }
                    ForEach(rooms) { item in
                        thread(item) { RoomAvatar(name: item.title, size: 44) }
                    }
                } header: { header("Phòng") }
                Section {
                    if records.isEmpty {
                        hint("Chưa có trao đổi nào. Mở một khách / hồ sơ và nhắn trong khối “Trao đổi” — @nhắc tên để đồng nghiệp nhận được.")
                    }
                    ForEach(records) { item in
                        let style = ModuleStyle.of(item.subject_kind)
                        thread(item, tag: (item.kind_label, .secondary)) { IconTile(symbol: style.symbol, tint: style.tint, size: 44) }
                    }
                } header: { header("Trao đổi trên hồ sơ") }
            } else {
                hint("Gói Trao đổi chưa bật cho công ty này, hoặc anh/chị chưa được dùng.")
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(WA.wall)
        .refreshable {
            await desk.refreshTalk()
            await desk.refreshNotices(announce: false)
        }
    }

    private func thread<Icon: View>(_ item: TalkInbox.Item, tag: (String, Color)? = nil, @ViewBuilder icon: () -> Icon) -> some View {
        row(title: item.title, tag: tag, preview: item.preview, stamp: Fmt.stamp(item.at), unread: item.unread, muted: item.muted == true,
            mentioned: item.mentioned > 0, selected: splitOpen != nil && isOpen(item), icon: icon) { desk.openTalk(item) }
            .swipeActions(edge: .trailing) {
                if !item.thread_id.isEmpty, item.inactive != true {
                    Button { Task { await mute(item) } } label: {
                        Label(item.muted == true ? "Bật thông báo" : "Tắt thông báo", systemImage: item.muted == true ? "bell" : "bell.slash")
                    }
                    .tint(item.muted == true ? .accent : .gray)
                }
            }
    }

    private func isOpen(_ item: TalkInbox.Item) -> Bool {
        if case .thread(let cur) = desk.messagesPane { cur.subject_id == item.subject_id } else { false }
    }

    private func row<Icon: View>(title: String, tag: (String, Color)? = nil, preview: String, stamp: String, unread: Int = 0, muted: Bool = false,
                                 mentioned: Bool = false, selected: Bool = false, @ViewBuilder icon: () -> Icon, action: @escaping () -> Void) -> some View {
        InboxRow(title: title, tag: tag, preview: preview, stamp: stamp, unread: unread, muted: muted, mentioned: mentioned, icon: icon, action: action)
            .listRowInsets(EdgeInsets(top: 0, leading: 6, bottom: 0, trailing: 6))
            .listRowBackground(selected ? Color.accent.opacity(0.12) : WA.wall)
            .listRowSeparator(.hidden)
    }

    private func header(_ text: String) -> some View {
        Text(text).font(.t12m).foregroundStyle(.secondary).textCase(nil)
    }

    private func hint(_ text: String) -> some View {
        Text(text).font(.t12).foregroundStyle(.secondary)
            .listRowBackground(WA.wall).listRowSeparator(.hidden)
    }

    private func mute(_ item: TalkInbox.Item) async {
        do {
            let r = try await desk.api.command("talk.mute", ["thread_id": .string(item.thread_id), "muted": .bool(!(item.muted ?? false))],
                                               key: UUID().uuidString)
            if r.status != "ok" { desk.show(r.error.isEmpty ? r.status : r.error, isError: true) }
        } catch {
            desk.show(error.localizedDescription, isError: true)
        }
        await desk.refreshTalk()
    }

    // MARK: tìm — cùng nguồn với ⌘K trên Mac (``core.find``: tin nhắn, tệp trong trao đổi, khách, căn, giao dịch… trong phần người tìm được xem)

    private var results: some View {
        let term = q.trimmingCharacters(in: .whitespaces)
        let local = (desk.talk?.items ?? []).filter { $0.title.localizedStandardContains(term) }.prefix(5)
        return List {
            if !local.isEmpty {
                Section {
                    ForEach(Array(local)) { item in
                        Button { openFound(item, around: nil) } label: {
                            resultRow(title: item.title, subtitle: item.preview, symbol: "bubble.left.and.bubble.right.fill", tint: .cyan)
                        }
                        .buttonStyle(.plain)
                    }
                } header: { header("Cuộc trò chuyện") }
            }
            let groups = found.reduce(into: [String]()) { if !$0.contains($1.group) { $0.append($1.group) } }
            ForEach(groups, id: \.self) { g in
                Section {
                    ForEach(found.filter { $0.group == g }) { h in
                        Button { pick(h) } label: {
                            let style = ModuleStyle.of(h.open.query)
                            resultRow(title: h.title, subtitle: h.subtitle, symbol: style.symbol, tint: style.tint)
                        }
                        .buttonStyle(.plain)
                    }
                } header: { header(g) }
            }
            if local.isEmpty && found.isEmpty {
                Text(searching ? "Đang tìm…" : term.count < 2 ? "Gõ ít nhất 2 ký tự để tìm tin nhắn, tệp, khách, căn, giao dịch."
                                                            : "Không thấy “\(term)” trong phần anh/chị được xem.")
                    .font(.t14).foregroundStyle(.secondary).listRowSeparator(.hidden)
            }
        }
        .listStyle(.plain)
    }

    private func resultRow(title: String, subtitle: String, symbol: String, tint: Color) -> some View {
        HStack(spacing: 12) {
            IconTile(symbol: symbol, tint: tint, size: 32)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.t14m).lineLimit(1)
                if !subtitle.isEmpty { Text(subtitle).font(.t12).foregroundStyle(.secondary).lineLimit(2) }
            }
            Spacer(minLength: 0)
        }
        .padding(.vertical, 2)
        .contentShape(Rectangle())
    }

    /// Gõ dừng 250 ms mới hỏi server; gõ tiếp thì lượt cũ huỷ (task theo q).
    private func search() async {
        let term = q.trimmingCharacters(in: .whitespaces)
        guard term.count >= 2 else { searching = false; found = []; return }
        try? await Task.sleep(for: .milliseconds(250))
        guard !Task.isCancelled else { return }
        searching = true
        let result = try? await desk.api.query("core.find", ["q": .string(term)])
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

    /// Kết quả là một tin / tệp trong trao đổi ⇒ mở cuộc đó ngay quanh tin; còn lại ⇒ thẻ trên khung làm việc.
    private func pick(_ h: Hit) {
        let o = h.open
        if o.query == "talk.thread", case .string(let kind)? = o.input["subject_kind"], case .string(let id)? = o.input["subject_id"] {
            let around: Int? = if case .number(let n)? = o.input["around"] { Int(n) } else { nil }
            openFound(desk.talk?.items.first { $0.subject_id == id } ?? .stub(kind: kind, id: id), around: around)
            return
        }
        searchOn = false
        Task { await desk.openTarget(query: o.query, input: o.input, title: h.title) }
    }

    private func openFound(_ item: TalkInbox.Item, around: Int?) {
        searchOn = false
        q = ""
        if let splitOpen { splitOpen(item, around) } else { path = [.thread(item, around: around)] }
        desk.messagesPane = .thread(item)
    }
}

/// "Tin nhắn mới" (03/12, như app Tin nhắn của iOS): tiêu đề + Huỷ, ô tìm, danh sách người kèm ảnh chữ cái — chạm một người là mở cuộc trò chuyện
/// ngay (không thêm bước "Gửi"). Thay form chung chỉ có ô chọn người trôi giữa màn trắng. Danh sách = ``talk.people`` (đúng quyền), lệnh =
/// ``talk.start_direct`` (cuộc cũ thì mở lại).
struct PhoneNewDirect: View {
    @Environment(Desk.self) private var desk
    @Environment(\.dismiss) private var dismiss
    @State private var people: [Option]?
    @State private var q = ""
    @State private var opening: String?
    @State private var error: String?

    private var shown: [Option] { peopleMatching(people ?? [], q) }

    var body: some View {
        NavigationStack {
            Group {
                if let people {
                    List {
                        if let error { Text(error).font(.t14).foregroundStyle(Color.bad) }
                        Section {
                            ForEach(shown, id: \.value) { p in
                                Button { Task { await start(p) } } label: {
                                    HStack(spacing: 12) {
                                        Initials(name: p.label, size: 40, colors: Self.tint(p.value))
                                        VStack(alignment: .leading, spacing: 2) {
                                            Text(p.label).font(.t16).foregroundStyle(Color.primary).lineLimit(1)
                                            Text(p.value).font(.t12).foregroundStyle(.secondary).lineLimit(1)
                                        }
                                        Spacer(minLength: 8)
                                        if opening == p.value { ProgressView() }
                                    }
                                    .contentShape(Rectangle())
                                }
                                .buttonStyle(.plain)
                                .disabled(opening != nil)
                            }
                        } header: {
                            Text(people.isEmpty ? "Chưa có ai nhắn riêng được" : "\(shown.count) người").font(.t12m)
                        }
                    }
                    .listStyle(.insetGrouped)
                    .overlay { if !people.isEmpty && shown.isEmpty { ContentUnavailableView.search(text: q) } }
                } else if let error {
                    ContentUnavailableView("Chưa tải được danh sách", systemImage: "person.2.slash", description: Text(error))
                } else {
                    ProgressView()
                }
            }
            .navigationTitle("Tin nhắn mới")
            .navigationBarTitleDisplayMode(.inline)
            .searchable(text: $q, placement: .navigationBarDrawer(displayMode: .always), prompt: "Tìm theo tên hoặc email")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Huỷ") { dismiss() } }
            }
        }
        .task {
            do { people = try await desk.api.options("talk.people") } catch { self.error = error.localizedDescription }
        }
    }

    /// Màu ảnh chữ cái theo người (cố định theo email): danh sách dài không thành một cột xanh giống nhau.
    static func tint(_ key: String) -> [Color] {
        let palette: [[Color]] = [
            [Color(red: 0.2, green: 0.55, blue: 1.0), Color(red: 0.36, green: 0.3, blue: 0.95)],
            [Color(red: 1.0, green: 0.62, blue: 0.18), Color(red: 1.0, green: 0.27, blue: 0.22)],
            [Color(red: 0.2, green: 0.78, blue: 0.5), Color(red: 0.05, green: 0.6, blue: 0.55)],
            [Color(red: 0.75, green: 0.4, blue: 1.0), Color(red: 0.55, green: 0.25, blue: 0.9)],
            [Color(red: 1.0, green: 0.45, blue: 0.6), Color(red: 0.9, green: 0.25, blue: 0.45)],
            [Color(red: 0.25, green: 0.75, blue: 0.9), Color(red: 0.1, green: 0.5, blue: 0.8)],
        ]
        return palette[key.unicodeScalars.reduce(0) { ($0 &* 31 &+ Int($1.value)) & 0xFFFF } % palette.count]
    }

    private func start(_ p: Option) async {
        opening = p.value
        error = nil
        defer { opening = nil }
        do {
            let r = try await desk.api.command("talk.start_direct", ["person": .string(p.value)], key: UUID().uuidString)
            if r.status == "ok" {
                desk.openTalk(from: r.output)
                dismiss()
            } else {
                error = r.error.isEmpty ? "Không mở được cuộc trò chuyện với \(p.label)" : r.error
            }
        } catch {
            self.error = error.localizedDescription
        }
    }
}

/// Một cuộc trò chuyện chiếm cả màn: khối trao đổi dùng chung (ThreadView, ``fill``), ô nhắn ghim đáy. Phòng / hồ sơ ⇒ nút góc trên mở thẻ của nó
/// (thành viên, thẻ đã chia sẻ / hồ sơ khách) trên khung làm việc — như ngăn bên của Mac.
/// Tìm người không dấu / không phân biệt hoa thường theo tên hoặc email (dùng chung cho "Tin nhắn mới" và "Tạo phòng").
func peopleMatching(_ people: [Option], _ q: String) -> [Option] {
    let fold = { (t: String) in t.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: .current) }
    let key = fold(q.trimmingCharacters(in: .whitespaces))
    guard !key.isEmpty else { return people }
    return people.filter { fold($0.label).contains(key) || $0.value.lowercased().contains(key) }
}

/// "Tạo phòng" (03/12, như Lark / Telegram): CHỌN NGƯỜI trước — tích nhiều người, người đã chọn thành hàng ảnh ở đầu (chạm để bỏ) —
/// rồi "Tiếp" sang ĐẶT TÊN: tên điền sẵn từ tên thành viên (máy đoán, người sửa — 0225), mục đích không bắt buộc; "Tạo" ⇒ vào phòng ngay.
/// Danh sách = ``talk.people`` (người dùng được Trao đổi), lệnh = ``talk.create_room`` (người tạo tự là thành viên).
struct PhoneNewRoom: View {
    @Environment(Desk.self) private var desk
    @Environment(\.dismiss) private var dismiss
    @State private var people: [Option]?
    @State private var picked: [Option] = []
    @State private var q = ""
    @State private var naming = false
    @State private var name = ""
    @State private var nameEdited = false
    @State private var purpose = ""
    @State private var creating = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            pickStep
                .searchable(text: $q, placement: .navigationBarDrawer(displayMode: .always), prompt: "Tìm theo tên hoặc email")
                .navigationTitle("Tạo phòng")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Huỷ") { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button(picked.isEmpty ? "Tiếp" : "Tiếp (\(picked.count))") { naming = true }.disabled(picked.isEmpty)
                    }
                }
                .navigationDestination(isPresented: $naming) { nameStep }
        }
        .task {
            do { people = try await desk.api.options("talk.people") } catch { self.error = error.localizedDescription }
        }
    }

    // MARK: bước 1 — chọn người

    private var pickStep: some View {
        Group {
            if let people {
                List {
                    if !picked.isEmpty {
                        Section {
                            ScrollView(.horizontal, showsIndicators: false) {
                                HStack(spacing: 14) {
                                    ForEach(picked, id: \.value) { p in
                                        Button { withAnimation(.snappy) { toggle(p) } } label: { chip(p) }.buttonStyle(.plain)
                                            .accessibilityLabel("Bỏ \(p.label)")
                                    }
                                }
                                .padding(.vertical, 4)
                            }
                            .listRowInsets(EdgeInsets(top: 8, leading: 16, bottom: 8, trailing: 16))
                        }
                    }
                    Section {
                        ForEach(peopleMatching(people, q), id: \.value) { p in
                            let on = picked.contains { $0.value == p.value }
                            Button { withAnimation(.snappy) { toggle(p) } } label: {
                                HStack(spacing: 12) {
                                    Image(systemName: on ? "checkmark.circle.fill" : "circle")
                                        .font(.system(size: 22)).foregroundStyle(on ? Color.accent : Color.secondary.opacity(0.5))
                                    Initials(name: p.label, size: 40, colors: PhoneNewDirect.tint(p.value))
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(p.label).font(.t16).foregroundStyle(Color.primary).lineLimit(1)
                                        Text(p.value).font(.t12).foregroundStyle(.secondary).lineLimit(1)
                                    }
                                    Spacer(minLength: 0)
                                }
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    } header: {
                        Text(people.isEmpty ? "Chưa có ai để thêm" : "Chọn thành viên · bạn tự là thành viên").font(.t12m)
                    }
                }
                .listStyle(.insetGrouped)
                .overlay { if !people.isEmpty && peopleMatching(people, q).isEmpty { ContentUnavailableView.search(text: q) } }
            } else if let error {
                ContentUnavailableView("Chưa tải được danh sách", systemImage: "person.2.slash", description: Text(error))
            } else {
                ProgressView()
            }
        }
    }

    private func chip(_ p: Option) -> some View {
        VStack(spacing: 4) {
            Initials(name: p.label, size: 48, colors: PhoneNewDirect.tint(p.value))
                .overlay(alignment: .topTrailing) {
                    Image(systemName: "xmark.circle.fill").font(.system(size: 17)).symbolRenderingMode(.palette)
                        .foregroundStyle(Color.white, Color.secondary).offset(x: 4, y: -4)
                }
            Text(Self.short(p.label)).font(.t12).lineLimit(1).frame(width: 56)
        }
    }

    private func toggle(_ p: Option) {
        if let i = picked.firstIndex(where: { $0.value == p.value }) { picked.remove(at: i) } else { picked.append(p) }
        if !nameEdited { name = Self.suggestName(picked) }
    }

    // MARK: bước 2 — đặt tên

    private var nameStep: some View {
        Form {
            Section {
                TextField("Tên phòng", text: Binding(get: { name }, set: { name = $0; nameEdited = true }))
                    .font(.t16)
            } header: { Text("Tên phòng") } footer: { Text("Điền sẵn theo tên thành viên — sửa thành tên đội / dự án cho dễ tìm.") }
            Section("Mục đích (không bắt buộc)") {
                TextField("Chia việc, báo nhanh khách, chốt lịch…", text: $purpose, axis: .vertical).lineLimit(2...4)
            }
            Section("Thành viên · \(picked.count + 1) người") {
                ForEach(picked, id: \.value) { p in
                    HStack(spacing: 12) {
                        Initials(name: p.label, size: 32, colors: PhoneNewDirect.tint(p.value))
                        Text(p.label).font(.t14)
                    }
                }
                Text("và bạn (chủ phòng)").font(.t14).foregroundStyle(.secondary)
            }
            if let error { Text(error).font(.t14).foregroundStyle(Color.bad) }
        }
        .navigationTitle("Đặt tên phòng")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                if creating { ProgressView() } else {
                    Button("Tạo") { Task { await create() } }
                        .disabled(name.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
        }
    }

    private func create() async {
        creating = true
        error = nil
        defer { creating = false }
        let input: Input = ["name": .string(name.trimmingCharacters(in: .whitespaces)), "purpose": .string(purpose),
                            "members": .array(picked.map { .string($0.value) })]
        do {
            let r = try await desk.api.command("talk.create_room", input, key: UUID().uuidString)
            if r.status == "ok" {
                desk.openTalk(from: r.output)
                dismiss()
            } else {
                error = r.error.isEmpty ? "Chưa tạo được phòng" : r.error
            }
        } catch {
            self.error = error.localizedDescription
        }
    }

    /// Tên gọi (chữ cuối của họ tên Việt): "Cao Thị Hà" ⇒ "Hà".
    static func short(_ full: String) -> String { String(full.split(separator: " ").last ?? Substring(full)) }

    /// Tên phòng gợi ý: tối đa ba tên gọi, còn lại "+N" — "Hà, Tâm, Bảo +2".
    static func suggestName(_ people: [Option]) -> String {
        let names = people.prefix(3).map { short($0.label) }.joined(separator: ", ")
        return people.count > 3 ? "\(names) +\(people.count - 3)" : names
    }
}

struct PhoneThread: View {
    @Environment(Desk.self) private var desk
    @Environment(\.phoneHideBar) private var hideBar
    let item: TalkInbox.Item
    let around: Int?
    @State private var block: ThreadBlock?
    @State private var record: CardPage.Open?
    @State private var error: String?

    private var title: String { item.title.isEmpty ? (block?.subject_title ?? "Trao đổi") : item.title }
    private var subtitle: String {
        item.isRoom ? "Phòng · chỉ thành viên phòng đọc được"
            : item.isDirect ? "Tin riêng"
            : "\(item.kind_label.isEmpty ? (block?.kind_label ?? "Hồ sơ") : item.kind_label) · chỉ người xem được hồ sơ mới đọc được"
    }

    var body: some View {
        Group {
            if let block {
                ThreadView(block: block, open: { req in
                    Task { await desk.openTarget(query: req.query, input: req.input, title: req.title) }
                }, fill: true)
            } else if let error {
                ContentUnavailableView("Không mở được trao đổi", systemImage: "bubble.left.and.exclamationmark.bubble.right", description: Text(error))
            } else {
                ProgressView()
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(WA.wall)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .principal) {
                VStack(spacing: 1) {
                    Text(title).font(.t14m).lineLimit(1)
                    Text(subtitle).font(.t12).foregroundStyle(.secondary).lineLimit(1)
                }
            }
            if let record, !item.isDirect {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { Task { await desk.openTarget(query: record.query, input: record.input, title: record.title ?? title) } } label: {
                        Image(systemName: item.isRoom ? "person.2" : "info.circle")
                    }
                    .accessibilityLabel(item.isRoom ? "Thành viên phòng" : "Hồ sơ")
                }
            }
        }
        .toolbar(.hidden, for: .tabBar)
        .onAppear { hideBar(true) }
        .onDisappear { hideBar(false) }
        .task { await load() }
    }

    private func load() async {
        var input: Input = ["subject_kind": .string(item.subject_kind), "subject_id": .string(item.subject_id)]
        if let around { input["around"] = .number(Double(around)) }
        do {
            guard case .card(let c) = try await desk.api.query("talk.thread", input) else { return }
            for case .thread(let t) in c.blocks { block = t }
            record = c.open.first
        } catch {
            self.error = error.localizedDescription   // vd đã đổi người phụ trách ⇒ không còn thấy hồ sơ
        }
    }
}

/// Thông báo hệ thống (việc mới, lead mới, phiếu duyệt…) — cùng danh sách với Mac, mở trong tab Tin nhắn.
struct PhoneNotices: View {
    @Environment(Desk.self) private var desk

    var body: some View {
        NoticeList(embedded: true)
            .background(WA.wall)
            .navigationTitle("Thông báo")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if desk.unread > 0 {
                    ToolbarItem(placement: .topBarTrailing) { Button("Đọc hết") { desk.markAllNoticesRead() } }
                }
            }
    }
}
