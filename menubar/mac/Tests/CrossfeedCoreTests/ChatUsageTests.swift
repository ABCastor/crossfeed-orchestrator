import Foundation
import XCTest
@testable import CrossfeedCore

final class ChatUsageTests: XCTestCase {
    private func presenter(percent: Double? = 90, today: Int = 3) throws -> Presenter {
        let limits: [[String: Any]] = percent.map {
            [["kind": "count", "name": "gpt6-pro", "title": "GPT-6 Pro", "estimated": true,
              "used_count": Int($0 / 2), "allowance": 50, "used_percent": $0, "note": "Only Crossfeed starts; rolling 7 days."]]
        } ?? []
        let data = try JSONSerialization.data(withJSONObject: ["schema": 1, "title": "Crossfeed",
            "pools": [["pool": "chatgpt-work", "measured": false, "limits": limits,
                       "runs": ["today": today, "last_7d": today == 0 ? 0 : 78, "days": Array(repeating: 0, count: 13) + [today]]]]])
        let now = Date(timeIntervalSince1970: 1_750_000_000)
        return Presenter(glance: try Glance.decode(data), loadedAt: now, now: now)
    }

    // BR-CHAT-STARTS-001: a hidden tile and a measured one both keep the request chart distinct.
    func testGlanceDecodesConversationCountsWithoutAnnouncingRequestsAsChats() throws {
        for counts in [#"{}"#, #"{"gpt":{"today":3,"seven_days":5,"since":"2026-12-01"},"gemini":{"today":0,"seven_days":2}}"#] {
            let json = #"{"schema":1,"title":"Crossfeed","pools":[{"pool":"chatgpt-work","limits":[],"runs":{"today":8,"last_7d":12,"days":[4,8]},"chat_activity":\#(counts)}]}"#
            let pool = try XCTUnwrap(try Glance.decode(Data(json.utf8)).pools.first)
            let activity = try XCTUnwrap(pool.chatActivity)
            XCTAssertEqual(activity.gpt?.sevenDays, counts == "{}" ? nil : 5)
            XCTAssertEqual(activity.gemini?.sevenDays, counts == "{}" ? nil : 2)
            let chart = try XCTUnwrap(ChatUsageModel(pool))
            XCTAssertEqual(chart.chartLabel, "Requests per day, last 2 days")
            XCTAssertEqual(chart.summary, "8 requests today · 12 this week")
        }
    }

    // BR-CHAT-USAGE-001
    func testPlanUsesGlanceCountsAndAnEstimatedLimitWithoutSpendOrReset() throws {
        let p = try presenter()
        let page = try XCTUnwrap(p.providerPage(for: PanelPrefs.relayPool, show: .used))
        let chat = try XCTUnwrap(page.chat)
        let pro = try XCTUnwrap(chat.pro)
        XCTAssertEqual(chat.summary, "3 chats today · 78 this week")
        XCTAssertEqual(chat.days.count, 14)
        XCTAssertEqual(chat.days.last, 3)
        XCTAssertEqual(pro.figure, "45 of ~50 this week")
        XCTAssertEqual(pro.note, "Only Crossfeed starts; rolling 7 days.")
        XCTAssertTrue(pro.hot)
        XCTAssertEqual(pro.bar(show: .used).segments.first?.to, 90)
        XCTAssertEqual(pro.bar(show: .left).segments.first?.to, 10)
        XCTAssertNil(pro.bar(show: .used).tick)
        XCTAssertFalse(page.isAPI)
        XCTAssertNil(page.spend)
        XCTAssertNil(page.balance)
        XCTAssertTrue(page.groups.flatMap(\.lines).isEmpty)
        XCTAssertTrue(page.resets.isEmpty)
        var prefs = PanelPrefs()
        prefs.tiles[PanelPrefs.relayPool] = [TileID.spend, TileID.activity, TileID.links]
        let order = prefs.tileOrder(PanelPrefs.relayPool, available: page.available)
        XCTAssertEqual(order.first, TileID.limits, "the new reading precedes Links even with a previously saved order")
        XCTAssertEqual(order.last, TileID.links)
        XCTAssertFalse(order.contains(TileID.spend))
    }

    // BR-CHAT-USAGE-001
    func testTheSameReadingAppearsOnOverviewWhenTheTabIsShown() throws {
        let p = try presenter(percent: 89)
        var prefs = PanelPrefs()
        func cards(_ prefs: PanelPrefs) -> [ProviderCard] {
            p.overviewPage(order: p.stripTabs(panel: prefs).map(\.id), show: .used).providers
        }
        XCTAssertTrue(cards(prefs).isEmpty)
        prefs.moreTabs = []
        let chat = try XCTUnwrap(cards(prefs).first?.chat)
        XCTAssertEqual(chat, p.providerPage(for: PanelPrefs.relayPool, show: .used)?.chat)
        XCTAssertEqual(chat.pro?.hot, false)
    }

    // BR-CHAT-USAGE-001
    func testZeroChatsRemainVisibleWithNoConfiguredEstimate() throws {
        let p = try presenter(percent: nil, today: 0)
        let chat = try XCTUnwrap(p.providerPage(for: PanelPrefs.relayPool, show: .used)?.chat)
        XCTAssertEqual(chat.summary, "0 chats today · 0 this week")
        XCTAssertNil(chat.pro)
    }
}
