import Foundation
import XCTest
@testable import CrossfeedCore

private func fixtureData(_ name: String) throws -> Data {
    let url = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("Fixtures").appendingPathComponent(name)
    return try Data(contentsOf: url)
}

private let now = ISO8601DateFormatter().date(from: "2026-11-27T10:02:00Z")!

private func presenter() throws -> Presenter {
    Presenter(glance: try Glance.decode(fixtureData("glance-round13.json")), loadedAt: now, now: now, timeZone: TimeZone(identifier: "Europe/Rome")!)
}

private func tempStore() -> PanelPrefsStore {
    PanelPrefsStore(url: FileManager.default.temporaryDirectory.appendingPathComponent("crossfeed-r13-\(UUID().uuidString)").appendingPathComponent("panel.json"))
}

private func write(_ json: String, to store: PanelPrefsStore) throws {
    try FileManager.default.createDirectory(at: store.url.deletingLastPathComponent(), withIntermediateDirectories: true)
    try Data(json.utf8).write(to: store.url)
}

/// When a limit runs out: panel.json `limit_policy`, its migration, and the notices each mode makes.
final class Round13LimitPolicyTests: XCTestCase {
    func testTheOldSwitchBecomesModeAutoAndTheKeyIsDroppedOnTheNextWrite() throws {
        let store = tempStore()
        try write(#"{"schema":1,"auto_use_resets":"when_used_up"}"#, to: store)
        var panel = store.load()
        XCTAssertEqual(panel.limitPolicy, PanelPrefs.LimitPolicy(mode: .auto, minHours: 12))
        store.save(panel)
        var json = try JSONSerialization.jsonObject(with: Data(contentsOf: store.url)) as! [String: Any]
        XCTAssertNil(json["auto_use_resets"])
        XCTAssertEqual((json["limit_policy"] as? [String: Any])?["mode"] as? String, "auto")
        panel.limitPolicy.mode = .notify
        store.save(panel)
        json = try JSONSerialization.jsonObject(with: Data(contentsOf: store.url)) as! [String: Any]
        XCTAssertEqual((json["limit_policy"] as? [String: Any])?["mode"] as? String, "notify", "the policy wins; the old key does not come back")
    }

    func testTheOldOffAndTheNewKeyAreRead() throws {
        let store = tempStore()
        try write(#"{"schema":1,"auto_use_resets":"off"}"#, to: store)
        XCTAssertEqual(store.load().limitPolicy.mode, .notify)
        try write(#"{"schema":1,"auto_use_resets":"when_used_up","limit_policy":{"mode":"quiet","min_hours":30}}"#, to: store)
        XCTAssertEqual(store.load().limitPolicy, PanelPrefs.LimitPolicy(mode: .quiet, minHours: 30), "limit_policy wins over the old key")
    }

    func testHoursStayBetweenOneAndAHundredSixtyEight() throws {
        let store = tempStore()
        for (raw, expected) in [(0, 1), (1, 1), (168, 168), (169, 168), (-5, 1)] {
            try write(#"{"schema":1,"limit_policy":{"mode":"auto","min_hours":\#(raw)}}"#, to: store)
            XCTAssertEqual(store.load().limitPolicy.minHours, expected)
        }
        try write(#"{"schema":1,"limit_policy":{"mode":"auto","min_hours":"x"}}"#, to: store)
        XCTAssertEqual(store.load().limitPolicy.minHours, 12)
    }

    func testKeysTheMenuDoesNotKnowInsideLimitPolicyAreKept() throws {
        let store = tempStore()
        try write(#"{"schema":1,"limit_policy":{"mode":"auto","min_hours":12,"note":"kept"}}"#, to: store)
        var panel = store.load()
        panel.limitPolicy.minHours = 20
        store.save(panel)
        let json = try JSONSerialization.jsonObject(with: Data(contentsOf: store.url)) as! [String: Any]
        let policy = json["limit_policy"] as! [String: Any]
        XCTAssertEqual(policy["note"] as? String, "kept")
        XCTAssertEqual(policy["min_hours"] as? Int, 20)
    }

    // MARK: What each mode tells

    private func claude(used: Double, held: Int = 1, in hours: Double = 60) -> AlertWindow {
        AlertWindow(key: "claude|weekly|", label: "Claude weekly", used: used, resetAt: now.addingTimeInterval(hours * 3600),
                    resetText: "Resets in \(Int(hours))h", held: held, tab: "claude")
    }

    private func codex(used: Double) -> AlertWindow {
        AlertWindow(key: "codex|weekly|", label: "Codex weekly", used: used, resetAt: now.addingTimeInterval(80 * 3600),
                    resetText: "Resets in 3d 8h", tab: "codex", credits: "11,872 credits")
    }

    private func events(_ before: AlertWindow, _ after: AlertWindow, policy: PanelPrefs.LimitPolicy, low: Bool = false) -> [AlertEvent] {
        let first = AlertEngine.step(AlertState(), [before], now: now, low: low, reset: false, policy: policy)
        return AlertEngine.step(first.state, [after], now: now.addingTimeInterval(60), low: low, reset: false, policy: policy).events
    }

    func testNotifyTellsWhatCanHelpInFewWords() {
        let policy = PanelPrefs.LimitPolicy()
        let reset = events(claude(used: 80), claude(used: 100), policy: policy)
        XCTAssertEqual(reset.map(\.title), ["Claude weekly used up"])
        XCTAssertEqual(reset.first?.body, "🎟️ 1 reset")
        XCTAssertEqual(reset.first?.offersUse, true)
        XCTAssertEqual(reset.first?.offersCredits, false)
        let credits = events(codex(used: 80), codex(used: 100), policy: policy)
        XCTAssertEqual(credits.first?.body, "🪙 11,872 credits")
        XCTAssertEqual(credits.first?.offersCredits, true)
        XCTAssertEqual(credits.first?.offersUse, false)
        var both = claude(used: 100, held: 2); both.credits = "$12.54"
        XCTAssertEqual(events(claude(used: 80, held: 2), both, policy: policy).first?.body, "🎟️ 2 resets · 🪙 $12.54")
    }

    func testUsedUpNeedsNoRunningLowSwitch() {
        XCTAssertEqual(events(claude(used: 80), claude(used: 100), policy: PanelPrefs.LimitPolicy(), low: false).count, 1)
        XCTAssertEqual(events(claude(used: 70), claude(used: 95), policy: PanelPrefs.LimitPolicy(), low: false).count, 0, "running low keeps its own switch")
        XCTAssertEqual(events(claude(used: 70), claude(used: 95), policy: PanelPrefs.LimitPolicy(), low: true).count, 1)
    }

    func testQuietSaysNothingAtAllNotEvenRunningLow() {
        let quiet = PanelPrefs.LimitPolicy(mode: .quiet)
        XCTAssertEqual(events(claude(used: 70), claude(used: 95), policy: quiet, low: true), [])
        XCTAssertEqual(events(claude(used: 80), claude(used: 100), policy: quiet, low: true), [])
        // memory moved on: turning Notify on later does not release the old news
        let first = AlertEngine.step(AlertState(), [claude(used: 80)], now: now, low: true, reset: false, policy: quiet)
        let second = AlertEngine.step(first.state, [claude(used: 100)], now: now, low: true, reset: false, policy: quiet)
        XCTAssertEqual(AlertEngine.step(second.state, [claude(used: 100)], now: now, low: true, reset: false, policy: PanelPrefs.LimitPolicy()).events, [])
    }

    func testAutoLeavesTheUsedUpNoticeToTheAutomaticUseWhenAResetIsFarEnoughAway() {
        let auto = PanelPrefs.LimitPolicy(mode: .auto, minHours: 12)
        XCTAssertEqual(events(claude(used: 80, in: 60), claude(used: 100, in: 60), policy: auto), [], "60 h away: fleetctl spends it")
        XCTAssertEqual(events(claude(used: 80, in: 6), claude(used: 100, in: 6), policy: auto).count, 1, "6 h away: behaves as Notify")
        XCTAssertEqual(events(claude(used: 80, held: 0), claude(used: 100, held: 0), policy: auto).count, 1, "no reset held: behaves as Notify")
        XCTAssertEqual(events(codex(used: 80), codex(used: 100), policy: auto).count, 1, "only Claude's resets can be used")
    }

    func testTheHoursComeFromTheSetting() {
        XCTAssertEqual(events(claude(used: 80, in: 60), claude(used: 100, in: 60), policy: PanelPrefs.LimitPolicy(mode: .auto, minHours: 72)).count, 1)
        XCTAssertEqual(events(claude(used: 80, in: 60), claude(used: 100, in: 60), policy: PanelPrefs.LimitPolicy(mode: .auto, minHours: 48)).count, 0)
    }

    func testOneNoticePerWindowPerNaturalReset() {
        let policy = PanelPrefs.LimitPolicy()
        var state = AlertState()
        var told: [String] = []
        func feed(_ window: AlertWindow, at offset: TimeInterval) {
            let result = AlertEngine.step(state, [window], now: now.addingTimeInterval(offset), low: false, reset: false, policy: policy)
            state = result.state
            told += result.events.map(\.id)
        }
        feed(claude(used: 50), at: 0)
        feed(claude(used: 100), at: 60)
        feed(claude(used: 100), at: 120)
        feed(claude(used: 100), at: 180)
        XCTAssertEqual(told.count, 1)
        // The window starts over (a new natural reset), then runs out again: told again, with another id.
        feed(AlertWindow(key: "claude|weekly|", label: "Claude weekly", used: 3, resetAt: now.addingTimeInterval(8 * 86400), resetText: "", held: 1, tab: "claude"), at: 3 * 86400)
        feed(AlertWindow(key: "claude|weekly|", label: "Claude weekly", used: 100, resetAt: now.addingTimeInterval(8 * 86400), resetText: "", held: 1, tab: "claude"), at: 4 * 86400)
        XCTAssertEqual(told.count, 2)
        XCTAssertEqual(Set(told).count, 2)
    }

    func testTheWindowsReadFromTheReadingCarryTheirCredits() throws {
        let windows = AlertEngine.windows(of: try presenter())
        XCTAssertEqual(windows.first { $0.key.hasPrefix("codex|weekly") }?.credits, "11,872 credits")
        XCTAssertEqual(windows.first { $0.key.hasPrefix("claude|weekly") }?.held, 1)
        XCTAssertEqual(windows.first { $0.key.hasPrefix("claude|weekly") }?.helpText, "🎟️ 1 reset")
    }

    func testAnAutomaticUseIsSaidOnceAndQuietSaysNothing() throws {
        let glance = try Glance.decode(fixtureData("glance-round13.json"))
        XCTAssertEqual(glance.notices.map(\.kind), ["auto_reset", "used_up", "used_up"])
        let told = AlertEngine.notices(AlertState(), glance.notices, policy: PanelPrefs.LimitPolicy())
        XCTAssertEqual(told.events.map(\.title), ["Used the weekly reset automatically"])
        XCTAssertEqual(AlertEngine.notices(told.state, glance.notices, policy: PanelPrefs.LimitPolicy()).events, [], "not twice")
        let quiet = AlertEngine.notices(AlertState(), glance.notices, policy: PanelPrefs.LimitPolicy(mode: .quiet))
        XCTAssertEqual(quiet.events, [])
        XCTAssertEqual(AlertEngine.notices(quiet.state, glance.notices, policy: PanelPrefs.LimitPolicy()).events, [], "memory moved on")
    }

    func testAnOldSavedAlertStateStillDecodes() throws {
        let old = #"{"windows":{"claude|weekly|":{"level":1,"used":91,"peak":91}}}"#
        let state = try JSONDecoder().decode(AlertState.self, from: Data(old.utf8))
        XCTAssertEqual(state.windows["claude|weekly|"]?.level, 1)
        XCTAssertEqual(state.told, [])
    }
}

/// Every tab is Shown, In More or Off.
final class Round13MoreTabsTests: XCTestCase {
    private let all = ["claude", "codex", "copilot", "agy", "go", "openrouter-free", "gemini-metered", "chatgpt-work", "other"]

    func testTheDefaultIsTheFourTabsTheOperatorChoseAndOtherIsAlwaysMore() {
        let panel = PanelPrefs()
        XCTAssertEqual(panel.moreTabs, ["copilot", "openrouter-free", "gemini-metered", "chatgpt-work"])
        XCTAssertEqual(all.map { panel.placement(of: $0) },
                       [.shown, .shown, .more, .shown, .shown, .more, .more, .more, .more])
        XCTAssertEqual(panel.placement(of: "overview"), .shown)
    }

    func testOffWinsAndSetPlacementKeepsOneStateForATab() {
        var panel = PanelPrefs()
        panel.setPlacement("claude", .more)
        XCTAssertEqual(panel.placement(of: "claude"), .more)
        XCTAssertEqual(panel.moreTabs.last, "claude", "a tab put in More goes last")
        panel.setPlacement("claude", .off)
        XCTAssertEqual(panel.placement(of: "claude"), .off)
        XCTAssertFalse(panel.moreTabs.contains("claude"))
        XCTAssertTrue(panel.hiddenTabs.contains("claude"))
        panel.setPlacement("claude", .shown)
        XCTAssertEqual(panel.placement(of: "claude"), .shown)
        XCTAssertFalse(panel.hiddenTabs.contains("claude"))
        panel.hiddenTabs = ["copilot"]
        XCTAssertEqual(panel.placement(of: "copilot"), .off, "off wins over More")
        panel.setPlacement("overview", .off)
        XCTAssertEqual(panel.placement(of: "overview"), .shown, "Overview cannot be moved")
    }

    func testMoreTabsAreKeptInTheFileWithTheFilesIdsAndSurviveARestart() throws {
        let store = tempStore()
        var panel = PanelPrefs()
        panel.setPlacement("go", .more)
        panel.moreTabs = ["go", "copilot"]
        store.save(panel)
        let json = try JSONSerialization.jsonObject(with: Data(contentsOf: store.url)) as! [String: Any]
        XCTAssertEqual(json["more_tabs"] as? [String], ["opencode", "copilot"])
        XCTAssertEqual(store.load().moreTabs, ["go", "copilot"])
    }

    func testAFileWithoutMoreTabsGetsTheDefaultAndAnEmptyListMeansNothingIsInMore() throws {
        let store = tempStore()
        try write(#"{"schema":1}"#, to: store)
        XCTAssertEqual(store.load().moreTabs, PanelPrefs.defaultMore)
        try write(#"{"schema":1,"more_tabs":[]}"#, to: store)
        XCTAssertEqual(store.load().moreTabs, [])
        try write(#"{"schema":1,"more_tabs":["copilot","copilot","more","overview","other",7]}"#, to: store)
        XCTAssertEqual(store.load().moreTabs, ["copilot"])
    }

    func testDraggingATabOntoMoreMovesItThere() {
        var panel = PanelPrefs()
        XCTAssertTrue(panel.drop("claude", onto: PanelPrefs.moreID, among: all))
        XCTAssertEqual(panel.placement(of: "claude"), .more)
        XCTAssertEqual(panel.moreOrdered(all).last, "claude")
        XCTAssertFalse(panel.drop("claude", onto: PanelPrefs.moreID, among: all), "already there")
        XCTAssertFalse(panel.drop("overview", onto: PanelPrefs.moreID, among: all))
        XCTAssertFalse(panel.drop(PanelPrefs.moreID, onto: "codex", among: all))
    }

    func testDraggingARowOntoTheStripBringsItBackAtThatPlace() {
        var panel = PanelPrefs()
        XCTAssertTrue(panel.drop("copilot", onto: "codex", among: all))
        XCTAssertEqual(panel.placement(of: "copilot"), .shown)
        let strip = panel.orderedTabs(all).filter { panel.placement(of: $0) == .shown }
        XCTAssertLessThan(strip.firstIndex(of: "copilot")!, strip.firstIndex(of: "codex")!)
        XCTAssertFalse(panel.moreOrdered(all).contains("copilot"))
    }

    func testDraggingAcrossTheListReordersMoreAndAStripTabCanGoInAtARow() {
        var panel = PanelPrefs()
        XCTAssertEqual(panel.moreOrdered(all), ["copilot", "openrouter-free", "gemini-metered", "chatgpt-work"])
        XCTAssertTrue(panel.drop("chatgpt-work", onto: "copilot", among: all))
        XCTAssertEqual(panel.moreOrdered(all), ["chatgpt-work", "copilot", "openrouter-free", "gemini-metered"])
        XCTAssertTrue(panel.drop("agy", onto: "openrouter-free", among: all))
        XCTAssertEqual(panel.placement(of: "agy"), .more)
        XCTAssertEqual(panel.moreOrdered(all), ["chatgpt-work", "copilot", "agy", "openrouter-free", "gemini-metered"])
        XCTAssertFalse(panel.drop("go", onto: "other", among: all), "Other's rows stay where they are")
    }

    func testTheStripHasMoreLastAndTheListHoldsTheOldOtherPoolsAsRows() throws {
        let p = try presenter()
        let panel = PanelPrefs()
        XCTAssertEqual(p.stripTabs(panel: panel).map(\.id), ["overview", "claude", "codex", "agy", "go", "more"])
        XCTAssertEqual(p.stripTabs(panel: panel).last?.title, "More")
        let rows = p.moreRows(panel: panel)
        XCTAssertEqual(rows.map(\.id), ["copilot", "openrouter-free", "gemini-metered", "chatgpt-work", "other:lab-relay"])
        XCTAssertEqual(rows.map(\.tab), ["copilot", "openrouter-free", "gemini-metered", "chatgpt-work", "other"])
        XCTAssertEqual(rows.last?.movable, false)
        XCTAssertEqual(rows.first?.used, 0, "the tightest window of the tab")
        XCTAssertNil(p.stripTabs(panel: panel).first { $0.id == "other" }, "Other is not a tab of the strip any more")
    }

    func testMoreLeavesTheStripWhenNothingIsInIt() throws {
        let p = try presenter()
        var panel = PanelPrefs()
        panel.moreTabs = []
        XCTAssertEqual(p.stripTabs(panel: panel).map(\.id).last, "more", "Other still sits in More")
        panel.setPlacement("other", .off)
        XCTAssertEqual(p.stripTabs(panel: panel).map(\.id), ["overview", "claude", "codex", "copilot", "agy", "go", "openrouter-free", "gemini-metered", "chatgpt-work"])
    }

    func testEveryTabThatIsNotOffOpens() throws {
        let p = try presenter()
        var panel = PanelPrefs()
        panel.setPlacement("claude", .off)
        let open = p.openableTabs(panel: panel).map(\.id)
        XCTAssertFalse(open.contains("claude"))
        XCTAssertTrue(open.contains("copilot"), "a More tab opens, and Open on may name it")
        XCTAssertEqual(open.first, "overview")
    }
}

/// Add provider and the notices of the glance.
final class Round13LinkTests: XCTestCase {
    func testAddProviderOpensTheConsolesFormAfterSignIn() throws {
        let signed = ConsolePage.signedURL(from: "Sign-in link for this launch: http://127.0.0.1:8765/login?key=abc")!
        let url = try XCTUnwrap(ConsolePage.addProvider.url(from: signed))
        let parts = try XCTUnwrap(URLComponents(url: url, resolvingAgainstBaseURL: false))
        XCTAssertEqual(parts.host, "127.0.0.1")
        XCTAssertEqual(parts.path, "/login")
        XCTAssertEqual(parts.queryItems?.first { $0.name == "key" }?.value, "abc")
        XCTAssertEqual(parts.queryItems?.first { $0.name == "next" }?.value, "/#provider-setup", "the one fixed target")
        XCTAssertNil(parts.fragment)
    }

    func testTheGlanceCarriesNoticesAndAnOlderOneHasNone() throws {
        XCTAssertEqual(try Glance.decode(fixtureData("glance-round13.json")).notices.first?.text, "Used the weekly reset automatically")
        XCTAssertEqual(try Glance.decode(fixtureData("glance-round12c.json")).notices, [])
    }
}
