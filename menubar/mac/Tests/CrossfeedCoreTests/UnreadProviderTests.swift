import Foundation
import XCTest
@testable import CrossfeedCore

/// 8 Dec 2026: Claude's sign-in lapsed, its reading went stale and the reset passed. The bar, set to Claude, silently showed
/// another provider, and the Overview card had no number and no reason.
private let lapsedClaude = """
{"schema":1,"title":"Claude ? · Codex 88%","pools":[
 {"pool":"claude","name":"Claude","measured":true,"limits":[],"reading_stale":true,
  "gauge_error":"Claude Code's subscription sign-in has expired; sign in without an environment token"},
 {"pool":"codex","name":"Codex","measured":true,"used_percent":88,"limits":[
   {"kind":"window","name":"weekly","title":"Weekly","minutes":10080,"used_percent":88,"reset_at":"2030-01-01T00:00:00Z"}]}
]}
"""

final class UnreadProviderTests: XCTestCase {
    private func presenter() throws -> Presenter {
        let now = Date()
        return Presenter(glance: try Glance.decode(Data(lapsedClaude.utf8)), loadedAt: now, now: now)
    }

    func testTheChosenProviderKeepsTheBarWithAQuestionMarkAndTheReason() throws {
        var prefs = BarPrefs()
        prefs.show = "claude"
        prefs.text = .number
        prefs.icon = .logo
        let bar = try presenter().barSummary(prefs)
        XCTAssertEqual(bar.text, "?")
        XCTAssertEqual(bar.name, "Claude")
        XCTAssertEqual(bar.logo, ProviderLogo.forPool("claude"))
        XCTAssertTrue(bar.tooltip.hasPrefix("Claude: not read · Claude Code's subscription sign-in has expired"), bar.tooltip)
        prefs.text = .full
        XCTAssertEqual(try presenter().barSummary(prefs).text, "Claude ?")
        prefs.show = BarPrefs.pressed
        XCTAssertEqual(try presenter().barSummary(prefs).name, "Codex", "following the most pressed is unchanged")
    }

    func testTheOverviewCardSaysWhyItHasNoNumber() throws {
        let card = try XCTUnwrap(presenter().overviewPage(order: ["claude", "codex"], show: .used).providers.first)
        XCTAssertEqual(card.id, "claude")
        XCTAssertNil(card.line)
        XCTAssertEqual(card.also?.hasPrefix("Claude Code's subscription sign-in has expired"), true, card.also ?? "nil")
    }
}
