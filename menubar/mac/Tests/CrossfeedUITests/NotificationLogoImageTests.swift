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
            // The mark is drawn: the centre region is not all paper.
            var inked = 0
            for x in stride(from: 64, to: 192, by: 4) { for y in stride(from: 64, to: 192, by: 4) {
                let c = rep.colorAt(x: x, y: y)!.usingColorSpace(.sRGB)!
                if abs(c.redComponent - 0xEF / 255) + abs(c.greenComponent - 0xED / 255) + abs(c.blueComponent - 0xE6 / 255) > 0.15 { inked += 1 }
            } }
            XCTAssertGreaterThan(inked, 20, "\(logo) left no mark")
            let url = try XCTUnwrap(NotificationLogo.file(logo))
            XCTAssertTrue(FileManager.default.fileExists(atPath: url.path))
            try? FileManager.default.removeItem(at: url)
        }
    }
}
