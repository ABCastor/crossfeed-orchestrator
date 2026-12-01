import AppKit
import CrossfeedCore
import CrossfeedUI
import XCTest

final class StatusInkTests: XCTestCase {
    // Relative luminance in linear sRGB; compare the actual image submitted to
    // AppKit, not the pre-composition alpha mask or a separate preview renderer.
    private func luminance(_ color: NSColor, inverted: Bool) -> CGFloat {
        let c = color.usingColorSpace(.sRGB)!
        func linear(_ v: CGFloat) -> CGFloat {
            let x = inverted ? 1 - v : v
            return x <= 0.04045 ? x / 12.92 : pow((x + 0.055) / 1.055, 2.4)
        }
        return linear(c.redComponent) * 0.2126 + linear(c.greenComponent) * 0.7152 + linear(c.blueComponent) * 0.0722
    }

    @MainActor func testPercentageAndMarkKeepContrastOnLightDarkAndSelectedMaterials() throws {
        _ = NSApplication.shared
        let assets = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Resources/ProviderLogos")
        _ = ProviderAssets.load(from: assets)
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        defer { NSStatusBar.system.removeStatusItem(item) }
        let button = try XCTUnwrap(item.button)
        for icon in [BarPrefs.Icon.logo, .none] {
            for deficit in [true, false] {
                let s = BarSummary(text: "23%", left: nil, right: 23, deficit: deficit,
                                   tooltip: "Codex 23% used", logo: .openai, icon: icon)
                MenuBarIcon.paint(s, on: button)
                let mark = try XCTUnwrap(button.image)
                XCTAssertFalse(mark.isTemplate, "the compositor must preserve both ink and backing")
                XCTAssertEqual(button.imagePosition, .imageOnly)
                XCTAssertEqual(mark.accessibilityDescription, s.tooltip)
                for surface in [CGFloat(0.94), 0.0, 0.15] {
                    let composite = NSImage(size: mark.size, flipped: false) { rect in
                        NSColor(white: surface, alpha: 1).setFill(); rect.fill()
                        mark.draw(in: rect)
                        return true
                    }
                    let b = try XCTUnwrap(composite.tiffRepresentation.flatMap(NSBitmapImageRep.init(data:)))
                    let scale = CGFloat(b.pixelsWide) / mark.size.width
                    let split = Int((icon == .logo ? 21 : 4) * scale)
                    for inverted in [true, false] {
                        let backing = luminance(try XCTUnwrap(b.colorAt(x: Int(2 * scale), y: b.pixelsHigh / 2)), inverted: inverted)
                        func legiblePixels(_ range: Range<Int>, minimum: CGFloat) -> Int {
                            range.reduce(0) { count, x in count + (1..<(b.pixelsHigh - 1)).filter { y in
                                let ink = luminance(b.colorAt(x: x, y: y)!, inverted: inverted)
                                return (max(ink, backing) + 0.05) / (min(ink, backing) + 0.05) >= minimum
                            }.count }
                        }
                        if icon == .logo { XCTAssertGreaterThan(legiblePixels(Int(4 * scale)..<split, minimum: 3), 10) }
                        XCTAssertGreaterThan(legiblePixels(split..<(b.pixelsWide - Int(4 * scale)), minimum: 4.5), 20)
                    }
                }
            }
        }
    }
}
