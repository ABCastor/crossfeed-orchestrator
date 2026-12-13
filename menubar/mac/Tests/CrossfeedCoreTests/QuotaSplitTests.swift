import CrossfeedCore
import Foundation
import XCTest

final class QuotaSplitTests: XCTestCase {
    func testPaceBarSplitsLocalAndOtherSegmentsInUsedMode() {
        let bar = PaceBarModel.make(used: 30, elapsed: 50, show: .used, full: false, otherUsed: 20)
        XCTAssertEqual(bar.segments, [
            BarSegment(from: 0, to: 10, kind: .fill),
            BarSegment(from: 10, to: 30, kind: .other),
            BarSegment(from: 30, to: 50, kind: .surplus),
        ])
    }

    func testLimitDecodesAttributionAndBuildsSplitLine() throws {
        let json = """
        {
          "kind": "window",
          "name": "weekly",
          "title": "Weekly",
          "minutes": 10080,
          "used_percent": 30,
          "resets": "Fri 12:00",
          "attribution": {
            "local_percent": 10.0,
            "other_percent": 20.0,
            "local_tokens": 12000000,
            "other_tokens_est": 24000000,
            "other_label": "Other / family",
            "basis": "quota_deltas",
            "shared": true
          }
        }
        """
        let limit = try JSONDecoder().decode(Limit.self, from: Data(json.utf8))
        XCTAssertEqual(limit.attribution?.otherPercent, 20.0)
        XCTAssertEqual(limit.attribution?.otherLabel, "Other / family")
        let bar = PaceBarModel.make(used: 30, elapsed: nil, show: .used, full: false, otherUsed: limit.attribution?.otherPercent)
        XCTAssertEqual(bar.segments, [
            BarSegment(from: 0, to: 10, kind: .fill),
            BarSegment(from: 10, to: 30, kind: .other),
        ])
    }

    func testSecondaryAntigravityAccountGetsOwnTabWithGeminiAnd3pSections() throws {
        let json = """
        {
          "schema": 1,
          "subscriptions": [
            {"id": "antigravity", "level": "priority"},
            {"id": "antigravity-second", "level": "normal"}
          ],
          "pools": [
            {
              "pool": "antigravity-gemini",
              "subscription": "antigravity",
              "name": "Gemini",
              "measured": true,
              "used_percent": 15,
              "limits": [{"kind": "window", "name": "g5", "title": "5-hour", "minutes": 300, "used_percent": 15, "resets": "17:00"}]
            },
            {
              "pool": "antigravity-3p",
              "subscription": "antigravity",
              "name": "Claude and GPT",
              "measured": true,
              "used_percent": 0,
              "limits": [{"kind": "window", "name": "c5", "title": "5-hour", "minutes": 300, "used_percent": 0, "reset_unknown": true}]
            },
            {
              "pool": "antigravity-second-gemini",
              "subscription": "antigravity-second",
              "name": "Antigravity (second) · Gemini",
              "short_label": "AGY · second",
              "plan": {"name": "Antigravity (second)"},
              "measured": true,
              "used_percent": 22,
              "limits": [{"kind": "window", "name": "g5", "title": "5-hour", "minutes": 300, "used_percent": 22, "resets": "18:00"}]
            },
            {
              "pool": "antigravity-second-3p",
              "subscription": "antigravity-second",
              "name": "Antigravity (second) · Claude and GPT",
              "short_label": "AGY · second",
              "plan": {"name": "Antigravity (second)"},
              "measured": true,
              "used_percent": 0,
              "limits": [{"kind": "window", "name": "c5", "title": "5-hour", "minutes": 300, "used_percent": 0, "reset_unknown": true}]
            }
          ]
        }
        """
        let glance = try Glance.decode(Data(json.utf8))
        let now = Date(timeIntervalSince1970: 1_796_600_000)
        let presenter = Presenter(glance: glance, loadedAt: now, now: now)
        XCTAssertTrue(presenter.tabs.contains { $0.id == "agy" })
        let secondTab = try XCTUnwrap(presenter.tabs.first { $0.id == "antigravity-second" })
        XCTAssertEqual(secondTab.logo, ProviderLogo.antigravity)
        XCTAssertEqual(secondTab.title, "AGY · second")
        let page = presenter.providerPage(for: "antigravity-second", show: .used)
        XCTAssertEqual(page?.title, "Antigravity (second)")
        XCTAssertEqual(page?.groups.map { $0.title ?? "" }, ["Gemini", "Claude and GPT"])
    }

    func testOverviewBuildsChronologicalSubscriptionRenewalsTimeline() throws {
        let json = """
        {
          "schema": 1,
          "pools": [],
          "subscription_spend": {
            "plans": [
              {"id": "codex", "name": "ChatGPT Pro", "amount": "200.00", "currency": "USD", "operator_usd": "100.00", "renews_on": "2027-01-04", "renews_in_days": 22},
              {"id": "opencode-go", "name": "OpenCode Go", "amount": "10.00", "currency": "USD", "operator_usd": "10.00", "renews_on": "2026-12-17", "renews_in_days": 4}
            ],
            "monthly": [],
            "unpriced": 0,
            "unsplit": 0,
            "unavailable": false
          }
        }
        """
        let glance = try Glance.decode(Data(json.utf8))
        let now = Date(timeIntervalSince1970: 1_797_156_000)
        let presenter = Presenter(glance: glance, loadedAt: now, now: now)
        let overview = presenter.overviewPage(order: [], show: .used)
        XCTAssertEqual(overview.renewals.map(\.id), ["opencode-go", "codex"])
        XCTAssertEqual(overview.renewals[0].soon, true)
        XCTAssertEqual(overview.renewals[0].dateText, "17 Dec")
        XCTAssertEqual(overview.renewals[0].inText, "in 4d")
        XCTAssertEqual(overview.renewals[1].soon, false)
        XCTAssertEqual(overview.renewals[1].dateText, "4 Jan")
        let codexJson = """
        {
          "schema": 1,
          "pools": [{"pool": "codex", "subscription": "codex", "name": "Codex", "measured": true, "used_percent": 10, "limits": []}],
          "subscription_spend": {
            "plans": [
              {"id": "codex", "name": "ChatGPT Pro", "amount": "200.00", "currency": "USD", "period": "monthly", "share": "1/2", "operator_amount": "100.00", "renews_on": "2027-01-04", "renews_in_days": 22}
            ],
            "monthly": [], "unpriced": 0, "unsplit": 0, "unavailable": false
          }
        }
        """
        let cp = Presenter(glance: try Glance.decode(Data(codexJson.utf8)), loadedAt: now, now: now)
        let page = try XCTUnwrap(cp.providerPage(for: "codex", show: .used))
        XCTAssertEqual(page.billing?.text, "$200/mo ($100 yours) · renews 4 Jan (in 22d)")
        XCTAssertEqual(page.billing?.soon, false)
    }
}
