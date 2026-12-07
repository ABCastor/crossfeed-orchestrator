import CrossfeedCore
import Foundation
import XCTest

private let fixtureNow = ISO8601DateFormatter().date(from: "2026-11-25T09:53:57Z")!
private func fixture(_ name: String) throws -> Data {
    try Data(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("Fixtures/" + name))
}

/// A notice about one provider names it, so it can carry that provider's logo; Crossfeed's own notices name none.
final class NotificationProviderTests: XCTestCase {
    func testResetBannerDescribesRemainingAllowance() {
        var event = AlertEvent.previewReset
        XCTAssertEqual(event.bannerTitle, "Gemini 5-hour limit reset")
        XCTAssertEqual(event.bannerBody, "100% available.")
        event.body = "17% used"
        XCTAssertEqual(event.bannerBody, "83% available.")
        event.body = "Unknown"
        XCTAssertEqual(event.bannerBody, "Unknown")
        event.body = "17% used"; event.kind = .low
        XCTAssertEqual(event.bannerBody, event.body)
        XCTAssertEqual(event.bannerTitle, event.title)
    }

    func testWindowNoticesNameTheirProviderAndItsLogo() throws {
        let presenter = Presenter(glance: try Glance.decode(fixture("glance-today.json")), loadedAt: fixtureNow, now: fixtureNow)
        let windows = AlertEngine.windows(of: presenter)
        XCTAssertFalse(windows.isEmpty)
        for window in windows { XCTAssertEqual(window.pool, String(window.key.split(separator: "|")[0])) }
        let claude = try XCTUnwrap(windows.first { $0.pool == "claude" })
        let now = fixtureNow
        var before = claude; before.used = 10
        var after = claude; after.used = 100
        let first = AlertEngine.step(AlertState(), [before], now: now, low: true, reset: true, policy: .init())
        let events = AlertEngine.step(first.state, [after], now: now.addingTimeInterval(60), low: true, reset: true, policy: .init()).events
        XCTAssertFalse(events.isEmpty)
        for event in events {
            XCTAssertEqual(event.pool, "claude")
            XCTAssertEqual(event.logo, ProviderLogo.claude)
        }
    }

    func testGlanceNoticesCarryTheirPoolAndCrossfeedsOwnHaveNoLogo() throws {
        let json = """
        [{"kind": "plan_reset", "text": "", "id": "codex|weekly|1", "title": "Codex weekly reset", "body": "0% used", "pool": "codex"},
         {"kind": "auto_reset", "text": "Used the weekly reset automatically", "at": "2026-12-05T10:00:00Z", "pool": "claude"},
         {"kind": "auto_reset", "text": "Used a reset automatically", "at": "2026-12-05T10:01:00Z"}]
        """
        let notices = try JSONDecoder().decode([GlanceNotice].self, from: Data(json.utf8))
        let events = AlertEngine.notices(AlertState(), notices, policy: .init(), now: Date(timeIntervalSince1970: 1_796_000_000)).events
        XCTAssertEqual(events.first { $0.kind == .auto && $0.pool == "claude" }?.logo, ProviderLogo.claude)
        XCTAssertNil(events.first { $0.title == "Used a reset automatically" }?.logo)
        XCTAssertEqual(ProviderLogo.forPool("chatgpt-work"), ProviderLogo.chat)
        XCTAssertEqual(ProviderLogo.forPool("antigravity-gemini"), ProviderLogo.antigravity)
    }
}

/// Codex's limit resets can be used from its tab, as Claude's can from Claude's; each handle names its own pool.
final class CodexResetUseTests: XCTestCase {
    func testCodexTabOffersUseForItsFullReset() throws {
        var object = try JSONSerialization.jsonObject(with: fixture("glance-today.json")) as! [String: Any]
        var pools = object["pools"] as! [[String: Any]]
        let index = try XCTUnwrap(pools.firstIndex { $0["pool"] as? String == "codex" })
        pools[index]["limit_resets"] = [["label": "Limit reset", "left": 2, "total": 2, "clears": ["weekly", "session"],
                                         "expires_at": "2026-12-12T22:44:04Z", "usable_now": true,
                                         "kind": "codex_reset_credit", "key": "codex-weekly"]]
        object["pools"] = pools
        let glance = try Glance.decode(try JSONSerialization.data(withJSONObject: object))
        let presenter = Presenter(glance: glance, loadedAt: fixtureNow, now: fixtureNow)
        let row = try XCTUnwrap(presenter.providerPage(for: "codex", show: .used)?.resets.first)
        XCTAssertTrue(row.canUse)
        XCTAssertEqual(row.key, "codex-weekly")
        XCTAssertTrue(row.name.hasPrefix("Weekly"))
        XCTAssertEqual(ResetRunnerPool.of(key: "codex-weekly"), "codex")
        XCTAssertEqual(ResetRunnerPool.of(key: "weekly"), "claude")
    }
}
