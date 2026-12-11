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
        // The Fable window is the tightest now, but it is scoped: the card keeps speaking for the main weekly window
        // (a secondary window never takes over the card; MainWindowTests covers the extra line).
        let fable = try claudeCard(try presenter(edit: editLimit("claude", "claude-weekly-scoped-fable") {
            $0["used_percent"] = 60
            var pace = $0["pace"] as! [String: Any]
            pace["status"] = "deficit"; pace["points"] = 10; pace["words"] = "10% in deficit"; pace["used_percent"] = 60.0
            $0["pace"] = pace
        }))
        XCTAssertEqual(fable.line?.pace?.text, "19% surplus")
        XCTAssertEqual(fable.window, "Weekly")
        XCTAssertNil(fable.also, "60% is not near the limit")
        XCTAssertEqual(fable.tickets, 1)
        // The Fable window's own row in the Claude tab still says the word and the held reset.
        let row = try XCTUnwrap(try claudeLines(try presenter(edit: editLimit("claude", "claude-weekly-scoped-fable") {
            $0["used_percent"] = 60
            var pace = $0["pace"] as! [String: Any]
            pace["status"] = "deficit"; pace["points"] = 10; pace["words"] = "10% in deficit"; pace["used_percent"] = 60.0
            $0["pace"] = pace
        })).last)
        XCTAssertEqual(row.pace, PaceWord(text: "10% deficit", kind: .deficit))
        XCTAssertEqual(row.heldText, "🎟️ 1 held")
        XCTAssertNil(row.runsOut, "a held window never runs out")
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

final class BudgetInputTests: XCTestCase {
    func testTypedAmountsAreReadAsDollars() {
        XCTAssertEqual(PanelPrefs.parseBudget("20"), .value(20))
        XCTAssertEqual(PanelPrefs.parseBudget(" 12.5 "), .value(12.5))
        XCTAssertEqual(PanelPrefs.parseBudget("$7.25"), .value(7.25))
        XCTAssertEqual(PanelPrefs.parseBudget("0.01"), .value(0.01))
        XCTAssertEqual(PanelPrefs.parseBudget("100000"), .value(100_000))
    }

    func testEmptyMeansNoBudget() {
        XCTAssertEqual(PanelPrefs.parseBudget(""), .none)
        XCTAssertEqual(PanelPrefs.parseBudget("   "), .none)
        XCTAssertEqual(PanelPrefs.parseBudget("$"), .none)
    }

    func testAnythingElseIsInvalidAndNothingIsSaved() {
        for text in ["0", "0.00", "-5", "100000.01", "100001", "1.234", "1e3", "abc", "12 dollars", "1,000", ".5", "5.", "1.2.3", "٣"] {
            XCTAssertEqual(PanelPrefs.parseBudget(text), .invalid, text)
        }
    }

    func testTheFieldShowsASavedBudgetPlainly() {
        XCTAssertEqual(PanelPrefs.budgetText(20), "20")
        XCTAssertEqual(PanelPrefs.budgetText(12.5), "12.50")
        XCTAssertEqual(PanelPrefs.parseBudget(PanelPrefs.budgetText(12.5)), .value(12.5))
    }

    func testTheFileKeepsOnlyBudgetsTheFieldCouldHaveTyped() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("cf-r14-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let file = dir.appendingPathComponent("panel.json")
        try Data(#"{"schema":1,"budgets":{"openrouter-free":12.5,"gemini-metered":500000,"chatgpt-work":0,"x":1.239}}"#.utf8).write(to: file)
        let loaded = PanelPrefsStore(url: file).load()
        XCTAssertEqual(loaded.budgets, ["openrouter-free": 12.5, "x": 1.24])
    }
}

/// Crossfeed Chat is the ChatGPT subscription through the relay: runs, never money.
final class CrossfeedChatPlanTests: XCTestCase {
    private func chat(edit: ((inout [String: Any]) -> Void)? = nil) throws -> Presenter {
        var data = try fixtureData("glance-r14-relay.json")
        if let edit {
            var object = try JSONSerialization.jsonObject(with: data) as! [String: Any]
            edit(&object)
            data = try JSONSerialization.data(withJSONObject: object)
        }
        return Presenter(glance: try Glance.decode(data), loadedAt: now, now: now, timeZone: rome)
    }

    func testTheTabCountsRunsAndShowsNoMoney() throws {
        let p = try chat()
        let page = try XCTUnwrap(p.providerPage(for: "chatgpt-work", show: .used))
        let spend = try XCTUnwrap(page.spend)
        XCTAssertEqual(spend.figure, "51 runs")
        XCTAssertEqual(spend.caption, "this month")
        XCTAssertEqual(spend.detail, "in your plan")
        XCTAssertEqual(spend.today, "8 runs")
        XCTAssertNil(spend.bar, "no budget bar")
        let text = [spend.figure, spend.caption, spend.detail, spend.today, spend.week, spend.month].compactMap { $0 }.joined(separator: " ")
        XCTAssertFalse(text.contains("$"), text)
        XCTAssertEqual(page.models.map(\.usd), ["198 runs"])
        XCTAssertNil(page.models.first?.requests)
        XCTAssertEqual(page.activity?.metric, .requests)
        XCTAssertFalse(page.activity?.available.contains(.cost) ?? true)
    }

    func testABudgetNeverAppliesToIt() throws {
        var withBudget = try chat()
        XCTAssertFalse(withBudget.isBudgetable("chatgpt-work"))
        withBudget.panel.budgets["chatgpt-work"] = 20
        let spend = try XCTUnwrap(withBudget.providerPage(for: "chatgpt-work", show: .used)?.spend)
        XCTAssertEqual(spend.basis, .none)
        XCTAssertNil(withBudget.budget(for: try XCTUnwrap(withBudget.glance.pools.first)))
    }

    func testTheOverviewCardSaysRunsInYourPlan() throws {
        let p = try chat()
        let card = try XCTUnwrap(p.overviewPage(order: p.tabs.map(\.id), show: .used).providers.first { $0.id == "chatgpt-work" })
        XCTAssertEqual(card.line?.figure, "51 runs")
        XCTAssertEqual(card.line?.resets, "in your plan")
    }

    func testAnotherApiPoolStillShowsMoney() throws {
        let p = try chat(edit: { object in
            var pools = object["pools"] as! [[String: Any]]
            pools[0]["pool"] = "openrouter-free"
            object["pools"] = pools
        })
        XCTAssertTrue(p.isBudgetable("openrouter-free"))
        XCTAssertEqual(p.providerPage(for: "openrouter-free", show: .used)?.models.first?.usd, "$0.00")
    }
}

/// `plan_reset` notices: said once per id under Notify and Auto, never under Quiet.
final class PlanResetNoticeTests: XCTestCase {
    private let notify = PanelPrefs.LimitPolicy(mode: .notify)
    private let auto = PanelPrefs.LimitPolicy(mode: .auto)
    private let quiet = PanelPrefs.LimitPolicy(mode: .quiet)
    private let clock = ISO8601DateFormatter().date(from: "2026-11-29T11:30:00Z")!

    private func reset(_ window: String = "weekly", at: String = "2026-11-29T11:04:15Z", pool: String = "codex", title: String = "Codex weekly reset") -> GlanceNotice {
        GlanceNotice(kind: "plan_reset", id: "\(pool):\(window):\(at)", title: title, body: "0% used", pool: pool, window: window)
    }

    func testTheGlanceNoticeIsDecodedAsContracted() throws {
        let json = #"""
        {"schema":1,"title":"x","pools":[],"subscriptions":[],"notices":[
          {"kind":"plan_reset","id":"claude:weekly:2026-12-01T13:00:00Z","pool":"claude","window":"weekly","title":"Claude weekly reset","body":"0% used"}]}
        """#
        let notice = try XCTUnwrap(Glance.decode(Data(json.utf8)).notices.first)
        XCTAssertEqual(notice.kind, "plan_reset")
        XCTAssertEqual(notice.id, "claude:weekly:2026-12-01T13:00:00Z")
        XCTAssertEqual([notice.pool, notice.window, notice.title, notice.body], ["claude", "weekly", "Claude weekly reset", "0% used"])
    }

    func testNotifyAndAutoSayItOnceAndARelaunchRepeatsNothing() throws {
        for policy in [notify, auto] {
            let first = AlertEngine.notices(AlertState(), [reset()], policy: policy, now: clock)
            XCTAssertEqual(first.events.count, 1)
            XCTAssertEqual(first.events.first?.kind, .planReset)
            XCTAssertEqual(first.events.first?.title, "Codex weekly reset")
            XCTAssertEqual(first.events.first?.body, "0% used")
            XCTAssertEqual(AlertEngine.notices(first.state, [reset()], policy: policy, now: clock).events.count, 0, "the glance repeats it: once per id")
            // The memory is saved and read back by the next launch.
            let saved = try JSONDecoder().decode(AlertState.self, from: JSONEncoder().encode(first.state))
            XCTAssertEqual(AlertEngine.notices(saved, [reset()], policy: policy, now: clock).events.count, 0)
            // The next reset has its own id.
            XCTAssertEqual(AlertEngine.notices(saved, [reset(), reset(at: "2026-12-06T11:04:15Z")], policy: policy,
                                               now: clock.addingTimeInterval(7 * 86400)).events.count, 1)
        }
    }

    func testQuietSaysNothingAndRemembersSoNothingIsReleasedLater() {
        let quietly = AlertEngine.notices(AlertState(), [reset()], policy: quiet, now: clock)
        XCTAssertTrue(quietly.events.isEmpty)
        XCTAssertEqual(AlertEngine.notices(quietly.state, [reset()], policy: notify, now: clock).events.count, 0)
    }

    func testAnOldResetIsRememberedNotSaid() {
        let old = reset(at: "2026-11-26T11:04:15Z")
        let result = AlertEngine.notices(AlertState(), [old], policy: notify, now: clock)
        XCTAssertTrue(result.events.isEmpty, "three days old: a first run or a long sleep is not news")
        XCTAssertTrue(result.state.told.contains("plan|codex:weekly:2026-11-26T11:04:15Z"))
    }

    func testIncompleteNoticesAndOtherKindsAreIgnored() {
        let notices = [GlanceNotice(kind: "plan_reset", id: "a:b:2026-11-29T11:00:00Z"), GlanceNotice(kind: "plan_reset", title: "No id"),
                       GlanceNotice(kind: "plan_reset", id: "", title: "Empty id"), GlanceNotice(kind: "mystery", id: "x", title: "Hi")]
        let result = AlertEngine.notices(AlertState(), notices, policy: notify, now: clock)
        XCTAssertTrue(result.events.isEmpty)
        XCTAssertTrue(result.state.told.isEmpty)
    }

    func testTheAutomaticUseLineStillWorksBesideIt() {
        let auto = GlanceNotice(kind: "auto_reset", text: "Used the weekly reset automatically", at: "2026-11-29T11:00:00Z")
        let result = AlertEngine.notices(AlertState(), [auto, reset()], policy: notify, now: clock)
        XCTAssertEqual(result.events.map(\.kind), [.auto, .planReset])
    }

    func testManyIdsAreAllRemembered() {
        var state = AlertState()
        for day in 1...30 {
            state = AlertEngine.notices(state, [reset(at: String(format: "2026-11-%02dT11:04:15Z", day))], policy: quiet, now: clock).state
        }
        XCTAssertEqual(state.told.count, 30)
        XCTAssertEqual(AlertEngine.notices(state, [reset(at: "2026-11-01T11:04:15Z")], policy: notify, now: clock).events.count, 0)
    }

    func testTheAppsOwnResetNoticeStandsDownWhenTheGlanceSaysTheSame() {
        let own = AlertEvent(kind: .reset, id: "codex|weekly||reset|1796000000", title: "Codex weekly reset", body: "Ready to use again.")
        let other = AlertEvent(kind: .reset, id: "claude|weekly||reset|1796000000", title: "Claude weekly reset", body: "Ready to use again.")
        let low = AlertEvent(kind: .low, id: "codex|weekly||low|1", title: "Codex weekly at 90%", body: "")
        let kept = AlertEngine.withoutRepeatedResets([own, other, low], notices: [reset()], policy: notify)
        XCTAssertEqual(kept.map(\.id), [other.id, low.id])
        XCTAssertEqual(AlertEngine.withoutRepeatedResets([own], notices: [reset()], policy: quiet).count, 1, "Quiet: the glance's notice is not said, the switch is the operator's")
        XCTAssertEqual(AlertEngine.withoutRepeatedResets([own], notices: [], policy: notify).count, 1)
    }
}

/// `reset_held` notices (BR-QUOTA-013): a new held reset or one about to expire is said once, offers Use, and Quiet says nothing.
final class HeldResetNoticeTests: XCTestCase {
    private let notice = GlanceNotice(kind: "reset_held", id: "expiring|claude|claude-weekly|2026-12-15T13:00:00Z|1",
                                      title: "Claude weekly reset expires Tue 15 Dec", body: "1 reset unused. Use it before then or it is lost.",
                                      pool: "claude")

    func testSaidOnceWithUseOnTheProvidersTab() {
        let first = AlertEngine.notices(AlertState(), [notice], policy: PanelPrefs.LimitPolicy(mode: .notify))
        XCTAssertEqual(first.events.count, 1)
        XCTAssertEqual(first.events.first?.kind, .resetHeld)
        XCTAssertEqual(first.events.first?.offersUse, true)
        XCTAssertEqual(first.events.first?.tab, "claude")
        XCTAssertEqual(AlertEngine.notices(first.state, [notice], policy: PanelPrefs.LimitPolicy(mode: .notify)).events.count, 0)
    }

    func testQuietSaysNothing() {
        XCTAssertTrue(AlertEngine.notices(AlertState(), [notice], policy: PanelPrefs.LimitPolicy(mode: .quiet)).events.isEmpty)
    }
}
