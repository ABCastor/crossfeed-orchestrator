// Renders Crossfeed's open menu offscreen, with no screen, pointer or focus involved:
// the very NSHostingView the app puts in its menu is drawn into a bitmap.
//
//   CrossfeedSnapshot --fixture glance.json --now <ISO time> --fonts Resources/Fonts \
//       --out menu.png [--appearance light|dark] [--theme system|light|dark] [--tab codex] [--side-by-side mockup.png] [--bare]
//       [--mode used|left] [--panel panel.json] [--confirm] [--middrag] [--settings [--settings-page 0|1|2|3] [--settings-tab ID]]
//       (pages: 0 General, 1 Tiles, 2 Tabs, 3 Menu bar; --icon crossfeed|provider|none)
//       [--crop-bottom POINTS] (keep only the bottom of the image)
//       [--footer] (with --bare: draw Open console, About and Quit in the panel) [--more-open] (the More list)
//       [--notification claude|codex] (a mock banner of the used-up notice the engine makes for that pool)
//       [--before-footer] (the pre-round-13 footer, approximated, beside the panel's own)
import AppKit
import CrossfeedCore
import CrossfeedUI
import SwiftUI

func argument(_ name: String) -> String? {
    guard let i = CommandLine.arguments.firstIndex(of: name), i + 1 < CommandLine.arguments.count else { return nil }
    return CommandLine.arguments[i + 1]
}

guard let fixture = argument("--fixture"), let out = argument("--out") else {
    FileHandle.standardError.write(Data("usage: CrossfeedSnapshot --fixture F --out PNG [--now ISO] [--fonts DIR] [--appearance light|dark] [--tab ID] [--side-by-side PNG]\n".utf8))
    exit(2)
}
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let fonts = URL(fileURLWithPath: argument("--fonts") ?? "Resources/Fonts")
CF.registerFonts(in: fonts)
let logos = argument("--logos").map { URL(fileURLWithPath: $0) }
    ?? fonts.deletingLastPathComponent().appendingPathComponent("ProviderLogos")
guard ProviderAssets.load(from: logos) == ProviderLogo.allCases.count else {
    FileHandle.standardError.write(Data("snapshot: bundled provider logos not found; set --logos DIR\n".utf8))
    exit(2)
}
let now = argument("--now").flatMap { ISO8601DateFormatter().date(from: $0) } ?? Date()
let dark = argument("--appearance") == "dark"
let appearance = NSAppearance(named: dark ? .darkAqua : .aqua)!

MainActor.assumeIsolated {
do {
    let glance = try Glance.decode(Data(contentsOf: URL(fileURLWithPath: fixture)))
    let presenter = Presenter(glance: glance, loadedAt: now, now: now,
                              resetClock: argument("--reset") == "clock", timeZone: TimeZone(identifier: argument("--zone") ?? "Europe/Rome") ?? .current)
    let scale: CGFloat = 2
    var prefs = BarPrefs()
    if let v = argument("--show") { prefs.show = v }
    if let v = argument("--window") { prefs.window = v }
    if let v = argument("--count").flatMap(BarPrefs.Count.init) { prefs.count = v }
    if let name = argument("--icon"), let v = BarPrefs.Icon(rawValue: name) ?? BarPrefs.Icon(file: name) { prefs.icon = v }
    if let v = argument("--text").flatMap(BarPrefs.Text.init) { prefs.text = v }
    if let v = argument("--extra").flatMap(BarPrefs.Extra.init) { prefs.extra = v }
    if let v = argument("--reset").flatMap(BarPrefs.Reset.init) { prefs.reset = v }
    let settings = CommandLine.arguments.contains("--settings")
    var panel = argument("--panel").map { PanelPrefsStore(url: URL(fileURLWithPath: $0)).load() } ?? PanelPrefs()
    if let mode = argument("--mode").flatMap(PanelPrefs.Show.init) { panel.show = mode }
    // The theme switch's state (its icon): system, light or dark. The render's own look is --appearance.
    if let theme = argument("--theme").flatMap(PanelPrefs.Appearance.init) { panel.appearance = theme }
    for id in (argument("--hide") ?? "").split(separator: ",").map(String.init) where panel.isTabVisible(id) { panel.toggleTab(id) }
    if let order = argument("--order") { panel.tabs = [PanelPrefs.fixedFirst] + order.split(separator: ",").map(String.init) + PanelPrefs.defaultTabs }
    let bare = CommandLine.arguments.contains("--bare")
    if let logosOut = argument("--logo-strips-out") {
        let image = Compose.logoStrips(scale: 2)
        guard let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
              let png = rep.representation(using: .png, properties: [:]) else { exit(1) }
        try png.write(to: URL(fileURLWithPath: logosOut))
        print(logosOut)
        exit(0)
    }
    if let stripsOut = argument("--strips-out") {
        // One row per look: the bar item alone, on a light and a dark bar.
        var looks: [(title: String, summary: BarSummary)] = []
        for (title, change) in [
            ("Tanks: just the percent", { (p: inout BarPrefs) in p.icon = .tanks; p.text = .number }),
            ("Tanks + provider, window, percent", { (p: inout BarPrefs) in p.icon = .tanks; p.text = .full }),
            ("Tanks + window, percent", { (p: inout BarPrefs) in p.icon = .tanks }),
            ("Logo + window, percent (default)", { (p: inout BarPrefs) in }),
            ("Logo + provider, window, percent", { (p: inout BarPrefs) in p.text = .full }),
            ("Logo + percent (compact)", { (p: inout BarPrefs) in p.icon = .logo; p.text = .number }),
            ("Tanks only", { (p: inout BarPrefs) in p.icon = .tanks; p.text = .none }),
            ("Text only, what is left", { (p: inout BarPrefs) in p.icon = .none; p.count = .left }),
            ("Add: reset", { (p: inout BarPrefs) in p.extra = .reset }),
            ("Add: reset, as a clock", { (p: inout BarPrefs) in p.extra = .reset; p.reset = .clock }),
            ("Add: pace", { (p: inout BarPrefs) in p.extra = .pace }),
            ("Add: cost today", { (p: inout BarPrefs) in p.extra = .cost }),
            ("Logo + percent + pace", { (p: inout BarPrefs) in p.icon = .logo; p.text = .number; p.extra = .pace }),
        ] as [(String, (inout BarPrefs) -> Void)] {
            var p = prefs
            change(&p)
            let source = p.reset == .clock ? Presenter(glance: glance, loadedAt: now, now: now, resetClock: true,
                                                       timeZone: TimeZone(identifier: argument("--zone") ?? "Europe/Rome") ?? .current) : presenter
            looks.append((title, source.barSummary(p)))
        }
        let image = Compose.strips(looks, scale: 2)
        guard let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
              let png = rep.representation(using: .png, properties: [:]) else { exit(1) }
        try png.write(to: URL(fileURLWithPath: stripsOut))
        print(stripsOut)
        exit(0)
    }
    let tabs = (argument("--tabs") ?? argument("--tab") ?? "").split(separator: ",").map(String.init)
    var panels: [(title: String, image: NSImage)] = []
    // One panel height for every tab, as the live menu uses (--no-fixed draws the old content-sized menu).
    let heights = PanelSizing.measure(presenter: presenter, prefs: prefs, panel: panel, cap: argument("--cap").flatMap { Double($0) }.map { CGFloat($0) } ?? 760)
    if CommandLine.arguments.contains("--heights") {
        print("panel \(Int(heights.panel)) settings \(Int(heights.settings)) tabs " + heights.perTab.sorted { $0.key < $1.key }.map { "\($0.key) \(Int($0.value))" }.joined(separator: " "))
    }
    for tab in tabs.isEmpty ? [""] : tabs {
        let state = MenuState(presenter: presenter, selected: tab.isEmpty ? nil : tab)
        state.prefs = prefs
        state.panel = panel
        state.settingsPage = argument("--settings-page").flatMap { Int($0) } ?? 0
        state.settingsTab = argument("--settings-tab") ?? tab
        if CommandLine.arguments.contains("--fixed") { state.panelHeight = heights.panel }
        state.showsSettings = settings
        state.addOpen = CommandLine.arguments.contains("--add-open")
        state.policyOpen = CommandLine.arguments.contains("--policy-open")
        let confirm = CommandLine.arguments.contains("--confirm")
        let drag = CommandLine.arguments.contains("--middrag")
        state.moreOpen = CommandLine.arguments.contains("--more-open")
        let footer = !bare || CommandLine.arguments.contains("--footer")
        let menu = Compose.menuImage(state: state, appearance: appearance, scale: scale, showsActions: footer) { state in
            if confirm, let key = presenter.providerPage(for: state.current, show: panel.show)?.resets.first(where: \.canUse)?.id {
                state.resetFlow = ResetFlow(key: key, phase: .confirm)
            }
            if drag { state.simulateDrag(tab: state.current, index: Int(argument("--drag-index") ?? "") ?? 0, dx: 0, dy: CGFloat(Double(argument("--drag-dy") ?? "") ?? 70)) }
        }
        if let pool = argument("--notification") {
            // Two readings through the real engine: the window was at 80%, now it is used up.
            let used = AlertEngine.windows(of: presenter).filter { $0.key.hasPrefix(pool + "|") && $0.used >= AlertEngine.usedUpAt }
            var before = used
            for index in before.indices { before[index].used = 80 }
            let first = AlertEngine.step(AlertState(), before, now: now, low: false, reset: false, policy: panel.limitPolicy).state
            let events = AlertEngine.step(first, used, now: now.addingTimeInterval(60), low: false, reset: false, policy: panel.limitPolicy).events
            var tanks = prefs
            tanks.icon = .tanks
            let icon = MenuBarIcon.image(for: presenter.barSummary(tanks))
            let image = Compose.notification(events, icon: icon, appearance: appearance, scale: scale)
            panels.append(("Notification (mock banner, the engine's own words), \(pool), \(panel.limitPolicy.mode.rawValue)", image))
            continue
        }
        if CommandLine.arguments.contains("--before-footer") {
            let before = Compose.beforeFooter(menu: Compose.menuImage(state: state, appearance: appearance, scale: scale, showsActions: false), appearance: appearance, scale: scale)
            panels.append(("Before (native rows, approximated)", before))
        }
        let name = state.current == Presenter.overviewID ? "Overview" : (presenter.tabs.first { $0.id == state.current }?.title ?? "menu")
        if bare {
            panels.append(("Build, \(name)", menu))
        } else {
            let screen = Compose.screen(menu: menu, summary: presenter.barSummary(prefs), appearance: appearance, scale: scale)
            panels.append((settings ? "Crossfeed, settings, page \(state.settingsPage)" : "Crossfeed, \(name) tab, fixture glance JSON", screen))
        }
    }
    var all: [(title: String, image: NSImage)] = []
    if let reference = argument("--side-by-side") {
        guard let other = NSImage(contentsOfFile: reference) else { throw GlanceError.malformed }
        all.append((argument("--reference-title") ?? "Mockup (B+ Tiles)", other))
    }
    all += panels
    var final = all.count == 1 ? all[0].image : Compose.row(all, scale: scale)
    if let keep = argument("--crop-bottom").flatMap({ Double($0) }).map({ CGFloat($0) }), keep > 0, keep < final.size.height {
        // Only the last `keep` points of the image, at the same scale (the bottom of a tall tab).
        let whole = final
        final = Compose.bitmap(points: NSSize(width: whole.size.width, height: keep), scale: scale) {
            whole.draw(in: NSRect(x: 0, y: 0, width: whole.size.width, height: whole.size.height))
        }
    }
    guard let tiff = final.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
          let png = rep.representation(using: .png, properties: [:]) else { exit(1) }
    try png.write(to: URL(fileURLWithPath: out))
    print(out)
} catch {
    FileHandle.standardError.write(Data("snapshot failed: \(error)\n".utf8))
    exit(1)
}
}
