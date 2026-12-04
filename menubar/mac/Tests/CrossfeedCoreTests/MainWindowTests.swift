import Foundation
import XCTest
@testable import CrossfeedCore

// A provider whose limits are split speaks for its main window: AGY's used-up Claude and GPT pool (third-party models
// resold in the plan) or Claude's used-up Fable-only week never make the whole provider read "Used up". They get one
// line under the Overview card instead. Owner's words, 4 Dec 2026: "it looks like it's used up, but it isn't really".

private func fixtureData(_ name: String) throws -> Data {
    let url = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("Fixtures").appendingPathComponent(name)
    return try Data(contentsOf: url)
}

private let now = ISO8601DateFormatter().date(from: "2026-11-29T10:15:00Z")!

/// glance-r14-pace.json plus a Gemini pool at 70% (a copy of the third-party pool, renamed), with `edit` on top.
private func presenter(threeP: Double = 100, fable: Double? = nil) throws -> Presenter {
    var object = try JSONSerialization.jsonObject(with: try fixtureData("glance-r14-pace.json")) as! [String: Any]
    var pools = object["pools"] as! [[String: Any]]
    func set(_ pool: inout [String: Any], used: Double, where match: (String) -> Bool) {
        var limits = pool["limits"] as! [[String: Any]]
        for j in limits.indices where match(limits[j]["name"] as? String ?? "") {
            limits[j]["used_percent"] = used
            var pace = limits[j]["pace"] as? [String: Any] ?? [:]
            pace["used_percent"] = used
            if used >= 100 { pace["status"] = "exhausted"; pace["runs_out_in_s"] = NSNull() }
            limits[j]["pace"] = pace
        }
        pool["limits"] = limits
    }
    let i = pools.firstIndex { $0["pool"] as? String == "antigravity-3p" }!
    var gemini = pools[i]
    gemini["pool"] = "antigravity-gemini"
    gemini["name"] = "Antigravity · Gemini"
    var limits = gemini["limits"] as! [[String: Any]]
    for j in limits.indices { limits[j]["name"] = (limits[j]["name"] as! String).replacingOccurrences(of: "-3p-", with: "-gemini-") }
    gemini["limits"] = limits
    set(&gemini, used: 70) { $0.hasSuffix("weekly") }
    set(&pools[i], used: threeP) { $0.hasSuffix("weekly") }
    if threeP >= 100 { pools[i]["full"] = true }
    pools.append(gemini)
    if let fable, let c = pools.firstIndex(where: { $0["pool"] as? String == "claude" }) {
        set(&pools[c], used: fable) { $0.contains("fable") }
    }
    object["pools"] = pools
    let data = try JSONSerialization.data(withJSONObject: object)
    return Presenter(glance: try Glance.decode(data), loadedAt: now, now: now, timeZone: TimeZone(identifier: "Europe/Rome")!)
}

final class MainWindowTests: XCTestCase {
    private func card(_ p: Presenter, _ id: String) throws -> ProviderCard {
        try XCTUnwrap(p.overviewPage(order: p.tabs.map(\.id), show: .used).providers.first { $0.id == id })
    }

    func testAgyCardShowsGeminiAndNamesTheUsedUpClaudeAndGptPoolUnderIt() throws {
        let agy = try card(try presenter(), "agy")
        XCTAssertEqual(agy.line?.figure, "70% used")
        XCTAssertEqual(agy.line?.full, false)
        XCTAssertEqual(agy.window, "Gemini weekly")
        XCTAssertEqual(agy.also?.hasPrefix("Claude and GPT used up · resets "), true, agy.also ?? "nil")
    }

    func testAgyTabHeaderAndStripFollowTheMainWindow() throws {
        let p = try presenter()
        XCTAssertNil(p.providerPage(for: "agy", show: .used)?.badge)
        XCTAssertEqual(p.tabs.first { $0.id == "agy" }?.used, 70)
    }

    func testNoExtraLineWhenTheOtherPoolHasRoom() throws {
        XCTAssertNil(try card(try presenter(threeP: 40), "agy").also)
    }

    func testClaudesUsedUpFableWeekIsALineNotTheHeadline() throws {
        let claude = try card(try presenter(fable: 100), "claude")
        XCTAssertEqual(claude.line?.full, false)
        XCTAssertEqual(claude.window, "Weekly")
        XCTAssertEqual(claude.also?.hasPrefix("Fable weekly used up · resets "), true, claude.also ?? "nil")
    }
}
