import Foundation
import XCTest
@testable import CrossfeedCore

private func fixtureData(_ name: String) throws -> Data {
    let url = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("Fixtures").appendingPathComponent(name)
    return try Data(contentsOf: url)
}

private let now = ISO8601DateFormatter().date(from: "2026-11-29T10:15:00Z")!
private let rome = TimeZone(identifier: "Europe/Rome")!

/// The shape of the live glance of 29 Nov: Claude's weekly window says "19% surplus", its Fable window says "59% surplus" and holds
/// a reset (`held` in the pace, `resets_held` 1), Antigravity's weekly is in deficit.
private func presenter(edit: ((inout [String: Any]) -> Void)? = nil) throws -> Presenter {
    var data = try fixtureData("glance-r14-pace.json")
    if let edit {
        var object = try JSONSerialization.jsonObject(with: data) as! [String: Any]
        edit(&object)
        data = try JSONSerialization.data(withJSONObject: object)
    }
    return Presenter(glance: try Glance.decode(data), loadedAt: now, now: now, timeZone: rome)
}

private func editLimit(_ pool: String, _ name: String, _ change: @escaping (inout [String: Any]) -> Void) -> (inout [String: Any]) -> Void {
    { object in
        var pools = object["pools"] as! [[String: Any]]
        for i in pools.indices where pools[i]["pool"] as? String == pool {
            var limits = pools[i]["limits"] as! [[String: Any]]
            for j in limits.indices where limits[j]["name"] as? String == name { change(&limits[j]) }
            pools[i]["limits"] = limits
        }
        object["pools"] = pools
    }
}

final class PaceWordTests: XCTestCase {
    private func claudeLines(_ p: Presenter) throws -> [LimitLine] {
        try XCTUnwrap(p.providerPage(for: "claude", show: .used)).groups.flatMap(\.lines)
    }

    private func claudeCard(_ p: Presenter) throws -> ProviderCard {
        try XCTUnwrap(p.overviewPage(order: p.tabs.map(\.id), show: .used).providers.first { $0.id == "claude" })
    }

    func testEveryClaudeWindowSaysItsPaceWordAsTheGlanceDoes() throws {
        let lines = try claudeLines(try presenter())
        XCTAssertEqual(lines.count, 2)
        XCTAssertEqual(lines[0].pace, PaceWord(text: "19% surplus", kind: .surplus))
        XCTAssertEqual(lines[1].pace, PaceWord(text: "59% surplus", kind: .surplus))
    }

    func testAHeldResetAddsItsMarkAndKeepsThePaceWord() throws {
        let fable = try XCTUnwrap(try claudeLines(try presenter()).last)
        XCTAssertEqual(fable.held, 1)
        XCTAssertEqual(fable.heldText, "🎟️ 1 held")
        XCTAssertEqual(fable.pace?.text, "59% surplus")
        XCTAssertTrue(fable.accessibility.contains("59% surplus"), fable.accessibility)
        XCTAssertTrue(fable.accessibility.contains("1 limit reset held"), fable.accessibility)
    }

    func testTheOverviewCardCarriesTheWordAndTheHeldMarkWhenItsWindowHoldsAReset() throws {
        let card = try claudeCard(try presenter())
        XCTAssertEqual(card.line?.pace?.text, "19% surplus", "the tightest window is the weekly one")
        XCTAssertNil(card.line?.heldText)
        XCTAssertEqual(card.tickets, 1)
        // The Fable window is the tightest now: its card says the word and the held reset.
        let fable = try claudeCard(try presenter(edit: editLimit("claude", "claude-weekly-scoped-fable") {
            $0["used_percent"] = 60
            var pace = $0["pace"] as! [String: Any]
            pace["status"] = "deficit"; pace["points"] = 10; pace["words"] = "10% in deficit"; pace["used_percent"] = 60.0
            $0["pace"] = pace
        }))
        XCTAssertEqual(fable.line?.pace, PaceWord(text: "10% deficit", kind: .deficit))
        XCTAssertEqual(fable.line?.heldText, "🎟️ 1 held")
        XCTAssertNil(fable.line?.runsOut, "a held window never runs out")
    }

    func testAntigravityStillSaysItsDeficit() throws {
        let page = try XCTUnwrap(try presenter().providerPage(for: "agy", show: .used))
        let weekly = try XCTUnwrap(page.groups.flatMap(\.lines).first { $0.id.hasSuffix("weekly") })
        XCTAssertEqual(weekly.pace, PaceWord(text: "35% deficit", kind: .deficit))
    }

    func testAPaceThatCarriesOnlyItsWordsStillShowsThem() throws {
        // A pace without elapsed time (the selector's shape: status and words) used to leave the row without a word.
        let p = try presenter(edit: editLimit("claude", "weekly") {
            $0["pace"] = ["status": "surplus", "words": "19% surplus"]
        })
        XCTAssertEqual(try claudeLines(p)[0].pace, PaceWord(text: "19% surplus", kind: .surplus))
        let wordsOnly = try presenter(edit: editLimit("claude", "weekly") { $0["pace"] = ["words": "21% in deficit, runs out in 5d 3h"] })
        XCTAssertEqual(try claudeLines(wordsOnly)[0].pace, PaceWord(text: "21% deficit", kind: .deficit))
        let onPace = try presenter(edit: editLimit("claude", "weekly") { $0["pace"] = ["words": "on pace"] })
        XCTAssertEqual(try claudeLines(onPace)[0].pace, PaceWord(text: "on pace", kind: .onPace))
    }

    func testTheWordIsTheGlancesNotARecount() throws {
        // The window's percent is whole; the glance's pace is worked from the unrounded one. The word follows the glance.
        let p = try presenter(edit: editLimit("claude", "weekly") {
            $0["used_percent"] = 55
            var pace = $0["pace"] as! [String: Any]
            pace["points"] = 14; pace["words"] = "14% surplus"; pace["elapsed_percent"] = 69.4
            $0["pace"] = pace
        })
        XCTAssertEqual(try claudeLines(p)[0].pace?.text, "14% surplus")
    }

    func testAUsedUpWindowHasNoWordAndNoPaceMeansNone() throws {
        let used = try presenter(edit: editLimit("claude", "weekly") { $0["used_percent"] = 100; $0["pace"] = NSNull() })
        XCTAssertNil(try claudeLines(used)[0].pace)
        XCTAssertEqual(try claudeLines(used)[0].figure, "Used up")
    }
}
