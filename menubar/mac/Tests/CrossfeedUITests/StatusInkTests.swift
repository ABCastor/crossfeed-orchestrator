import AppKit
import CrossfeedCore
import CrossfeedUI
import XCTest

final class StatusInkTests: XCTestCase {
    @MainActor func testNeutralCodexAndNumberAreOneSystemTintedMask() throws {
        _ = NSApplication.shared
        let assets = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Resources/ProviderLogos")
        _ = ProviderAssets.load(from: assets)
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        defer { NSStatusBar.system.removeStatusItem(item) }
        let button = try XCTUnwrap(item.button)
        for appearance in [NSAppearance.Name.aqua, .darkAqua] {
            button.appearance = NSAppearance(named: appearance)
            for icon in [BarPrefs.Icon.logo, .none] {
                let summary = BarSummary(text: "23%", left: nil, right: 23, deficit: false,
                                         tooltip: "Codex 23% used", logo: .openai, icon: icon)
                MenuBarIcon.paint(summary, on: button)
                XCTAssertEqual(button.title, "")
                XCTAssertEqual(button.imagePosition, .imageOnly)
                XCTAssertNil(button.contentTintColor)
                let mask = try XCTUnwrap(button.image)
                XCTAssertTrue(mask.isTemplate)
                let bitmap = try XCTUnwrap(mask.tiffRepresentation.flatMap(NSBitmapImageRep.init(data:)))
                let scale = CGFloat(bitmap.pixelsWide) / mask.size.width
                let split = icon == .logo ? Int(16 * scale) : 0
                func ink(_ range: Range<Int>) -> Int {
                    range.reduce(0) { total, x in total + (0..<bitmap.pixelsHigh).filter {
                        (bitmap.colorAt(x: x, y: $0)?.alphaComponent ?? 0) > 0.5
                    }.count }
                }
                if split > 0 { XCTAssertGreaterThan(ink(0..<min(split, bitmap.pixelsWide)), 10) }
                XCTAssertGreaterThan(bitmap.pixelsWide, split)
                if bitmap.pixelsWide > split { XCTAssertGreaterThan(ink(split..<bitmap.pixelsWide), 20) }
            }
        }
    }
}
