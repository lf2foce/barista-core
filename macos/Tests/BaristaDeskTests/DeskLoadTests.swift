import Foundation
import Testing
@testable import BaristaDesk

@MainActor
struct DeskLoadTests {
    private let api = API(base: URL(string: "https://example.invalid")!, email: "", tenant: "")

    @Test func openSharesTheInitialReadAndWritesInvalidateIt() async throws {
        let page = try JSONDecoder().decode(DeskPage.self, from: Data(#"{"groups":[],"count":3}"#.utf8))
        var calls = 0
        var held: CheckedContinuation<Void, Never>?
        let desk = Desk(api: api) {
            calls += 1
            if calls == 1 {
                await withCheckedContinuation { held = $0 }
                throw CancellationError()
            }
            return page
        }
        let initial = desk.startDeskRefresh()
        #expect(initial == desk.startDeskRefresh())
        while held == nil { await Task.yield() }
        await desk.startDeskRefresh(afterWrite: true).value
        held?.resume()
        await initial.value
        #expect(calls == 2)
        #expect(desk.deskPage?.count == 3)
        #expect(!desk.deskFailed)
        await desk.refreshDesk()
        #expect(calls == 3)
    }
}
