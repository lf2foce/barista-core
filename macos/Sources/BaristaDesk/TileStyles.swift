import SwiftUI

// LƯỚI THẺ theo ``style`` (``ui.b_tiles``, cùng web `tiles.tsx`): màn hình ứng dụng, trang của một ứng dụng, hàng kiểu cửa hàng. Trống = ô lớn (``TileView``).

/// Ảnh của core (``/v1/…``, tải kèm danh tính), giữ bản đã tải để lưới icon không nháy khi vẽ lại.
struct CoreImage<Waiting: View>: View {
    let path: String
    @ViewBuilder let waiting: () -> Waiting
    @Environment(Desk.self) private var desk: Desk?
    @State private var image: Image?

    var body: some View {
        Group { if let image = image ?? CoreImages.kept[path] { image.resizable() } else { waiting() } }
            .task(id: path) {
                guard CoreImages.kept[path] == nil, let desk, let data = try? await desk.api.download(path), let img = platformImage(data) else { return }
                CoreImages.kept[path] = img
                image = img
            }
    }
}
@MainActor private enum CoreImages { static var kept: [String: Image] = [:] }

/// Icon của một ứng dụng: ảnh của gói (đã bo góc sẵn), hoặc biểu tượng phân hệ trên ô trắng cùng dáng.
struct TileIcon: View {
    let tile: CardPage.Tile
    let size: CGFloat

    var body: some View {
        let style = ModuleStyle.of(tile.module ?? "")
        AppIconView(image: tile.image, symbol: tile.icon ?? style.symbol, tint: style.tint, size: size)
    }
}

/// Icon một ứng dụng theo đường ảnh; đang tải hoặc không có ảnh thì là biểu tượng trên ô trắng cùng dáng.
struct AppIconView: View {
    let image: String?
    let symbol: String
    let tint: Color
    let size: CGFloat

    var body: some View {
        Group { if let image, !image.isEmpty { CoreImage(path: image) { plain } } else { plain } }
            .frame(width: size, height: size).accessibilityHidden(true)
    }

    private var plain: some View {
        Image(systemName: SymbolMap.name(symbol)).font(.system(size: size * 0.42, weight: .medium)).foregroundStyle(tint)
            .frame(width: size, height: size)
            .background(RoundedRectangle(cornerRadius: size * 0.235, style: .continuous).fill(.white))
            .overlay(RoundedRectangle(cornerRadius: size * 0.235, style: .continuous).strokeBorder(Color.hairline))
    }
}

struct TilesView: View {
    let items: [CardPage.Tile]
    let style: String
    /// Mở trang của ô (cửa sổ con).
    let open: (CardPage.Tile) -> Void
    /// Vào thẳng phân hệ của ứng dụng.
    let enter: (CardPage.Tile) -> Void
    let run: (ActionSpec) -> Void

    var body: some View {
        switch style {
        case "home": home
        case "hero": ForEach(Array(items.enumerated()), id: \.offset) { _, t in hero(t) }
        case "facts": facts
        case "shots": shots
        case "parts": parts
        case "rows": rows
        case "apps": LazyVStack(spacing: 0) { each { t in AppRow(tile: t, open: { open(t) }, run: run) } }
        default:
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 230), spacing: 12, alignment: .top)], alignment: .leading, spacing: 12) {
                each { t in TileView(tile: t) { open(t) } }
            }
        }
    }

    private func each<V: View>(@ViewBuilder _ view: @escaping (CardPage.Tile) -> V) -> some View {
        ForEach(Array(items.enumerated()), id: \.offset) { _, t in view(t) }
    }

    private var home: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 88), spacing: 8, alignment: .top)], spacing: 24) {
            each { t in
                Button { enter(t) } label: {
                    VStack(spacing: 8) {
                        TileIcon(tile: t, size: 68)
                            .overlay(alignment: .topTrailing) {
                                if t.dot == true {
                                    Circle().fill(Color.bad).frame(width: 14, height: 14).overlay(Circle().strokeBorder(Color.surface, lineWidth: 2)).offset(x: 4, y: -4)
                                        .accessibilityLabel("Có bản mới")
                                }
                            }
                        Text(t.title).font(.t12m).lineLimit(2).multilineTextAlignment(.center)
                    }
                    .frame(maxWidth: .infinity)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.vertical, 8)
    }

    private func hero(_ t: CardPage.Tile) -> some View {
        HStack(alignment: .top, spacing: 16) {
            TileIcon(tile: t, size: 88)
            VStack(alignment: .leading, spacing: 6) {
                Text(t.title).font(.t20)
                if let s = t.subtitle, !s.isEmpty { Text(s).font(.t14).foregroundStyle(.secondary) }
                HStack(spacing: 8) {
                    if t.open != nil { Button("Mở") { enter(t) }.buttonStyle(.borderedProminent).buttonBorderShape(.capsule) }
                    badge(t)
                }
            }
            Spacer(minLength: 0)
        }
    }

    private var facts: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 0) {
                ForEach(Array(items.enumerated()), id: \.offset) { i, t in
                    if i > 0 { Divider().frame(height: 36) }
                    VStack(spacing: 4) {
                        Text(t.subtitle ?? "").font(.t12).foregroundStyle(.secondary)
                        Text(t.title).font(.t14m).lineLimit(2).multilineTextAlignment(.center)
                    }
                    .padding(.horizontal, 16).frame(minWidth: 108, maxWidth: 220)
                }
            }
        }
        .modifier(EdgeToEdge())
        .padding(.vertical, 12)
        .overlay(alignment: .top) { Hairline() }
        .overlay(alignment: .bottom) { Hairline() }
    }

    private var shots: some View {
        let pictures = items.compactMap { t in t.image.map { (t.title, $0) } }
        return ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 12) {
                ForEach(pictures, id: \.1) { title, src in
                    Color.surface2.aspectRatio(16 / 10, contentMode: .fit)
                        .overlay(alignment: .top) { CoreImage(path: src) { ProgressView().controlSize(.small) }.scaledToFill() }
                        .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Color.hairline))
                        .containerRelativeFrame(.horizontal) { w, _ in pictures.count > 1 ? w * 0.82 : w }
                        .accessibilityLabel(title)
                }
            }
            .scrollTargetLayout()
        }
        .scrollTargetBehavior(.viewAligned).modifier(EdgeToEdge())
    }

    private var parts: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 140), spacing: 16)], alignment: .leading, spacing: 12) {
            each { t in
                HStack(spacing: 10) {
                    Image(systemName: SymbolMap.name(t.icon ?? ModuleStyle.of(t.module ?? "").symbol)).foregroundStyle(.secondary).frame(width: 20)
                    Text(t.title).font(.t14).lineLimit(1)
                    Spacer(minLength: 0)
                }
            }
        }
    }

    private var rows: some View {
        LazyVStack(spacing: 0) {
            each { t in
                Button { open(t) } label: {
                    HStack(spacing: 14) {
                        TileIcon(tile: t, size: 52)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(t.title).font(.t14m).lineLimit(1)
                            if let s = t.subtitle, !s.isEmpty { Text(s).font(.t12).foregroundStyle(.secondary).lineLimit(2).multilineTextAlignment(.leading) }
                        }
                        Spacer(minLength: 8)
                        badge(t)
                    }
                    .padding(.vertical, 12)
                    .contentShape(Rectangle())
                    .overlay(alignment: .bottom) { Hairline().padding(.leading, 66) }
                }
                .buttonStyle(.plain).allowsHitTesting(t.open != nil)
            }
        }
    }

    @ViewBuilder private func badge(_ t: CardPage.Tile) -> some View {
        if let b = t.badge, !b.isEmpty { Pill(text: b, tone: Color.card(t.tone)) }
    }
}

#if os(iOS)
/// Một nhóm ứng dụng: tên nhóm kèm ›, rồi một hàng thẻ vuốt ra tận mép (thẻ cuối lộ một phần cho biết còn nữa). Bấm tên nhóm ⇒ trải hết ra lưới hai cột.
struct Shelf: View {
    let title: String
    let items: [CardPage.Tile]
    let open: (CardPage.Tile) -> Void
    @State private var all = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if !title.isEmpty {
                Button { withAnimation(.snappy) { all.toggle() } } label: {
                    HStack(spacing: 6) {
                        Text(title).font(.t16).fontWeight(.semibold)
                        Image(systemName: "chevron.right").font(.system(size: 13, weight: .semibold)).foregroundStyle(.secondary).rotationEffect(.degrees(all ? 90 : 0))
                        Spacer(minLength: 0)
                    }
                    .frame(minHeight: 32).contentShape(Rectangle())
                }
                .buttonStyle(.plain).accessibilityValue(all ? "Đang hiện hết" : "")
            }
            if all {
                LazyVGrid(columns: [GridItem(.flexible(), spacing: 12, alignment: .top), GridItem(.flexible(), spacing: 12, alignment: .top)], spacing: 20) { cards }
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(alignment: .top, spacing: 12) { cards.frame(width: 148) }.scrollTargetLayout()
                }
                .scrollTargetBehavior(.viewAligned).modifier(EdgeToEdge())
            }
        }
        .padding(.top, 4)
    }

    private var cards: some View {
        ForEach(Array(items.enumerated()), id: \.offset) { _, t in
            Button { open(t) } label: {
                VStack(alignment: .leading, spacing: 8) {
                    Color.clear.frame(height: 112).frame(maxWidth: .infinity)
                        .background { TileIcon(tile: t, size: 148).scaleEffect(2).blur(radius: 36).opacity(0.38) }   // nền lấy từ chính màu của icon
                        .overlay { TileIcon(tile: t, size: 64) }
                        .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
                    VStack(alignment: .leading, spacing: 2) {
                        Text(t.title).font(.t14m).lineLimit(1)
                        if let s = t.subtitle, !s.isEmpty { Text(s).font(.t12).foregroundStyle(.secondary).lineLimit(2, reservesSpace: !all).multilineTextAlignment(.leading) }
                        if t.tone == "accent", let b = t.badge { Text(b).font(.t12m).foregroundStyle(Color.accent).padding(.top, 2) }
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain).allowsHitTesting(t.open != nil)
        }
    }
}
#endif

/// Một app của tôi: tên, lần sửa, nút của app gom vào "…".
/// Nét kẻ ngang đặt chồng lên cạnh một hàng (``Divider`` trong lớp chồng tự xoay dọc theo hàng chứa nó).
private struct Hairline: View { var body: some View { Rectangle().fill(Color.primary.opacity(0.12)).frame(height: 0.5) } }

private struct AppRow: View {
    let tile: CardPage.Tile
    let open: () -> Void
    let run: (ActionSpec) -> Void

    var body: some View {
        HStack(spacing: 14) {
            Button(action: open) {
                HStack(spacing: 14) {
                    IconTile(symbol: tile.app?.icon ?? "square.grid.2x2", tint: Color.named(tile.app?.tint) ?? .accent, size: 44)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(tile.title).font(.t14m).lineLimit(1)
                        if let s = tile.subtitle, !s.isEmpty { Text(s).font(.t12).foregroundStyle(.secondary).lineLimit(2).multilineTextAlignment(.leading) }
                    }
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            if let actions = tile.app?.actions, !actions.isEmpty {
                Menu {
                    ForEach(actions) { a in Button(a.title, role: a.style == "destructive" ? .destructive : nil) { run(a) } }
                } label: { Image(systemName: "ellipsis").frame(width: 36, height: 36).contentShape(Rectangle()) }
                .menuStyle(.borderlessButton).fixedSize()
                .accessibilityLabel("Thao tác với \(tile.title)")
            }
        }
        .padding(.vertical, 10)
        .overlay(alignment: .bottom) { Hairline().padding(.leading, 58) }
    }
}
