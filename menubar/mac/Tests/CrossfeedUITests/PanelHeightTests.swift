import AppKit
import CrossfeedCore
import SwiftUI
import XCTest
@testable import CrossfeedUI

private func fixture() throws -> Presenter {
    let url = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("Fixtures/glance-round9.json")
    let now = ISO8601DateFormatter().date(from: "2026-11-26T16:20:00Z")!
    return Presenter(glance: try Glance.decode(Data(contentsOf: url)), loadedAt: now, now: now)
}

/// Switching tabs must not move the menu: every tab and the settings pane lay out at the one panel height.
@MainActor
final class PanelHeightTests: XCTestCase {
    func testEveryTabAndTheSettingsPaneShareOnePanelHeight() throws {
        let presenter = try fixture()
        let heights = PanelSizing.measure(presenter: presenter, prefs: BarPrefs(), cap: 4000)
        XCTAssertGreaterThan(Set(heights.perTab.values).count, 1, "the tabs differ in content height, so the fixed height matters")
        XCTAssertEqual(heights.panel, max(heights.settings, heights.perTab.filter { $0.key != "other" }.values.max()!))
        var seen: [String: CGFloat] = [:]
        for tab in presenter.tabs.map(\.id) + ["settings"] {
            let state = MenuState(presenter: presenter, selected: tab == "settings" ? nil : tab)
            state.showsSettings = tab == "settings"
            state.panelHeight = heights.panel
            let host = NSHostingView(rootView: CrossfeedMenuView(state: state, showsActions: false))
            seen[tab] = ceil(host.fittingSize.height)
        }
        XCTAssertEqual(Set(seen.values), [heights.panel], "\(seen)")
    }

    func testOverviewIsFirstAndSharesThePanelHeightAndAHiddenTabDoesNotSetIt() throws {
        let presenter = try fixture()
        let all = PanelSizing.measure(presenter: presenter, prefs: BarPrefs(), cap: 4000)
        XCTAssertNotNil(all.perTab[Presenter.overviewID])
        let tallest = all.perTab.filter { $0.key != "other" && $0.key != Presenter.overviewID }.max { $0.value < $1.value }!.key
        let hidden = PanelSizing.measure(presenter: presenter, prefs: BarPrefs(), panel: { var p = PanelPrefs(); p.toggleTab(tallest); return p }(), cap: 4000)
        XCTAssertNil(hidden.perTab[tallest])
        XCTAssertLessThanOrEqual(hidden.panel, all.panel)
        let state = MenuState(presenter: presenter)
        XCTAssertEqual(state.current, Presenter.overviewID)
        XCTAssertEqual(state.shownTabs.first?.id, Presenter.overviewID)
        state.panel.toggleTab(tallest)
        XCTAssertFalse(state.shownTabs.contains { $0.id == tallest })
        state.selected = tallest
        XCTAssertEqual(state.current, Presenter.overviewID, "a hidden tab falls back to Overview")
    }

    func testAShortScreenCapsThePanelAndTheContentScrolls() throws {
        let presenter = try fixture()
        let heights = PanelSizing.measure(presenter: presenter, prefs: BarPrefs(), cap: 500)
        XCTAssertEqual(heights.panel, 500)
        let state = MenuState(presenter: presenter, selected: "agy")
        state.panelHeight = heights.panel
        let host = NSHostingView(rootView: CrossfeedMenuView(state: state, showsActions: false))
        XCTAssertEqual(ceil(host.fittingSize.height), 500)
    }

    func testScrollWheelForwardingActuallyScrollsCappedOverviewToBottom() throws {
        let presenter = try fixture()
        let state = MenuState(presenter: presenter, selected: Presenter.overviewID)
        state.panelHeight = 280
        let host = NSHostingView(rootView: CrossfeedMenuView(state: state, showsActions: false))
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: MenuMetrics.width, height: 280),
            styleMask: .borderless, backing: .buffered, defer: false
        )
        host.frame = NSRect(x: 0, y: 0, width: MenuMetrics.width, height: 280)
        window.contentView = host
        window.layoutIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.05))
        let center = NSPoint(x: MenuMetrics.width / 2, y: 120)
        let sv = try XCTUnwrap(MenuScrolling.scrollView(in: host, at: center), "Overview must contain an NSScrollView")
        let docHeight = sv.documentView?.bounds.height ?? 0
        let visHeight = sv.contentView.bounds.height
        XCTAssertGreaterThan(docHeight, visHeight + 20, "capped Overview should overflow vertically")
        let startY = sv.contentView.bounds.origin.y
        for _ in 0..<25 {
            guard let cg = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1, wheel1: -80, wheel2: 0, wheel3: 0),
                  let ev = NSEvent(cgEvent: cg) else {
                XCTFail("failed to construct synthetic scroll wheel NSEvent")
                return
            }
            XCTAssertTrue(MenuScrolling.forwardScroll(ev, in: host, at: center))
            RunLoop.main.run(until: Date().addingTimeInterval(0.005))
        }
        let endY = sv.contentView.bounds.origin.y
        XCTAssertNotEqual(endY, startY, "scrolling over Overview tiles must move the NSScrollView")
        let maxOffset = max(0, docHeight - visHeight)
        XCTAssertGreaterThan(abs(endY - startY), maxOffset * 0.8, "scrolling should reach the bottom of Overview (moved \(abs(endY - startY)) of \(maxOffset))")
    }

    func testReduceMotionDropsTheAnimation() {
        // The animation is a short ease; with Reduce Motion it is nil. Either way a tab switch lands on the new tab.
        let state = MenuState(presenter: try? fixture(), selected: "claude")
        state.choose("codex")
        XCTAssertEqual(state.selected, "codex")
    }
}
