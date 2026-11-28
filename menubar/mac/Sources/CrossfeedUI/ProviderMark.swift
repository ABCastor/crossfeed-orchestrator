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
        images = Dictionary(uniqueKeysWithValues: ProviderLogo.allCases.compactMap { logo in
            guard let image = read(logo.rawValue) else { return nil }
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
