import Foundation
import XCTest
@testable import CrossfeedCore

final class GeminiMeteredTests: XCTestCase {
    private let id = "gemini-metered"
    private let now = ISO8601DateFormatter().date(from: "2026-12-06T15:00:00Z")!

    private func presenter(_ edit: ((inout [String: Any]) -> Void)? = nil) throws -> Presenter {
        let fixture = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("Fixtures/glance-gemini-metered.json")
        var data = try Data(contentsOf: fixture)
        if let edit {
            var object = try JSONSerialization.jsonObject(with: data) as! [String: Any]
            edit(&object)
            data = try JSONSerialization.data(withJSONObject: object)
        }
        return Presenter(glance: try Glance.decode(data), loadedAt: now, now: now, timeZone: TimeZone(identifier: "Europe/Rome")!)
    }

    func testMeterInMoreShownAndHiddenIsIndependentOfRoutingAndQuota() throws {
        var p = try presenter()
        let pool = try XCTUnwrap(p.glance.pools.first)
        let page = try XCTUnwrap(p.providerPage(for: id, show: .used))
        XCTAssertEqual(pool.level, "off")
        XCTAssertEqual(pool.tokens?.today, 68_948_115)
        XCTAssertEqual(pool.api?.days.last?.tokens, 68_948_115)
        XCTAssertEqual(page.spend?.figure, "$36.80 est.")
        XCTAssertEqual(page.spend?.week, "$36.80 est.")
        XCTAssertEqual(page.spend?.month, "$36.80 est.")
        XCTAssertEqual(page.spend?.source, "Estimated from Pi + Crossfeed logs")
        XCTAssertTrue(page.spend?.activity?.contains("275 observed responses · 69M observed tokens") == true)
        XCTAssertTrue(page.spend?.freshness?.contains("replay") == true)
        XCTAssertEqual(page.models.first?.name, "Gemini 4 Neon")
        XCTAssertEqual(page.models.first?.usd, "$36.80 est.")
        XCTAssertEqual(page.spend?.keys.map(\.name), ["Pi coding", "Media", "Unattributed"])
        XCTAssertEqual(page.spend?.keys.last?.today, "$33.80 est.")
        XCTAssertNil(page.spend?.bar)
        XCTAssertEqual(p.moreRows(panel: p.panel).first { $0.id == id }?.money, "$36.80 est.")
        XCTAssertEqual(p.meteredToday.first?.amount, "$36.80 est.")
        XCTAssertEqual(p.meteredToday.first?.warning, "Crossfeed routing is off")
        p.panel.setPlacement(id, .shown)
        XCTAssertTrue(p.stripTabs(panel: p.panel).contains { $0.id == id })
        p.panel.setPlacement(id, .off)
        XCTAssertFalse(p.stripTabs(panel: p.panel).contains { $0.id == id })
        XCTAssertEqual(p.meteredToday.first?.tokens, "69M tokens")
        p.panel.budgets[id] = 50
        XCTAssertNotNil(p.apiSpend(pool)?.bar)
        XCTAssertEqual(p.apiSpend(pool)?.figure, "$36.80 est.")
        var bar = BarPrefs()
        bar.extra = .apiSpend
        XCTAssertTrue(p.barSummary(bar).text.contains("API $36.80 est. today"))
        XCTAssertTrue(AlertEngine.windows(of: p).allSatisfy { $0.pool != id })
        let cost = p.chart(tab: id, tile: "activity", pools: [pool])
        XCTAssertEqual(cost?.metric, .cost)
        XCTAssertEqual(cost?.today, "$36.80 est.")
        p.panel.setOption(id, "activity") { $0 = TileOption(metric: .tokens, days: 7) }
        XCTAssertEqual(p.chart(tab: id, tile: "activity", pools: [pool])?.days.last, 68_948_115)
        p.panel.setOption(id, "activity") { $0 = TileOption(metric: .requests, days: 7) }
        XCTAssertEqual(p.chart(tab: id, tile: "activity", pools: [pool])?.today, "275")
    }

    func testUnknownZeroAndMissingAreDifferent() throws {
        for (price, unpriced, expected) in [(nil as Double?, 275, "Cost unknown"), (0, 0, "$0.00 est."), (nil, 0, "Not read")] {
            let p = try presenter { object in
                var pools = object["pools"] as! [[String: Any]]
                var api = pools[0]["api"] as! [String: Any]
                api["spend"] = ["today_usd": price.map { $0 as Any } ?? NSNull(), "today_unpriced": unpriced]
                api["days"] = [["date": "2026-12-06", "usd": price.map { $0 as Any } ?? NSNull(),
                                "requests": 275, "pi_responses": 275, "tokens": 68_948_115, "unpriced": unpriced]]
                api["top_models"] = [["model": "gemini-4-neon", "usd": price.map { $0 as Any } ?? NSNull(), "requests": 275, "unpriced": unpriced]]
                pools[0]["api"] = api
                object["pools"] = pools
            }
            let page = try XCTUnwrap(p.providerPage(for: id, show: .used))
            XCTAssertEqual(page.spend?.figure, expected)
            if unpriced > 0 {
                XCTAssertEqual(page.models.first?.usd, "Cost unknown")
                XCTAssertEqual(page.activity?.metric, .requests)
            }
        }
    }

    func testApiNoticeIsNotQuotaAndOnlyFreshNoticesCanPopUpOnce() throws {
        let p = try presenter()
        let notice = try XCTUnwrap(p.glance.notices.first)
        let notify = PanelPrefs.LimitPolicy()
        let history = AlertEngine.notices(AlertState(), [notice], policy: notify, now: now)
        XCTAssertTrue(history.events.isEmpty)
        var fresh = notice
        fresh.at = "2026-12-06T14:59:00Z"
        let first = AlertEngine.notices(history.state, [fresh], policy: notify, now: now)
        XCTAssertEqual(first.events.map(\.kind), [.apiSpend])
        XCTAssertEqual(first.events.first?.tab, id)
        XCTAssertFalse(first.events.first?.offersUse ?? true)
        let relaunched = try JSONDecoder().decode(AlertState.self, from: JSONEncoder().encode(first.state))
        XCTAssertTrue(AlertEngine.notices(relaunched, [fresh], policy: notify, now: now).events.isEmpty)
        let quiet = AlertEngine.notices(AlertState(), [fresh], policy: .init(mode: .quiet), now: now)
        XCTAssertTrue(quiet.events.isEmpty)
        XCTAssertTrue(AlertEngine.notices(quiet.state, [fresh], policy: notify, now: now).events.isEmpty)
        XCTAssertNotNil(p.meteredToday.first?.warning)
    }
}
