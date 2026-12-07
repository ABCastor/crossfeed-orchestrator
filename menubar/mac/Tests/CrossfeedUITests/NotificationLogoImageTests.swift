import AppKit
import CrossfeedCore
import CrossfeedUI
import XCTest

final class NotificationLogoImageTests: XCTestCase {
    func testEveryProviderLogoRendersAsASquarePNG() throws {
        let assets = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Resources/ProviderLogos")
        _ = ProviderAssets.load(from: assets)
        for logo in ProviderLogo.allCases {
            let data = try XCTUnwrap(NotificationLogo.png(logo), "\(logo)")
            let rep = try XCTUnwrap(NSBitmapImageRep(data: data))
            XCTAssertEqual(rep.pixelsWide, 256); XCTAssertEqual(rep.pixelsHigh, 256)
            // The background is transparent and the mark is drawn.
            XCTAssertEqual(rep.colorAt(x: 2, y: 2)!.alphaComponent, 0, "\(logo) has a background")
            var inked = 0
            for x in stride(from: 32, to: 224, by: 4) { for y in stride(from: 32, to: 224, by: 4) where rep.colorAt(x: x, y: y)!.alphaComponent > 0.5 {
                inked += 1
            } }
            XCTAssertGreaterThan(inked, 20, "\(logo) left no mark")
            if logo == .antigravity {
                // The SVG-only AppKit render turns the original gradients into flat colour bands.
                let reds = Set((24..<232).compactMap { y -> Int? in
                    // The filtered source is translucent even at the centre. Sample visible ink, not just fully opaque pixels.
                    guard let c = rep.colorAt(x: 128, y: y)?.usingColorSpace(.sRGB), c.alphaComponent > 0.5 else { return nil }
                    return Int((255 * c.redComponent).rounded())
                })
                XCTAssertGreaterThan(reds.count, 30, "Antigravity lost its colour gradient")
            }
            // A one-colour mark is light on a dark notification and dark on a light one.
            if let dark = NotificationLogo.png(logo, dark: true), let darkRep = NSBitmapImageRep(data: dark), logo == .openai {
                func luminance(_ r: NSBitmapImageRep) -> CGFloat {
                    var sum: CGFloat = 0, n: CGFloat = 0
                    for x in stride(from: 32, to: 224, by: 2) { for y in stride(from: 32, to: 224, by: 2) {
                        let c = r.colorAt(x: x, y: y)!.usingColorSpace(.sRGB)!
                        if c.alphaComponent > 0.9 { sum += c.redComponent; n += 1 }
                    } }
                    return n > 0 ? sum / n : 0
                }
                XCTAssertGreaterThan(luminance(darkRep), 0.8); XCTAssertLessThan(luminance(rep), 0.2)
            }
            let url = try XCTUnwrap(NotificationLogo.file(logo))
            XCTAssertTrue(FileManager.default.fileExists(atPath: url.path))
            try? FileManager.default.removeItem(at: url)
        }
    }
}
