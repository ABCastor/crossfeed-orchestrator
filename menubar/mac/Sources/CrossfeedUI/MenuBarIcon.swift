// Crossfeed menu bar icon: the mark's two tanks, filled to how much the two most pressed pools have used,
// joined by the pipe. Drawn per appearance so it follows the menu bar's light or dark ink; the left
// tank turns terracotta when that pool is in deficit. Shape idea after CodexBar's two-bar icon
// (IconRenderer.swift, MIT, Copyright (c) 2026 Peter Steinberger); the tanks are Crossfeed's mark.
import AppKit
import CrossfeedCore

public enum MenuBarIcon {
    public static let size = NSSize(width: 20, height: 16)
    /// How the provider logo is drawn in the bar. Colour marks (Claude, Gemini, Antigravity) keep their colour: at 15 pt they
    /// read well on a light and a dark bar, while the one-colour silhouette of Antigravity loses its shape. The marks that are
    /// one colour already (OpenAI, Copilot, OpenCode, OpenRouter) are templates the bar tints to its own ink.
    public static let monochromeLogos = false

    /// The icon the summary asks for: the two tanks, the focal provider's mark, or nothing.
    public static func image(for summary: BarSummary) -> NSImage? {
        switch summary.icon {
        case .none: return nil
        case .logo:
            if let logo = summary.logo, let mark = ProviderAssets.menuBarImage(logo, height: 15) {
                mark.accessibilityDescription = summary.tooltip
                return mark
            }
            return tanks(for: summary)
        case .tanks: return tanks(for: summary)
        }
    }

    public static func paint(_ summary: BarSummary, on button: NSStatusBarButton) {
        let icon = image(for: summary)
        let font = NSFont.monospacedDigitSystemFont(ofSize: 12, weight: .medium)
        // Lay out the monochrome mark and number together so they cannot end
        // up with different ink when the host changes the selection material.
        if icon?.isTemplate != false && !summary.text.isEmpty {
            let label = NSAttributedString(string: summary.text, attributes: [.font: font, .foregroundColor: NSColor.black])
            let textSize = label.size()
            let offset = icon.map { $0.size.width + 4 } ?? 0
            let size = NSSize(width: ceil(offset + textSize.width), height: ceil(max(icon?.size.height ?? 0, textSize.height)))
            let mask = NSImage(size: size, flipped: false) { rect in
                if let icon {
                    icon.draw(in: NSRect(x: 0, y: (rect.height - icon.size.height) / 2,
                                         width: icon.size.width, height: icon.size.height))
                }
                label.draw(at: NSPoint(x: offset, y: (rect.height - textSize.height) / 2))
                return true
            }
            // MenuBarAgent may draw even a template black over its dark
            // selected material. Own BOTH the ink and its immediate backing.
            let ink = NSImage(size: size, flipped: false) { area in
                mask.draw(in: area)
                (summary.deficit ? NSColor(srgbRed: 1, green: 0.70, blue: 0.50, alpha: 1) : .white).setFill()
                area.fill(using: .sourceIn)
                return true
            }
            let padded = NSSize(width: size.width + 8, height: size.height + 2)
            let result = NSImage(size: padded, flipped: false) { rect in
                NSColor(srgbRed: 0.13, green: 0.13, blue: 0.13, alpha: 1).setFill()
                NSBezierPath(roundedRect: rect, xRadius: 4, yRadius: 4).fill()
                ink.draw(in: NSRect(origin: NSPoint(x: 4, y: 1), size: size))
                return true
            }
            result.isTemplate = false
            result.accessibilityDescription = summary.tooltip
            button.title = ""
            button.imagePosition = .imageOnly
            button.image = result
            button.contentTintColor = nil
        } else {
            // Colour marks keep their colours. A normal title gets AppKit's
            // status-item ink; the panel's theme never supplies the bar's ink.
            button.image = icon
            button.font = font
            button.title = summary.text
            button.imagePosition = icon == nil ? .noImage : (summary.text.isEmpty ? .imageOnly : .imageLeft)
            button.contentTintColor = icon?.isTemplate == true && summary.deficit ? CF.humanNS : nil
            if summary.deficit && !summary.text.isEmpty {
                button.attributedTitle = NSAttributedString(string: summary.text, attributes: [.font: font, .foregroundColor: CF.humanNS])
            }
        }
    }

    static func tanks(for summary: BarSummary) -> NSImage {
        let image = NSImage(size: size, flipped: false) { rect in
            let ink = NSColor.labelColor
            let tank = { (x: CGFloat) in NSRect(x: x, y: 1.5, width: 6.5, height: 13) }
            let left = tank(1.5), right = tank(12)
            // The pipe between the tanks, low like the mark's.
            ink.withAlphaComponent(0.8).setStroke()
            let pipe = NSBezierPath()
            pipe.move(to: NSPoint(x: left.maxX, y: 5)); pipe.line(to: NSPoint(x: right.minX, y: 5))
            pipe.lineWidth = 1
            pipe.stroke()
            for (box, used, hot) in [(left, summary.left, summary.deficit), (right, summary.right, false)] {
                let path = NSBezierPath(roundedRect: box, xRadius: 2.2, yRadius: 2.2)
                if let used {
                    NSGraphicsContext.saveGraphicsState()
                    path.addClip()
                    let level = box.height * CGFloat(min(100, max(0, used)) / 100)
                    (hot ? CF.humanNS : ink).setFill()
                    NSRect(x: box.minX, y: box.minY, width: box.width, height: max(used > 0 ? 1.5 : 0, level)).fill()
                    NSGraphicsContext.restoreGraphicsState()
                }
                ink.setStroke()
                path.lineWidth = 1.1
                path.stroke()
            }
            return true
        }
        image.isTemplate = false
        image.accessibilityDescription = summary.tooltip
        return image
    }
}
