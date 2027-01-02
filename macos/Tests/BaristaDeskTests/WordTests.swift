import Foundation
import Testing
@testable import BaristaDesk

@MainActor struct WordTests {
    private func para(_ runs: [WordRun]) -> WordPara { WordPara(id: "b1", style: nil, runs: runs, locked: nil, list: nil) }

    @Test func typingKeepsTheLookOfTheRest() {
        var p = para([WordRun(src: .number(0), text: "Kính gửi: ", b: true), WordRun(src: .number(1), text: "Công ty A")])
        p.write("Kính gửi: Công ty B")
        #expect(p.runs == [WordRun(src: .number(0), text: "Kính gửi: ", b: true), WordRun(src: .number(1), text: "Công ty B")])
        p.write("Kính gửi quý: Công ty B")
        #expect(p.runs.map(\.text) == ["Kính gửi quý: ", "Công ty B"])
        p.write("X")
        #expect(p.text == "X")
        p.write("")
        #expect(p.runs.count == 1)
        p.write("Mới")
        #expect(p.text == "Mới")
    }

    @Test func replacingAcrossRunsLosesNothing() {
        var p = para([WordRun(text: "một ", b: true), WordRun(text: "hai "), WordRun(text: "ba", i: true)])
        for to in ["một bốn ba", "một bốn năm ba", "ba", "một ba", "một ba sáu"] { p.write(to); #expect(p.text == to) }
    }

    @Test func look() {
        #expect(WordLook("BIÊN BẢN HỌP", page: true).center == true)
        #expect(WordLook("BIÊN BẢN HỌP", page: false).bold == false)
        #expect(WordLook("Điều 3. Hiệu lực", page: false).bold)
        #expect(WordLook("Căn cứ Bộ luật Dân sự;", page: true).italic)
        #expect(WordLook("Hôm nay họp bàn", page: true) == WordLook("", page: false))
    }

    @Test func mergedCellsKeepTheirColumns() throws {
        let json = #"{"t":"table","id":"b0","cols":[1,2,3],"rows":[{"cells":[{"blocks":[],"rowspan":2},{"blocks":[],"span":2}]},{"cells":[{"blocks":[]},{"blocks":[]}]}]}"#
        guard case .table(let t) = try JSONDecoder().decode(WordNode.self, from: Data(json.utf8)) else { Issue.record("không phải bảng"); return }
        #expect(t.placed[0].map(\.weight) == [1, 5])
        #expect(t.placed[1].map(\.weight) == [1, 2, 3])
        #expect(t.placed[1][0].cell == nil)
    }

    /// Đoạn trợ lý thêm đứng đúng chỗ, lần nhờ sau chen được vào giữa các đoạn vừa thêm, và mốc gửi lên luôn là đoạn có trong file gốc.
    @Test func assistantTextLandsInOrder() throws {
        let p = { (id: String, text: String) in #"{"t":"p","id":"\#(id)","runs":[{"src":0,"text":"\#(text)"}]}"# }
        let json = #"{"document_id":"d","title":"T","version":3,"editable":true,"upload_url":"/u","blocks":[\#(p("b1", "Mở đầu")),\#(p("b2", "")),\#(p("b3", "Kết"))],"ops":{"home":"w.home","view":"w.view","autosave":"w.a","archive":"w.x","rename":"w.r","assist":"w.s","create":"w.c"}}"#
        let s = WordSession(try JSONDecoder().decode(WordBlock.self, from: Data(json.utf8)), api: API(base: URL(string: "http://127.0.0.1:9")!, email: "a@b.test", tenant: ""))
        var c = s.content
        s.place(.init(reply: "", edits: [.init(id: "b2", before: "", text: "Một\nHai")], additions: [.init(after: "b2", text: "Ba"), .init(after: "b2", text: "Bốn")]), &c)
        let text = { c.nodes.compactMap { c.paras[$0.id]?.text } }
        #expect(text() == ["Mở đầu", "Một", "Hai", "Ba", "Bốn", "Kết"])
        s.place(.init(reply: "", edits: [], additions: [.init(after: c.nodes[2].id, text: "Hai rưỡi")]), &c)
        #expect(text() == ["Mở đầu", "Một", "Hai", "Hai rưỡi", "Ba", "Bốn", "Kết"])
        let sent = s.changes(c).compactMap { op in if case .object(let o) = op { o } else { nil } }
        #expect(sent.map { $0["op"]?.text } == ["set", "insert", "insert", "insert", "insert"])
        #expect(Set(sent.dropFirst().map { $0["after"]?.text }) == ["b2"])
    }

    @Test func frameAsksOnlyWhenSomeoneElseIsAffected() {
        let form = FormSpec(command: "x.y", title: "Xoá", description: "", importable: false, fields: [], confirm: "sensitive", effect: "Mất.")
        var c = FrameConsent()
        c.learn("core.folders", ["folders": [["id": "a", "name": "Riêng", "shared": false], ["id": "b", "name": "Chung", "shared": true]]])
        #expect(c.question("core.place_document", ["folder_id": "a"], form: form) == nil)
        #expect(c.question("core.place_document", ["folder_id": "b"], form: form) != nil)
        c.ran("core.place_document", ["folder_id": "b"], asked: true)
        #expect(c.question("core.place_document", ["folder_id": "b"], form: form) == nil)
        #expect(c.question("core.place_document", ["folder_id": "b", "remove": true], form: form) != nil)
        c.ran("core.move_folder", [:], asked: false)
        #expect(c.question("core.place_document", ["folder_id": "b"], form: form) != nil)
        #expect(c.question("core.document_life", ["action": "trash"], form: form) == nil)
        #expect(c.question("core.document_life", ["action": "purge"], form: form)?.destructive == true)
        #expect(c.question("slides.publish", [:], form: form)?.effect == "Mất.")
    }

    @Test func frameOnlyNamesRealOperations() {
        #expect(FrameBridge.isOperation("slides.save_deck"))
        for bad in ["slides", "slides.", "../x.y", "slides.save/deck", "Slides.save"] { #expect(!FrameBridge.isOperation(bad)) }
    }
}
