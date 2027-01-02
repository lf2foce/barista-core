import AppIntents
import SwiftUI
import WidgetKit

/// Một số của Barista ngoài màn hình chính iPhone. Giữ ô rồi "Sửa tiện ích" để đổi số; bấm vào thì mở đúng ứng dụng đó.
@main
struct GlanceWidget: Widget {
    var body: some WidgetConfiguration {
        AppIntentConfiguration(kind: "glance", intent: PickGlance.self, provider: Provider()) { GlanceTile(entry: $0) }
            .configurationDisplayName("Số liệu Barista")
            .description("Xem lịch hôm nay, khách cần gọi, tiền về ngay ngoài màn hình chính.")
            .supportedFamilies([.systemSmall, .systemMedium])
    }
}

// MARK: - Chọn số

struct PickGlance: WidgetConfigurationIntent {
    static let title: LocalizedStringResource = "Số liệu Barista"
    @Parameter(title: "Chọn số") var choice: GlanceChoice?
}

struct GlanceChoice: AppEntity {
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Số liệu"
    static let defaultQuery = Choices()
    let id: String
    let title: String
    let app: String
    var displayRepresentation: DisplayRepresentation { .init(title: "\(title)", subtitle: "\(app)") }

    init(_ t: WidgetLink.Tile) { (id, title, app) = (t.query, t.title, t.appTitle) }

    struct Choices: EntityQuery {
        private func all() throws -> [GlanceChoice] { try WidgetLink.load()?.tiles.map(GlanceChoice.init) ?? [] }
        func entities(for ids: [String]) async throws -> [GlanceChoice] {
            do { return try all().filter { ids.contains($0.id) } } catch { return ids.compactMap { LastRead.load($0).map { GlanceChoice($0.tile) } } }   // máy đang khoá: lựa chọn vẫn phải còn
        }
        func suggestedEntities() async throws -> [GlanceChoice] { try all() }
    }
}

// MARK: - Đọc số

struct GlanceEntry: TimelineEntry {
    enum Face { case number(GlanceData, WidgetLink.Tile, asOf: Date?), signedOut, nothing, failed }   // asOf: số đọc từ lần trước, vì lần này chưa đọc được
    let date: Date
    let face: Face
}

struct Provider: AppIntentTimelineProvider {
    private static let sample = GlanceEntry(date: .now, face: .number(
        GlanceData(value: .number(4), format: "number", label: "Khách cần gọi",
                   rows: [.init(title: "Nguyễn Văn A", note: "hôm nay"), .init(title: "Trần Thị B", note: "trễ 1 ngày", tone: "bad")], bars: []),
        .init(app: "", appTitle: "", query: "", title: "", wide: false, tint: nil), asOf: nil))

    func placeholder(in context: Context) -> GlanceEntry { Self.sample }

    func snapshot(for pick: PickGlance, in context: Context) async -> GlanceEntry {
        let e = await entry(pick, context)
        if context.isPreview, case .number = e.face { return e }
        return context.isPreview ? Self.sample : e
    }

    func timeline(for pick: PickGlance, in context: Context) async -> Timeline<GlanceEntry> {
        let e = await entry(pick, context)
        // nửa giờ một lần, và ngay khi sang ngày mới (lịch, "hôm nay" đổi nghĩa)
        let midnight = Calendar.current.startOfDay(for: .now).addingTimeInterval(86_400 + 60)
        var next = Date.now.addingTimeInterval(30 * 60)
        switch e.face { case .failed, .number(_, _, asOf: .some): next = .now.addingTimeInterval(10 * 60); default: break }
        return Timeline(entries: [e], policy: .after(min(next, midnight)))
    }

    private func entry(_ pick: PickGlance, _ context: Context) async -> GlanceEntry {
        func make(_ f: GlanceEntry.Face) -> GlanceEntry { .init(date: .now, face: f) }
        do {
            guard let link = try WidgetLink.load() else { LastRead.clear(); return make(.signedOut) }
            // chưa chọn: ô rộng lấy lịch hôm nay, ô nhỏ lấy con số đầu tiên
            let wide = context.family == .systemMedium
            guard let tile = pick.choice.flatMap({ c in link.tiles.first { $0.query == c.id } }) ?? link.tiles.first(where: { $0.wide == wide }) ?? link.tiles.first
            else { return make(.nothing) }
            do {
                let data = try await link.read(tile)
                LastRead.save(data, tile, link)
                return make(.number(data, tile, asOf: nil))
            } catch is WidgetLink.SignedOut {
                LastRead.clear()
                return make(.signedOut)
            } catch {
                guard let old = LastRead.load(tile.query), old.tenant == link.tenant, old.email == link.email else { return make(.failed) }
                return make(.number(old.data, tile, asOf: old.at))
            }
        } catch {   // máy đang khoá: kho khoá chưa mở, giữ số lần trước
            guard let old = LastRead.load(pick.choice?.id ?? LastRead.latest) else { return make(.failed) }
            return make(.number(old.data, old.tile, asOf: old.at))
        }
    }
}

/// Số đọc được lần trước, để lúc mất mạng hay máy đang khoá ô không trống. Đăng xuất thì xoá.
private struct LastRead: Codable {
    let data: GlanceData
    let tile: WidgetLink.Tile
    let tenant, email: String
    let at: Date

    private static let store = UserDefaults.standard
    static var latest: String { store.string(forKey: "latest") ?? "" }
    static func load(_ query: String) -> LastRead? { store.data(forKey: "last." + query).flatMap { try? JSONDecoder().decode(LastRead.self, from: $0) } }
    static func save(_ data: GlanceData, _ tile: WidgetLink.Tile, _ link: WidgetLink) {
        store.set(try? JSONEncoder().encode(LastRead(data: data, tile: tile, tenant: link.tenant, email: link.email, at: .now)), forKey: "last." + tile.query)
        store.set(tile.query, forKey: "latest")
    }
    static func clear() { for k in store.dictionaryRepresentation().keys where k == "latest" || k.hasPrefix("last.") { store.removeObject(forKey: k) } }
}

// MARK: - Vẽ

private struct GlanceTile: View {
    @Environment(\.widgetFamily) private var family
    let entry: GlanceEntry

    var body: some View {
        Group {
            switch entry.face {
            case .number(let d, let t, let asOf):
                GlanceFace(data: d, wide: family == .systemMedium, tint: Color.named(t.tint) ?? .indigo)
                    .privacySensitive()
                    .overlay(alignment: .topTrailing) {
                        if let asOf { Text(asOf, format: .dateTime.hour().minute()).font(.t12).foregroundStyle(.secondary).accessibilityLabel("Số đọc lúc trước") }
                    }
                    .widgetURL(WidgetLink.url(t.app))
            case .signedOut: note("person.crop.circle", "Mở Barista để đăng nhập")
            case .nothing: note("square.grid.2x2", "Chưa có ứng dụng nào có số để xem")
            case .failed: note("wifi.slash", "Chưa đọc được số, sẽ tự thử lại")
            }
        }
        .containerBackground(Color(light: 0xFFFFFF, dark: 0x2A2D3A), for: .widget)
    }

    private func note(_ symbol: String, _ text: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Image(systemName: symbol).font(.system(size: 22)).foregroundStyle(.secondary)
            Text(text).font(.t14m)
        }.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomLeading)
    }
}
