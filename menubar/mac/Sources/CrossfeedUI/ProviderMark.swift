import AppKit
import CrossfeedCore
import SwiftUI

public enum ProviderAssets {
    fileprivate static var images: [ProviderLogo: NSImage] = [:]
    /// Marks that have a variant for a dark surface (Crossfeed Chat's own mark): light is `images`, dark is here.
    fileprivate static var darkImages: [ProviderLogo: NSImage] = [:]
    /// The larger header marks (light, dark), for the tab header.
    fileprivate static var headerImages: [ProviderLogo: (light: NSImage, dark: NSImage)] = [:]

    /// The app and offscreen renderer use the same vetted asset directory. No network or fallback glyphs.
    @discardableResult
    public static func load(from directory: URL) -> Int {
        func read(_ name: String) -> NSImage? {
            NSImage(contentsOf: directory.appendingPathComponent(name + ".svg")).flatMap { $0.isValid ? $0 : nil }
        }
        // AppKit's small SVG raster drops the soft gradients in Antigravity's filtered mark.
        // Use the full-size transparent render of that same vector wherever the mark is drawn.
        let antigravity = NSImage(contentsOf: directory.appendingPathComponent("antigravity-color.png"))
        images = Dictionary(uniqueKeysWithValues: ProviderLogo.allCases.compactMap { logo in
            guard let image = (logo == .antigravity ? antigravity : nil) ?? read(logo.rawValue) else { return nil }
            switch logo {
            case .openai, .copilot, .opencode, .openrouter: image.isTemplate = true
            case .claude, .gemini, .antigravity, .chat: image.isTemplate = false
            }
            return (logo, image)
        })
        // Crossfeed Chat's mark is the product's own, in colour, drawn for a light and a dark surface.
        darkImages = [:]
        headerImages = [:]
        if let dark = read("chat-dark") { dark.isTemplate = false; darkImages[.chat] = dark }
        if let light = read("chat-header"), let dark = read("chat-header-dark") {
            light.isTemplate = false; dark.isTemplate = false
            headerImages[.chat] = (light, dark)
        }
        return images.count
    }

    /// The mark for a surface: the dark variant on a dark one when the logo has one.
    static func image(_ logo: ProviderLogo, dark: Bool) -> NSImage? {
        dark ? (darkImages[logo] ?? images[logo]) : images[logo]
    }

    /// The larger mark of a tab header, when the logo has one.
    static func headerImage(_ logo: ProviderLogo, dark: Bool) -> NSImage? {
        headerImages[logo].map { dark ? $0.dark : $0.light }
    }

    /// The mark for the menu bar. `monochrome` draws every logo from its silhouette as a template, so the bar tints it to its
    /// own ink (light or dark) and a deficit can turn it terracotta; otherwise one-colour marks are templates and colour marks
    /// keep their colour. A mark with a dark variant is drawn with the variant that suits the bar at the moment it is drawn.
    public static func menuBarImage(_ logo: ProviderLogo, height: CGFloat, monochrome: Bool = MenuBarIcon.monochromeLogos) -> NSImage? {
        guard let source = images[logo], let image = source.copy() as? NSImage else { return nil }
        let ratio = source.size.height > 0 ? source.size.width / source.size.height : 1
        let size = NSSize(width: (height * ratio).rounded(), height: height)
        if let dark = darkImages[logo], !monochrome {
            let light = source
            let adaptive = NSImage(size: size, flipped: false) { rect in
                let isDark = NSAppearance.currentDrawing().bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
                (isDark ? dark : light).draw(in: rect)
                return true
            }
            adaptive.isTemplate = false
            return adaptive
        }
        image.size = size
        image.isTemplate = monochrome || source.isTemplate
        return image
    }
}

struct ProviderMark: View {
    let logo: ProviderLogo
    var size: CGFloat = 16
    /// The tab header's larger mark, where the logo has one (Crossfeed Chat).
    var header = false
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let dark = scheme == .dark
        if header, let image = ProviderAssets.headerImage(logo, dark: dark) {
            let ratio = image.size.height > 0 ? image.size.width / image.size.height : 2
            Image(nsImage: image).renderingMode(.original)
                .resizable().scaledToFit().frame(width: size * ratio, height: size).accessibilityHidden(true)
        } else if let image = ProviderAssets.image(logo, dark: dark) {
            Image(nsImage: image).renderingMode(image.isTemplate ? .template : .original)
                .resizable().scaledToFit().frame(width: size, height: size)
                .foregroundStyle(CF.ink).accessibilityHidden(true)
        }
    }
}

/// The provider logo a notification carries beside its text: the bare mark on a transparent square, written as a PNG,
/// so the notification's own background shows through.
public enum NotificationLogo {
    /// PNG bytes of `logo`, `side` pixels square with a transparent background; one-colour marks take the ink that
    /// reads on a `dark` or light notification. Nil when the logo's asset is missing.
    public static func png(_ logo: ProviderLogo, dark: Bool = false, side: CGFloat = 256) -> Data? {
        guard let mark = ProviderAssets.image(logo, dark: dark), mark.size.width > 0, mark.size.height > 0,
              let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(side), pixelsHigh: Int(side), bitsPerSample: 8,
                                         samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                                         bytesPerRow: 0, bitsPerPixel: 0) else { return nil }
        NSGraphicsContext.saveGraphicsState()
        defer { NSGraphicsContext.restoreGraphicsState() }
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        NSColor.clear.set()
        NSRect(x: 0, y: 0, width: side, height: side).fill(using: .copy)
        let box = side * 0.84
        let scale = min(box / mark.size.width, box / mark.size.height)
        let size = NSSize(width: mark.size.width * scale, height: mark.size.height * scale)
        let rect = NSRect(x: (side - size.width) / 2, y: (side - size.height) / 2, width: size.width, height: size.height)
        if mark.isTemplate {
            // One-colour marks are templates: drawn in the ink that reads on the notification's background.
            let ink = dark ? NSColor(srgbRed: 0xEF / 255, green: 0xED / 255, blue: 0xE6 / 255, alpha: 1)
                           : NSColor(srgbRed: 0x14 / 255, green: 0x13 / 255, blue: 0x0F / 255, alpha: 1)
            let tinted = NSImage(size: size, flipped: false) { r in
                mark.draw(in: r)
                ink.set()
                r.fill(using: .sourceAtop)
                return true
            }
            tinted.draw(in: rect)
        } else {
            mark.draw(in: rect)
        }
        return rep.representation(using: .png, properties: [:])
    }

    /// A fresh file for one notification: the system moves an attachment's file into its own store when the notice is added.
    public static func file(_ logo: ProviderLogo, dark: Bool = false) -> URL? {
        guard let data = png(logo, dark: dark) else { return nil }
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("crossfeed-logo-\(UUID().uuidString).png")
        do { try data.write(to: url, options: .atomic) } catch { return nil }
        return url
    }
}
