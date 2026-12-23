import Foundation
import Testing
@testable import BaristaDesk

/// Ngăn tháng của màn Lịch — cùng luật với `web/src/lib/calendar.ts` (test ở `web/src/lib/__tests__/calendar.test.ts`).
struct CalendarMonthTests {
    @Test func bareMonthCoversWholeWeeksFromMonday() {
        let m = CalendarDates.bareMonth("2026-12-23")
        #expect(m.month == "2026-12" && m.prev == "2026-11-01" && m.next == "2027-01-01")
        #expect(m.usable && m.weeks.count == 5)
        #expect(m.days.first?.on == "2026-11-30" && m.days.last?.on == "2027-01-03")   // 1/12/2026 là thứ Ba
        #expect(m.days.filter { $0.off == "weekend" }.count == 10)
    }

    @Test func monthOnExactWeeksHasNoSpareWeek() {
        let m = CalendarDates.bareMonth("2027-02-10")   // 1/2/2027 là thứ Hai, 28 ngày
        #expect(m.weeks.count == 4 && m.days.first?.on == "2027-02-01" && m.days.last?.on == "2027-02-28")
    }

    @Test func serverMonthDecodesNotesAndToleratesMissingFields() throws {
        let json = #"{"month":"2027-02","title":"Tháng 2, 2027","prev":"2027-01-01","next":"2027-03-01","days":[{"on":"2027-02-06","off":"holiday","note":{"short":"1/1","label":"Mùng 1 tháng Giêng","name":"Tết Nguyên đán","strong":true},"count":2,"tones":["blue"]},{"on":"2027-02-07"}]}"#
        let m = try JSONDecoder().decode(CalendarData.Month.self, from: Data(json.utf8))
        #expect(m.days[0].note?.name == "Tết Nguyên đán" && m.days[0].note?.strong == true && m.days[0].count == 2)
        #expect(m.days[1].note == nil && m.days[1].count == 0 && m.days[1].tones.isEmpty)
        #expect(!m.usable)   // thiếu ngày của tuần ⇒ app vẽ lịch trơn
    }
}
