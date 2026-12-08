import Foundation
import XCTest
@testable import CrossfeedCore

/// 8 Dec 2026: "Show" gains Last opened, beside Most pressed: the bar follows the provider tab opened last.
private let two = """
{"schema":1,"title":"Claude 12% · Codex 88%","pools":[
 {"pool":"claude","name":"Claude","measured":true,"used_percent":12,"limits":[
   {"kind":"window","name":"weekly","title":"Weekly","minutes":10080,"used_percent":12,"reset_at":"2030-01-01T00:00:00Z"}]},
 {"pool":"codex","name":"Codex","measured":true,"used_percent":88,"limits":[
   {"kind":"window","name":"weekly","title":"Weekly","minutes":10080,"used_percent":88,"reset_at":"2030-01-01T00:00:00Z"}]}
]}
"""

final class LastOpenedBarTests: XCTestCase {
    private func bar(last: String?) throws -> BarSummary {
        let now = Date()
        var prefs = BarPrefs()
        prefs.show = BarPrefs.lastOpened
        prefs.lastProvider = last
        return Presenter(glance: try Glance.decode(Data(two.utf8)), loadedAt: now, now: now).barSummary(prefs)
    }

    func testTheBarFollowsTheProviderOpenedLastAndFallsBackToMostPressed() throws {
        XCTAssertEqual(try bar(last: "claude").name, "Claude")
        XCTAssertEqual(try bar(last: "codex").name, "Codex")
        XCTAssertEqual(try bar(last: nil).name, "Codex", "nothing opened yet: Most pressed")
        XCTAssertEqual(try bar(last: "gone").name, "Codex", "a provider no longer listed: Most pressed")
    }

    func testTheChoiceAndTheLastProviderSurviveARestart() throws {
        let defaults = try XCTUnwrap(UserDefaults(suiteName: "crossfeed-last-opened-\(UUID().uuidString)"))
        let store = BarPrefsStore(defaults: defaults)
        var prefs = BarPrefs()
        prefs.show = BarPrefs.lastOpened
        prefs.lastProvider = "claude"
        store.save(prefs)
        let back = store.load()
        XCTAssertEqual(back.show, BarPrefs.lastOpened)
        XCTAssertEqual(back.lastProvider, "claude")
    }
}
