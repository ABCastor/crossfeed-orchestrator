import AppKit
import CrossfeedCore
import SwiftUI
import XCTest
@testable import CrossfeedUI

private func presenter() throws -> Presenter {
    let url = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("Fixtures/glance-round13.json")
    let now = ISO8601DateFormatter().date(from: "2026-11-27T10:02:00Z")!
    return Presenter(glance: try Glance.decode(Data(contentsOf: url)), loadedAt: now, now: now, timeZone: TimeZone(identifier: "Europe/Rome")!)
}

@MainActor
final class Round13UITests: XCTestCase {
    func testMoreOpensItsListAndARowOpensItsTabWithMoreMarked() throws {
        let state = MenuState(presenter: try presenter(), selected: Presenter.overviewID)
        XCTAssertEqual(state.stripTabs.last?.id, PanelPrefs.moreID)
        XCTAssertFalse(state.moreSelected)
        state.choose(PanelPrefs.moreID)
        XCTAssertTrue(state.moreOpen)
        XCTAssertTrue(state.moreSelected)
        state.choose("copilot")
        XCTAssertFalse(state.moreOpen)
        XCTAssertEqual(state.current, "copilot")
        XCTAssertTrue(state.moreSelected, "a tab that sits in More marks More in the strip")
        XCTAssertEqual(state.panel.lastTab, "copilot")
        state.choose(PanelPrefs.moreID)
        XCTAssertTrue(state.moreOpen, "More again shows the list")
        state.choose("claude")
        XCTAssertFalse(state.moreSelected)
        state.choose(PanelPrefs.moreID)
        state.choose("other:lab-relay")
        XCTAssertEqual(state.current, "other", "an old Other pool's row opens the Other page")
    }

    func testAHiddenMoreTabNoLongerOpensAndOpenOnMayNameAMoreTab() throws {
        let state = MenuState(presenter: try presenter(), selected: "openrouter-free")
        XCTAssertEqual(state.current, "openrouter-free")
        state.panel.openOn = "openrouter-free"
        XCTAssertEqual(state.panel.startTab(shown: state.shownTabs.map(\.id)), "openrouter-free")
        state.panel.setPlacement("openrouter-free", .off)
        XCTAssertEqual(state.current, Presenter.overviewID)
    }

    func testDroppingOnTheMoreTabAndOnTheStripMovesATab() throws {
        let state = MenuState(presenter: try presenter(), selected: Presenter.overviewID)
        let ids = state.presenter?.tabs.map(\.id) ?? []
        state.onReorder = { from, to in state.panel.drop(from, onto: to, among: ids) }
        // a strip tab onto More
        state.tileFrames = ["claude": CGRect(x: 0, y: 0, width: 40, height: 40), "more": CGRect(x: 100, y: 0, width: 40, height: 40)]
        state.beginPointer(at: CGPoint(x: 20, y: 20))
        state.movePointer(to: CGPoint(x: 60, y: 24))
        XCTAssertEqual(state.draggedTile, "claude")
        state.movePointer(to: CGPoint(x: 120, y: 20))
        XCTAssertEqual(state.dropTile, "more")
        XCTAssertTrue(state.endPointer(at: CGPoint(x: 120, y: 20)))
        XCTAssertEqual(state.panel.placement(of: "claude"), .more)
        // More cannot itself be carried
        state.beginPointer(at: CGPoint(x: 120, y: 20))
        state.movePointer(to: CGPoint(x: 20, y: 20))
        XCTAssertNil(state.draggedTile)
        state.cancelPointer()
        // a row out to the strip
        state.tileFrames = ["codex": CGRect(x: 0, y: 0, width: 40, height: 40), "copilot": CGRect(x: 0, y: 100, width: 300, height: 34)]
        state.beginPointer(at: CGPoint(x: 100, y: 110))
        state.movePointer(to: CGPoint(x: 90, y: 60))
        state.movePointer(to: CGPoint(x: 20, y: 20))
        XCTAssertTrue(state.endPointer(at: CGPoint(x: 20, y: 20)))
        XCTAssertEqual(state.panel.placement(of: "copilot"), .shown)
    }

    func testTheMoreListShowsEveryRowAndAddProviderLast() throws {
        let state = MenuState(presenter: try presenter(), selected: Presenter.overviewID)
        state.moreOpen = true
        let host = NSHostingView(rootView: CrossfeedMenuView(state: state, showsActions: true))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: MenuMetrics.width, height: 600), styleMask: .borderless, backing: .buffered, defer: false)
        window.contentView = host
        host.frame = NSRect(x: 0, y: 0, width: MenuMetrics.width, height: ceil(host.fittingSize.height))
        host.layoutSubtreeIfNeeded()
        RunLoop.current.run(until: Date().addingTimeInterval(0.2))
        let rows = ["copilot", "openrouter-free", "gemini-metered", "chatgpt-work", "other:lab-relay"]
        XCTAssertTrue(rows.allSatisfy { state.tileFrames[$0] != nil }, "\(state.tileFrames.keys.sorted())")
        let add = try XCTUnwrap(state.controlFrames[.addProvider])
        XCTAssertGreaterThan(add.minY, state.tileFrames["other:lab-relay"]!.minY)
        XCTAssertNotNil(state.controlFrames[.quit])
    }

    func testOverviewEndsWithTheAddProviderTileThenTheFooter() throws {
        let state = MenuState(presenter: try presenter(), selected: Presenter.overviewID)
        let host = NSHostingView(rootView: CrossfeedMenuView(state: state, showsActions: true))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: MenuMetrics.width, height: 600), styleMask: .borderless, backing: .buffered, defer: false)
        window.contentView = host
        host.frame = NSRect(x: 0, y: 0, width: MenuMetrics.width, height: ceil(host.fittingSize.height))
        host.layoutSubtreeIfNeeded()
        RunLoop.current.run(until: Date().addingTimeInterval(0.2))
        let add = try XCTUnwrap(state.controlFrames[.addProvider]), console = try XCTUnwrap(state.controlFrames[.console])
        XCTAssertLessThan(add.maxY, console.minY, "the footer comes after the tile")
        let tiles = state.blockFrames.values.map(\.rect.maxY).max() ?? 0
        XCTAssertLessThanOrEqual(tiles, add.minY, "Add provider is the last tile")
    }
}

/// Item 5 as far as the panel's own surface goes: from the strip to the bottom edge the hosted view is one colour, and no row of
/// the footer region is a hairline. (What macOS draws around a menu item's view is not part of this view; see the README.)
@MainActor
final class Round13OneSurfaceTests: XCTestCase {
    private func render(_ appearance: NSAppearance, state: MenuState) -> NSBitmapImageRep {
        let host = NSHostingView(rootView: CrossfeedMenuView(state: state, showsActions: true))
        host.appearance = appearance
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: MenuMetrics.width, height: 600), styleMask: .borderless, backing: .buffered, defer: false)
        window.appearance = appearance
        window.contentView = host
        host.frame = NSRect(x: 0, y: 0, width: MenuMetrics.width, height: ceil(host.fittingSize.height))
        host.layoutSubtreeIfNeeded()
        RunLoop.current.run(until: Date().addingTimeInterval(0.2))
        let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(host.bounds.width * 2), pixelsHigh: Int(host.bounds.height * 2), bitsPerSample: 8,
                                   samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        rep.size = host.bounds.size
        host.cacheDisplay(in: host.bounds, to: rep)
        return rep
    }

    private func same(_ a: NSColor, _ b: NSColor) -> Bool {
        guard let a = a.usingColorSpace(.sRGB), let b = b.usingColorSpace(.sRGB) else { return false }
        return abs(a.redComponent - b.redComponent) < 0.012 && abs(a.greenComponent - b.greenComponent) < 0.012 && abs(a.blueComponent - b.blueComponent) < 0.012
    }

    private func check(_ look: NSAppearance.Name, tab: String) throws {
        let appearance = NSAppearance(named: look)!
        let state = MenuState(presenter: try presenter(), selected: tab)
        let rep = render(appearance, state: state)
        var sunk = NSColor.clear
        appearance.performAsCurrentDrawingAppearance { sunk = CF.sunkNS.usingColorSpace(.sRGB) ?? .clear }
        let w = rep.pixelsWide, h = rep.pixelsHigh
        // The two outer pixel columns are the panel colour all the way down: no band, no change at the footer.
        for x in [1, w - 2] {
            for y in 0..<h {
                guard let color = rep.colorAt(x: x, y: y) else { return XCTFail("no pixel") }
                XCTAssertTrue(same(color, sunk), "x \(x) y \(y) of \(h): not the panel colour in \(look.rawValue)")
                if !same(color, sunk) { return }
            }
        }
        // From just above the footer's first row to the bottom edge: no row is a rule, that is, a row whose pixels are nearly all one
        // other colour. (A native separator sat here, as a hairline across the panel.)
        let top = Int((state.controlFrames[.console]?.minY ?? CGFloat(h) / 2 - 60) * 2) - 8
        XCTAssertGreaterThan(top, h / 2, "the footer is found at the bottom")
        XCTAssertEqual(rules(rep, sunk, rows: top..<h), 0, "a hairline or band in the footer region, \(look.rawValue), \(tab)")
    }

    /// Rows (in pixels from the top) in which more than 90% of the sampled pixels across the panel are not the panel colour.
    private func rules(_ rep: NSBitmapImageRep, _ sunk: NSColor, rows: Range<Int>) -> Int {
        var count = 0
        for y in rows {
            var off = 0, total = 0
            for x in stride(from: 40, to: rep.pixelsWide - 40, by: 2) {
                total += 1
                if let color = rep.colorAt(x: x, y: y), !same(color, sunk) { off += 1 }
            }
            if Double(off) / Double(total) > 0.9 { count += 1 }
        }
        return count
    }

    func testOverviewIsOneColourToTheBottomLightAndDark() throws {
        try check(.aqua, tab: Presenter.overviewID)
        try check(.darkAqua, tab: Presenter.overviewID)
    }

    func testAProviderTabIsOneColourToTheBottomLightAndDark() throws {
        try check(.aqua, tab: "claude")
        try check(.darkAqua, tab: "claude")
    }

    func testTheDetectorSeesARuleWhenThereIsOne() throws {
        // The footer as it was had a rule above each group of rows (the native separators). Drawn into the same render, the
        // detector must count it.
        let appearance = NSAppearance(named: .aqua)!
        let state = MenuState(presenter: try presenter(), selected: Presenter.overviewID)
        let rep = render(appearance, state: state)
        var sunk = NSColor.clear, rule = NSColor.clear
        appearance.performAsCurrentDrawingAppearance { sunk = CF.sunkNS.usingColorSpace(.sRGB) ?? .clear; rule = CF.ruleNS.usingColorSpace(.sRGB) ?? .clear }
        let h = rep.pixelsHigh
        let before = rules(rep, sunk, rows: (h - 300)..<h)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        rule.setFill()
        NSRect(x: 0, y: 150 / 2, width: rep.size.width, height: 1).fill()   // 75 points above the bottom edge
        NSGraphicsContext.restoreGraphicsState()
        XCTAssertGreaterThan(rules(rep, sunk, rows: (h - 300)..<h), before)
    }
}
