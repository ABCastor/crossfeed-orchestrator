// Crossfeed menu bar app for macOS. It reads fleetctl glance and saves operator spend changes through
// fleetctl level: no provider readers, cookies, tokens or network calls live in this process.
//
// The menu is CodexBar's structure (MIT, Copyright (c) 2026 Peter Steinberger): a status item whose
// NSMenu holds one hosted SwiftUI card (provider tiles, usage bars, pace marker) above native action rows.
import AppKit
import CrossfeedCore
import CrossfeedUI
import SwiftUI
import UserNotifications

struct Config {
    var python = "python3"
    var fleetctl = ""
    var overlay = ""
    var state = ""
    var fixture = ""
    var fonts = ""
    /// panel.json for this run. A fixture or self test run never touches the real one.
    var panel = ""
    var selftest = false
    var selftestTab: String?
    /// With -selftest: drive a real drag through the host view's mouse events and save frames here.
    var dragFrames: String?
    /// With -selftest: open the real NSMenu for this many seconds, writing its window number to <state>/menu-window,
    /// so the system chrome (its top and bottom edges) can be captured; no status item.
    var menuProbe: Double?
}

/// Accepts the LaunchAgent's Go-style flags (-python ...) and their double-dash forms.
func parse(_ args: [String]) -> Config {
    var c = Config()
    var i = 1
    while i < args.count {
        let name = args[i].drop(while: { $0 == "-" })
        let next = i + 1 < args.count ? args[i + 1] : ""
        switch name {
        case "python": c.python = next; i += 1
        case "fleetctl": c.fleetctl = next; i += 1
        case "overlay": c.overlay = next; i += 1
        case "state-dir": c.state = next; i += 1
        case "fixture": c.fixture = next; i += 1
        case "fonts": c.fonts = next; i += 1
        case "panel": c.panel = next; i += 1
        case "selftest": c.selftest = true
        case "tab": c.selftestTab = next; i += 1
        case "dragframes": c.dragFrames = next; i += 1
        case "menuprobe": c.menuProbe = Double(next); i += 1
        default: break
        }
        i += 1
    }
    return c
}

enum Reader {
    /// One fleetctl call off the main thread, output capped at 2 MB, schema 1 only. The stored reading takes 8 s at
    /// most; `refresh` lets fleetctl read the providers first (a stale snapshot is refreshed) and gets 60 s.
    static func load(_ c: Config, refresh: Bool = false) -> Result<Glance, Error> {
        if !c.fixture.isEmpty {
            return Result { try Glance.decode(Data(contentsOf: URL(fileURLWithPath: c.fixture))) }
        }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: c.python.hasPrefix("/") ? c.python : "/usr/bin/env")
        var args = c.python.hasPrefix("/") ? [] : [c.python]
        args.append(c.fleetctl)
        if !c.overlay.isEmpty { args += ["--overlay", c.overlay] }
        if !c.state.isEmpty { args += ["--state-dir", c.state] }
        args += ["glance", "--json"] + (refresh ? [] : ["--no-refresh"])
        process.arguments = args
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = FileHandle.nullDevice
        do { try process.run() } catch { return .failure(error) }
        let watchdog = DispatchWorkItem { if process.isRunning { process.terminate() } }
        DispatchQueue.global().asyncAfter(deadline: .now() + (refresh ? 60 : 8), execute: watchdog)
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        watchdog.cancel()
        guard process.terminationStatus == 0, data.count <= 2 << 20 else { return .failure(GlanceError.malformed) }
        return Result { try Glance.decode(data) }
    }
}

enum ResetRunner {
    /// `fleetctl use-reset <pool> --key KEY --yes --json`, 30 s at most, one try. Its JSON is read; nothing else is shown.
    static func run(_ c: Config, key: String) -> ResetOutcome {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: c.python.hasPrefix("/") ? c.python : "/usr/bin/env")
        var args = c.python.hasPrefix("/") ? [] : [c.python]
        args.append(c.fleetctl)
        if !c.overlay.isEmpty { args += ["--overlay", c.overlay] }
        if !c.state.isEmpty { args += ["--state-dir", c.state] }
        args += ["use-reset", ResetRunnerPool.of(key: key), "--key", key, "--yes", "--json"]
        process.arguments = args
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = FileHandle.nullDevice
        do { try process.run() } catch { return .failed("Could not start") }
        var timedOut = false
        let watchdog = DispatchWorkItem { if process.isRunning { timedOut = true; process.terminate() } }
        DispatchQueue.global().asyncAfter(deadline: .now() + 30, execute: watchdog)
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        watchdog.cancel()
        if timedOut { return .failed("No answer") }
        return ResetOutcome.parse(data.prefix(1 << 16), exitCode: process.terminationStatus)
    }
}

/// Route pointer tracking for the hosted tiles and dial; SwiftUI buttons still handle keyboard and accessibility.
final class MenuHostingView: NSHostingView<CrossfeedMenuView> {
    let model: MenuState

    init(model: MenuState) {
        self.model = model
        super.init(rootView: CrossfeedMenuView(state: model, showsActions: true))
    }

    @available(*, unavailable) required init(rootView: CrossfeedMenuView) { fatalError() }
    @available(*, unavailable) required init?(coder: NSCoder) { fatalError() }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    /// NSMenu keeps a few points of its own material above and below its one item, which showed as a lighter band at the
    /// top and bottom edges (8 Dec 2026). The menu's backdrop is painted with the panel's own colour, edge to edge.
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        paintMenuBackdrop()
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        paintMenuBackdrop()
    }

    func paintMenuBackdrop() {
        guard let root = window?.contentView else { return }
        var colour: CGColor = CF.sunkNS.cgColor
        effectiveAppearance.performAsCurrentDrawingAppearance { colour = CF.sunkNS.cgColor }
        let backdrop = root.subviews.first { $0 is MenuBackdropView } as? MenuBackdropView ?? {
            let view = MenuBackdropView(frame: root.bounds)
            view.autoresizingMask = [.width, .height]
            root.addSubview(view, positioned: .below, relativeTo: nil)
            return view
        }()
        backdrop.frame = root.bounds
        backdrop.layer?.backgroundColor = colour
        backdrop.layer?.cornerRadius = MenuBackdropView.cornerRadius(of: root)
    }

    private func menuPoint(_ local: CGPoint) -> CGPoint {
        CGPoint(x: local.x, y: isFlipped ? local.y : bounds.height - local.y)
    }

    override func hitTest(_ point: NSPoint) -> NSView? {
        if model.ownsPointer(at: menuPoint(convert(point, from: superview))) { return self }
        return super.hitTest(point)
    }

    override func mouseDown(with event: NSEvent) {
        let point = menuPoint(convert(event.locationInWindow, from: nil))
        if model.ownsPointer(at: point) {
            model.beginPointer(at: point)
        } else {
            super.mouseDown(with: event)
        }
    }

    override func mouseDragged(with event: NSEvent) {
        model.movePointer(to: menuPoint(convert(event.locationInWindow, from: nil)))
    }

    override func mouseUp(with event: NSEvent) {
        if !model.endPointer(at: menuPoint(convert(event.locationInWindow, from: nil))) {
            super.mouseUp(with: event)
        }
    }

    override func scrollWheel(with event: NSEvent) {
        if MenuScrolling.forwardScroll(event, in: self, at: event.locationInWindow) {
            return
        }
        super.scrollWheel(with: event)
    }
}

/// The panel colour under the whole menu window, below the hosted panel; clipped to the menu's own rounded corners.
final class MenuBackdropView: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.masksToBounds = true
        layer?.cornerCurve = .continuous
    }

    @available(*, unavailable) required init?(coder: NSCoder) { fatalError() }

    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    /// The radius the system gives the menu: its own layer's, else the effect view's, else the window's.
    static func cornerRadius(of root: NSView) -> CGFloat {
        var views: [NSView] = [root] + root.subviews
        if let frame = root.superview { views.append(frame) }
        let radius = views.compactMap { $0.layer?.cornerRadius }.filter { $0 > 0 }.max()
        return radius ?? 10
    }
}

final class App: NSObject, NSApplicationDelegate, NSMenuDelegate, UNUserNotificationCenterDelegate {
    let config: Config
    let state = MenuState()
    let menu = NSMenu()
    var item: NSStatusItem?
    var glance: Glance?
    var loadedAt = Date()
    var loading = false
    var revision = 0
    let io = DispatchQueue(label: "crossfeed.fleetctl", qos: .utility)
    var timers: [Timer] = []
    /// panel.json: the one place tab order, hidden tabs, tile order and Used/Left live.
    let panelStore: PanelPrefsStore
    var escapeMonitor: Any?
    /// The menu bar choices. A self test writes to a throwaway domain, never to the operator's preferences.
    let barStore: BarPrefsStore
    let console: ConsoleSession
    let alertStore: AlertStore
    var alertState: AlertState
    var gate = PaintGate()
    var repaintScheduled = false
    /// The one panel height of the next menu: tallest tab or settings, held to the screen. It changes only while the menu is closed.
    var panelHeight: CGFloat?
    /// True when a reading or preference changed something that can move the panel height.
    var heightStale = true

    init(config: Config) {
        self.config = config
        self.console = ConsoleSession(config: config)
        let isolated = config.selftest || !config.fixture.isEmpty
        self.panelStore = PanelPrefsStore(url: !config.panel.isEmpty ? URL(fileURLWithPath: config.panel)
            : (isolated ? FileManager.default.temporaryDirectory.appendingPathComponent("crossfeed-panel-\(UUID().uuidString).json")
                        : PanelPrefsStore.defaultURL()))
        self.barStore = BarPrefsStore(defaults: config.selftest
            ? (UserDefaults(suiteName: "org.crossfeed.selftest.bar." + UUID().uuidString) ?? .standard) : .standard)
        self.alertStore = AlertStore(defaults: .standard)
        self.alertState = config.selftest ? AlertState() : alertStore.load()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        state.onSelect = { [weak self] id in self?.select(id) }
        state.prefs = barStore.load()
        if !config.selftest && config.fixture.isEmpty {
            PanelMigration.run(store: panelStore, defaults: .standard)
            PanelMigration.moveRefresh(store: panelStore, defaults: .standard)
        }
        state.panel = panelStore.load()
        panelStamp = stamp()
        applyPanelChoices()
        state.onPanelChange = { [weak self] prefs in
            self?.panelStore.save(prefs)
            self?.panelStamp = self?.stamp()
        }
        state.onBlockDragActive = { [weak self] active in self?.listenForEscape(active) }
        state.onControl = { [weak self] control in self?.handle(control) }
        state.canEditPolicy = config.fixture.isEmpty || config.selftest
        state.onPolicyChange = { [weak self] change in self?.changePolicy(change) }
        state.onReorder = { [weak self] source, target in self?.reorder(source, onto: target) }
        state.onOpenConsole = { [weak self] in self?.openConsole() }
        state.onReload = { [weak self] in self?.reload(refresh: true) }
        state.onAbout = { [weak self] in self?.about() }
        state.onQuit = { NSApp.terminate(nil) }
        console.onFailure = { [weak self] failure in
            guard let self, self.state.actionFailure != failure else { return }
            self.state.actionFailure = failure
            self.remeasureHeights()
            self.syncMenu()
        }
        state.failure = "Reading quotas…"
        if config.selftest, let tab = config.selftestTab { state.selected = tab }
        applyAppearance()
        menu.delegate = self
        menu.autoenablesItems = false
        if !config.selftest && Bundle.main.bundleIdentifier != nil {
            UNUserNotificationCenter.current().delegate = self
            let use = UNNotificationAction(identifier: "use", title: "Use", options: [.foreground])
            let credits = UNNotificationAction(identifier: "credits", title: "Open", options: [.foreground])
            UNUserNotificationCenter.current().setNotificationCategories([
                UNNotificationCategory(identifier: Self.useCategory, actions: [use], intentIdentifiers: []),
                UNNotificationCategory(identifier: Self.creditsCategory, actions: [credits], intentIdentifiers: []),
                UNNotificationCategory(identifier: Self.bothCategory, actions: [use, credits], intentIdentifiers: [])])
        }
        rebuildMenu()
        if config.selftest, let seconds = config.menuProbe { probeMenu(seconds); return }
        if config.selftest { selftest(); return }
        let status = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        // A stable name lets macOS (and bar managers) remember where the operator put the item across restarts.
        status.autosaveName = "org.crossfeed.tray"
        status.menu = menu
        item = status
        paintStatusItem()
        reload(refresh: true)
        scheduleReload()
        timers.append(Timer.scheduledTimer(withTimeInterval: 20, repeats: true) { [weak self] _ in self?.tick() })
        // A display change, a new Space or waking from sleep can leave the item blank or off screen:
        // put it back, then paint it again.
        let center = NotificationCenter.default, workspace = NSWorkspace.shared.notificationCenter
        center.addObserver(self, selector: #selector(restoreStatusItem), name: NSApplication.didChangeScreenParametersNotification, object: nil)
        workspace.addObserver(self, selector: #selector(restoreStatusItem), name: NSWorkspace.activeSpaceDidChangeNotification, object: nil)
        workspace.addObserver(self, selector: #selector(restoreStatusItem), name: NSWorkspace.didWakeNotification, object: nil)
    }

    var reloadTimer: Timer?
    /// A reset was just used: the row says so while the menu is open, and the next reading is taken when it closes.
    var readAgainOnClose = false
    /// A notification asked for this tab: the next opening shows it instead of the saved start tab.
    var forcedTab: String?
    var quitMonitor: Any?
    var scrollMonitor: Any?

    /// While a directly metered plan is full, check for an early provider reset.
    /// Off still means off. The reader applies its own failure backoff.
    func scheduleReload() {
        let minutes = state.panel.refreshEveryMinutes
        let now = Date()
        let waiting = glance?.pools.contains { $0.needsResetCheck(at: now) } ?? false
        let seconds = TimeInterval(minutes > 0 && waiting ? min(30, minutes * 60) : minutes * 60)
        if let timer = reloadTimer, timer.timeInterval == seconds { return }
        reloadTimer?.invalidate()
        reloadTimer = nil
        guard seconds > 0 else { return }
        let timer = Timer(timeInterval: seconds, repeats: true) { [weak self] _ in self?.reload(refresh: true) }
        reloadTimer = timer
        // Exercise the real interval and off switch in fixtures, but never arm a fixture's timer.
        if !config.selftest && config.fixture.isEmpty { RunLoop.main.add(timer, forMode: .common) }
    }

    // MARK: panel.json choices the app acts on

    /// The file's modification time and size: the web panel and the Linux tray write the same file.
    var panelStamp: String?

    func stamp() -> String? {
        guard let attrs = try? FileManager.default.attributesOfItem(atPath: panelStore.url.path) else { return nil }
        return "\(attrs[.modificationDate] as? Date ?? .distantPast)#\(attrs[.size] as? Int ?? 0)"
    }

    /// Takes in what another writer saved while the menu was closed.
    func reloadPanelIfChanged() {
        guard stamp() != panelStamp, !state.isCarryingBlock else { return }
        panelStamp = stamp()
        state.panel = panelStore.load()
        applyPanelChoices()
        scheduleReload()
        heightStale = true
        remeasureHeights()
    }

    /// The choices that are not a view of their own: the bar icon, the look, the timer.
    func applyPanelChoices() {
        if let icon = state.panel.menubarIcon.flatMap(BarPrefs.Icon.init(file:)), icon != state.prefs.icon {
            state.prefs.icon = icon
            barStore.save(state.prefs)
            gate.forget()
            paintStatusItem(live: menuIsOpen)
        }
        applyAppearance()
    }

    /// System follows the Mac; Light and Dark pin the menu, its Settings and the native rows under it.
    func applyAppearance() {
        let look: NSAppearance? = {
            switch state.panel.appearance {
            case .system: return nil
            case .light: return NSAppearance(named: .aqua)
            case .dark: return NSAppearance(named: .darkAqua)
            }
        }()
        menu.appearance = look
        host?.appearance = look
    }

    /// The tab the menu opens on: Last used, or the one the operator named; Overview when that tab is hidden or gone.
    func applyStartTab() {
        let shown = state.shownTabs.map(\.id)
        guard shown.count > 1 else { return }
        state.selected = state.panel.startTab(shown: shown)
    }

    @objc func restoreStatusItem() {
        guard let status = item else { return }
        status.isVisible = true
        status.length = NSStatusItem.variableLength
        gate.forget()
        paintStatusItem()
    }

    // MARK: Controls

    func handle(_ control: MenuControl) {
        var prefs = state.prefs
        switch control {
        case .refresh: reload(refresh: true); return
        case .at(_, let target): handle(target.control); return
        case .appearance(let look): state.updatePanel { $0.appearance = look }; applyAppearance(); return
        case .themeCycle: state.updatePanel { $0.appearance = $0.appearance.next }; applyAppearance(); return
        case .limitMode(let mode):
            state.updatePanel { $0.limitPolicy.mode = mode }
            if mode != .quiet { askForNotifications(control) }
            return
        case .limitHours(let hours): state.updatePanel { $0.limitPolicy = PanelPrefs.LimitPolicy(mode: $0.limitPolicy.mode, minHours: hours) }; return
        case .openOn(let id): state.updatePanel { $0.openOn = id }; return
        case .refreshOnOpen: state.updatePanel { $0.refreshOnOpen.toggle() }; return
        case .refreshEvery(let minutes): state.updatePanel { $0.refreshEveryMinutes = minutes }; scheduleReload(); return
        case .budget(let pool, let usd):
            state.updatePanel { if let usd { $0.budgets[pool] = usd } else { $0.budgets.removeValue(forKey: pool) } }
            relayout(); return
        case .chartMetric(let tab, let tile, let metric): state.updatePanel { $0.setOption(tab, tile) { $0.metric = metric } }; relayout(); return
        case .chartRange(let tab, let tile, let days): state.updatePanel { $0.setOption(tab, tile) { $0.days = days } }; relayout(); return
        case .openTab(let id): select(id); return
        case .usage(let pool): menu.cancelTracking(); console.open(.usage(pool: pool)); return
        case .console: menu.cancelTracking(); console.open(.providers); return
        case .addProvider: menu.cancelTracking(); console.open(.addProvider); return
        case .about: menu.cancelTracking(); console.open(.about); return
        case .quit: NSApp.terminate(nil); return
        case .openURL(let url):
            guard url.scheme == "https" else { return }
            menu.cancelTracking()
            NSWorkspace.shared.open(url)
            return
        case .settingsPage(let page): withAnimation(MenuState.animation) { state.settingsPage = page; state.addOpen = false }; return
        case .placeTab(let id, let place): placeTab(id, place); return
        case .moveTab(let id, let step): moveTab(id, by: step); return
        case .panelShow(let show): state.updatePanel { $0.show = show }; relayout(); return
        case .settingsTab(let id): state.settingsTab = id; state.addOpen = false; return
        case .toggleTile(let tab, let id):
            let on = state.panel.listed(tab, builtIns: PanelPrefs.defaultTiles(for: tab)).on.contains(id)
            state.updatePanel { $0.setTile(tab, id, on: !on) }
            relayout(); return
        case .moveTile(let tab, let id, let step):
            state.updatePanel { prefs in
                var ids = prefs.listed(tab, builtIns: PanelPrefs.defaultTiles(for: tab)).on
                guard let from = ids.firstIndex(of: id), ids.indices.contains(from + step) else { return }
                ids.swapAt(from, from + step)
                prefs.setTileOrder(tab, shown: ids)
            }
            return
        case .addOpen: state.addOpen.toggle(); relayout(); return
        case .addTile(let tab, let id):
            state.updatePanel { $0.setTile(tab, id, on: true) }
            state.addOpen = false
            relayout(); return
        case .policyOpen: state.policyOpen.toggle(); relayout(); return
        case .resetAsk(let key): state.resetFlow = ResetFlow(key: key, phase: .confirm); return
        case .resetCancel: state.resetFlow = nil; return
        case .resetUse(let key): useReset(key); return
        case .settings, .back:
            // Same panel height on both panes, so the menu does not move.
            withAnimation(MenuState.animation) { state.showsSettings = control == .settings; state.settingsPage = 0; state.addOpen = false }
            return
        case .reset:
            barStore.reset(); prefs = BarPrefs()
            state.updatePanel { $0.menubarIcon = nil }
        case .show(let id): prefs.show = id
        case .window(let name): prefs.window = name
        case .count(let count): prefs.count = count
        case .icon(let icon): prefs.icon = icon; state.updatePanel { $0.menubarIcon = icon.fileValue }
        case .text(let text): prefs.text = text
        case .extra(let extra): prefs.extra = extra
        case .resets(let reset): prefs.reset = reset
        case .notifyLow: prefs.notifyLow.toggle()
        case .notifyReset: prefs.notifyReset.toggle()
        }
        if (control == .notifyLow && prefs.notifyLow) || (control == .notifyReset && prefs.notifyReset) { askForNotifications(control) }
        guard prefs != state.prefs else { return }
        state.prefs = prefs
        barStore.save(prefs)
        paintStatusItem(live: true)
        heightStale = true
        remeasureHeights()
        syncMenu()
    }

    // MARK: Notifications

    /// Permission is asked when the operator turns a notification on (or picks Notify or Auto), and once when the first notice has
    /// something to say. If it is refused the toggle goes back off.
    func askForNotifications(_ control: MenuControl) {
        guard !config.selftest, Bundle.main.bundleIdentifier != nil else { return }
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { [weak self] granted, _ in
            guard !granted else { return }
            DispatchQueue.main.async {
                guard let self else { return }
                var prefs = self.state.prefs
                if control == .notifyLow { prefs.notifyLow = false } else if control == .notifyReset { prefs.notifyReset = false }
                self.state.prefs = prefs
                self.barStore.save(prefs)
                self.state.actionFailure = "Notifications are off for Crossfeed in System Settings"
                self.remeasureHeights()
            }
        }
    }

    /// One new reading in: what to tell, once. Memory moves on even when nothing is told (Quiet, or both switches off).
    func evaluateAlerts(_ presenter: Presenter) {
        guard config.fixture.isEmpty, !config.selftest else { return }
        reloadPanelIfChanged() // the web panel may have changed the policy since the menu last opened
        let policy = state.panel.limitPolicy
        let windows = AlertEngine.step(alertState, AlertEngine.windows(of: presenter), now: presenter.now,
                                       low: state.prefs.notifyLow, reset: state.prefs.notifyReset, policy: policy)
        let notices = AlertEngine.notices(windows.state, presenter.glance.notices, policy: policy, now: presenter.now)
        alertState = notices.state
        alertStore.save(notices.state)
        deliver(AlertEngine.withoutRepeatedResets(windows.events, notices: presenter.glance.notices, policy: policy) + notices.events)
    }

    /// Posts notices. The first one asks for permission if the system has not been asked yet; a refusal drops them quietly.
    func deliver(_ events: [AlertEvent]) {
        guard !events.isEmpty, Bundle.main.bundleIdentifier != nil else { return }
        let center = UNUserNotificationCenter.current()
        func post() {
            for event in events {
                let content = Self.notificationContent(event)
                center.add(UNNotificationRequest(identifier: event.id, content: content, trigger: nil))
            }
        }
        center.getNotificationSettings { settings in
            switch settings.authorizationStatus {
            case .authorized, .provisional, .ephemeral: post()
            case .notDetermined: center.requestAuthorization(options: [.alert, .sound]) { granted, _ in if granted { post() } }
            default: break
            }
        }
    }

    static func notificationContent(_ event: AlertEvent) -> UNMutableNotificationContent {
        let content = UNMutableNotificationContent()
        content.sound = .default
        content.title = "Crossfeed"
        content.subtitle = event.bannerTitle
        content.body = event.bannerBody
        // A notice about one provider carries its logo; Crossfeed's own notices show only the app's mark.
        if let logo = event.logo,
           let url = NotificationLogo.file(logo, dark: NSApp.effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua),
           let attachment = try? UNNotificationAttachment(identifier: "logo", url: url, options: nil) {
            content.attachments = [attachment]
        }
        // "Use" opens the confirm on the provider's reset; the credits action opens the provider's tab. The reset still asks first.
        if event.offersUse || event.offersCredits {
            content.categoryIdentifier = event.offersUse && event.offersCredits ? Self.bothCategory
                : (event.offersUse ? Self.useCategory : Self.creditsCategory)
            content.userInfo = ["tab": event.tab ?? ""]
        } else if event.kind == .apiSpend {
            content.userInfo = ["tab": event.tab ?? "", "metered_api": true]
        }
        return content
    }

    static let useCategory = "crossfeed.reset-held"
    static let creditsCategory = "crossfeed.credits"
    static let bothCategory = "crossfeed.reset-and-credits"

    /// "Use" opens the menu on that provider's tab with the confirm up (Use still asks and runs there); the credits action, or a
    /// click on the notice, opens the tab.
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        defer { completionHandler() }
        let content = response.notification.request.content
        let metered = content.userInfo["metered_api"] as? Bool == true
        guard metered || [Self.useCategory, Self.creditsCategory, Self.bothCategory].contains(content.categoryIdentifier) else { return }
        let tab = (content.userInfo["tab"] as? String) ?? ""
        let wantsUse = !metered && response.actionIdentifier == "use"
        if metered && !state.panel.isTabVisible(tab) { handle(.usage(tab)) }
        else { openMenu(on: tab, confirmReset: wantsUse) }
    }

    /// Opens the menu on a tab, as a click on the item would; with `confirmReset` the first usable reset is asked about.
    func openMenu(on tab: String, confirmReset: Bool) {
        if !tab.isEmpty { state.choose(tab); forcedTab = tab }
        state.showsSettings = false
        if confirmReset, let key = state.live?.providerPage(for: state.current, show: state.panel.show)?.resets.first(where: \.canUse)?.id {
            state.resetFlow = ResetFlow(key: key, phase: .confirm)
        }
        item?.button?.performClick(nil)
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .sound])
    }

    // MARK: Data

    /// Reads in the background and updates the menu in place; opening the menu never waits for it. With `refresh` the
    /// stored reading is shown first, then fleetctl reads the providers and the fresh numbers replace it.
    func reload(refresh: Bool = false) {
        guard !loading, state.edits.pending == nil else { return }
        loading = true
        if menuIsOpen { state.isReloading = true }
        let c = config, readingRevision = revision
        func publish(_ result: Result<Glance, Error>, last: Bool) {
            RunLoop.main.perform(inModes: [.common, .eventTracking]) { [weak self] in
                guard let self else { return }
                if last { self.loading = false; self.state.isReloading = false }
                if self.revision == readingRevision { self.acceptReading(result); self.tick() }
            }
        }
        io.async {
            let fixture = !c.fixture.isEmpty
            if refresh && !fixture {
                let stored = Reader.load(c)
                if case .success = stored { publish(stored, last: false) }
                publish(Reader.load(c, refresh: true), last: true)
            } else {
                publish(Reader.load(c), last: true)
            }
        }
    }

    func changePolicy(_ change: PolicyChange) {
        guard config.fixture.isEmpty, !config.selftest,
              let level = glance?.policyLevel(for: change.pool),
              state.edits.begin(change, current: SpendLevel(rawValue: level), mixed: level == "mixed") else { return }
        revision += 1 // do not paint a pre-write poll over this transaction
        let c = config
        let command = PolicyCommand(python: c.python, fleetctl: c.fleetctl, overlay: c.overlay, stateDir: c.state)
        io.async { [weak self] in
            let result = command.save(change)
            let refreshed: Glance? = (try? result.get()) != nil ? try? Reader.load(c).get() : nil
            // NSMenu has its own tracking run loop; publish the result while the menu is still open.
            RunLoop.main.perform(inModes: [.common, .eventTracking]) {
                guard let self else { return }
                if let refreshed {
                    self.acceptReading(.success(refreshed))
                } else if case .success = result {
                    self.glance?.applyConfirmed(change)
                }
                self.state.edits.finish(result, readingAvailable: refreshed != nil)
                self.tick()
            }
        }
    }

    func acceptReading(_ result: Result<Glance, Error>) {
        switch result {
        case .success(let data):
            glance = data
            heightStale = true
            scheduleReload()
            loadedAt = Date()
            state.failure = nil
            let presenter = Presenter(glance: data, loadedAt: loadedAt, now: loadedAt, resetClock: state.prefs.reset == .clock)
            evaluateAlerts(presenter)
        case .failure:
            // Keep showing the last reading: its age grows in the header instead of vanishing.
            if glance == nil { state.failure = "Quotas unavailable" }
        }
    }

    /// Rebuilds the presenter against the clock so countdowns and ages move without a new reading.
    func tick() {
        reloadPanelIfChanged()
        let first = state.presenter == nil
        if let glance {
            let presenter = Presenter(glance: glance, loadedAt: loadedAt, now: Date(), resetClock: state.prefs.reset == .clock)
            state.presenter = presenter
        } else {
            state.presenter = nil
        }
        if first && state.presenter != nil && !config.selftest { applyStartTab() }
        scheduleReload() // a known deadline can approach between reads
        paintStatusItem()
        if panelHeight == nil || (heightStale && !menuIsOpen) { remeasureHeights() }
        syncMenu()
    }

    /// The tallest tab (or the settings pane), held to the screen. Measured from the reading, never while a menu is
    /// tracking: the height is applied when the menu is next built, so the panel never moves under the pointer.
    func remeasureHeights() {
        guard let presenter = state.presenter else { panelHeight = nil; heightStale = true; return }
        if menuIsOpen, panelHeight != nil { heightStale = true; return }
        let screen = item?.button?.window?.screen ?? NSScreen.main
        // Room for the menu bar, the footer's three rows and a margin.
        let cap = max(360, (screen?.visibleFrame.height ?? 800) - 150)
        let measured = MainActor.assumeIsolated {
            PanelSizing.measure(presenter: presenter, prefs: state.prefs, panel: state.panel, failure: nil, cap: cap)
        }
        heightStale = false
        panelHeight = measured.panel
    }

    /// Rebuilds the menu only when its height should change, and never under an open menu that already has one.
    func syncMenu() {
        if menuIsOpen && host != nil && state.panelHeight != nil { return }
        if host == nil || (panelHeight ?? 0) != (state.panelHeight ?? 0) { rebuildMenu() }
    }

    func select(_ id: String) {
        state.choose(id)
        // "Show: Last opened" follows the provider tab opened last; Overview, More and Other are not providers.
        let tab = state.selected ?? id
        guard ![Presenter.overviewID, PanelPrefs.moreID, "other"].contains(tab),
              state.presenter?.tabs.contains(where: { $0.id == tab }) == true, state.prefs.lastProvider != tab else { return }
        state.prefs.lastProvider = tab
        barStore.save(state.prefs)
        if state.prefs.show == BarPrefs.lastOpened { paintStatusItem() }
    }

    /// A tab Shown, In More or Off (Settings, Tabs). Overview is not a provider and stays first.
    func placeTab(_ id: String, _ place: PanelPrefs.Placement) {
        guard id != Presenter.overviewID, id != PanelPrefs.moreID else { return }
        state.updatePanel { $0.setPlacement(id, place) }
        relayout()
    }

    /// One place up or down within the tab's own group: the strip's order, or More's.
    func moveTab(_ id: String, by step: Int) {
        guard !id.isEmpty, step != 0, let ids = state.presenter?.tabs.map(\.id) else { return }
        let panel = state.panel
        let group = panel.placement(of: id) == .more ? panel.moreOrdered(ids)
            : panel.orderedTabs(ids).filter { panel.placement(of: $0) == .shown }
        guard let from = group.firstIndex(of: id), group.indices.contains(from + step) else { return }
        reorder(id, onto: group[from + step])
    }

    /// The height may change when tiles come and go; it is applied when the menu is next built.
    func relayout() {
        remeasureHeights()
        syncMenu()
    }

    /// Runs `fleetctl use-reset <pool> --key KEY --yes --json`: once, no retry, and says what it printed in a few words.
    func useReset(_ key: String) {
        guard state.resetFlow?.key == key, state.resetFlow?.phase == .confirm else { return }
        state.resetFlow = ResetFlow(key: key, phase: .running)
        // A fixture is not an account: nothing is sent, unless the self test is given its own stand-in for fleetctl.
        guard (config.fixture.isEmpty && !config.selftest) || (config.selftest && config.fleetctl.hasPrefix("/")) else {
            state.resetFlow = ResetFlow(key: key, phase: .failed("Fixture: nothing sent"))
            return
        }
        let c = config
        io.async { [weak self] in
            let outcome = ResetRunner.run(c, key: key)
            RunLoop.main.perform(inModes: [.common, .eventTracking]) {
                guard let self, self.state.resetFlow?.key == key else { return }
                switch outcome {
                case .used(let left):
                    self.state.resetFlow = ResetFlow(key: key, phase: .done(left))
                    if self.menuIsOpen { self.readAgainOnClose = true } else { self.reload(refresh: true) }
                case .failed(let why): self.state.resetFlow = ResetFlow(key: key, phase: .failed(why))
                }
            }
        }
    }

    /// Escape while a block is carried puts it back and writes nothing. A local monitor sees the key during menu
    /// tracking; it is installed only for the length of a drag.
    func listenForEscape(_ on: Bool) {
        if on, escapeMonitor == nil {
            escapeMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
                guard event.keyCode == 53, let self, self.state.isCarryingBlock else { return event }
                self.state.cancelBlockDrag()
                return nil
            }
        } else if !on, let monitor = escapeMonitor {
            NSEvent.removeMonitor(monitor)
            escapeMonitor = nil
        }
    }

    func reorder(_ source: String, onto target: String) {
        guard let ids = state.presenter?.tabs.map(\.id) else { return }
        state.updatePanel { $0.drop(source, onto: target, among: ids) }
        relayout()
    }

    // MARK: Status item and menu

    func paintStatusItem(live: Bool = false) {
        guard let button = item?.button else { return }
        let summary = state.presenter?.barSummary(state.prefs)
            ?? BarSummary(text: "", left: nil, right: nil, deficit: false, tooltip: "Crossfeed · reading quotas")
        // Background polls never repaint while the menu is open or a click is landing (it can swallow the click).
        // An explicit bar-setting change repaints at once so the operator sees it live in the menu bar.
        let busy = menuIsOpen || NSEvent.pressedMouseButtons != 0
        guard gate.shouldPaint(summary, busy: busy, live: live) else {
            if busy && summary != gate.painted && !repaintScheduled {
                repaintScheduled = true
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak self] in
                    self?.repaintScheduled = false
                    self?.paintStatusItem()
                }
            }
            return
        }
        MenuBarIcon.paint(summary, on: button)
        if live {
            button.needsDisplay = true
            button.window?.displayIfNeeded()
        }
        // No hover tooltip: a tooltip window can outlive the item's repaint and stay on screen after the menu closes.
        // The sentence stays available to VoiceOver.
        button.toolTip = nil
        button.setAccessibilityLabel(summary.tooltip.replacingOccurrences(of: "\n", with: ". "))
        button.setAccessibilityRoleDescription("Crossfeed quota")
    }

    var menuIsOpen = false
    var host: MenuHostingView?

    func menuWillOpen(_ menu: NSMenu) {
        menuIsOpen = true
        reloadPanelIfChanged()
        if let forced = forcedTab { state.selected = forced; forcedTab = nil } else { applyStartTab() }
        listenForQuit(true)
        listenForScroll(true)
        // The cached reading is on screen already. With "Refresh when opened" on, a reading over a minute old is read
        // again in the background and the numbers change in place; nothing here waits for it.
        if glance == nil || (state.panel.refreshOnOpen && Date().timeIntervalSince(loadedAt) > 60) { reload(refresh: true) }
    }

    func menuDidClose(_ menu: NSMenu) {
        menuIsOpen = false
        listenForQuit(false)
        listenForScroll(false)
        state.showsSettings = false
        state.moreOpen = false
        state.settingsPage = 0
        state.addOpen = false
        state.policyOpen = false
        if state.resetFlow?.phase != .running { state.resetFlow = nil }
        if readAgainOnClose { readAgainOnClose = false; reload(refresh: true) }
        // The next opening starts where the operator said: the last tab used, or the one chosen in Settings.
        applyStartTab()
        state.isReloading = false
        state.cancelPointer()
        paintStatusItem()
        if heightStale || panelHeight == nil { remeasureHeights() }
        rebuildMenu()
    }

    /// The menu is one item: the hosted panel, footer included. Open console, About and Quit are drawn in the panel's own surface
    /// (see MenuFooter); native rows under it would sit on the system's menu material and show as a band with a hairline above.
    func rebuildMenu() {
        menu.removeAllItems()
        state.panelHeight = panelHeight
        let host = MenuHostingView(model: state)
        // The panel height is the pane's; the footer is added to it, so the frame is the content's own fitting height.
        host.frame = NSRect(x: 0, y: 0, width: MenuMetrics.width, height: ceil(host.fittingSize.height))
        self.host = host
        applyAppearance()
        let card = NSMenuItem()
        card.view = host
        menu.addItem(card)
    }

    /// ⌘Q quits while the menu is open, as the native Quit row did. A local monitor sees the key during menu tracking.
    func listenForQuit(_ on: Bool) {
        if on, quitMonitor == nil {
            quitMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
                guard event.modifierFlags.intersection(.deviceIndependentFlagsMask) == .command,
                      event.charactersIgnoringModifiers?.lowercased() == "q" else { return event }
                NSApp.terminate(nil)
                return nil
            }
        } else if !on, let monitor = quitMonitor {
            NSEvent.removeMonitor(monitor)
            quitMonitor = nil
        }
    }

    /// Forward trackpad and mouse-wheel scrolling to the hosted SwiftUI ScrollView while the NSMenu is open,
    /// because NSMenu tracking and MenuHostingView.hitTest otherwise swallow scrollWheel over tiles.
    func listenForScroll(_ on: Bool) {
        if on, scrollMonitor == nil {
            scrollMonitor = NSEvent.addLocalMonitorForEvents(matching: .scrollWheel) { [weak self] event in
                guard let self, self.menuIsOpen, let host = self.host, let win = host.window else { return event }
                let winPoint = event.window == win
                    ? event.locationInWindow
                    : win.convertPoint(fromScreen: NSEvent.mouseLocation)
                let handled = MainActor.assumeIsolated {
                    MenuScrolling.forwardScroll(event, in: host, at: winPoint)
                }
                return handled ? nil : event
            }
        } else if !on, let monitor = scrollMonitor {
            NSEvent.removeMonitor(monitor)
            scrollMonitor = nil
        }
    }

    @objc func openConsole() { console.open(.providers) }
    @objc func about() { console.open(.about) }
    @objc func quit() { NSApp.terminate(nil) }

    func applicationWillTerminate(_ notification: Notification) { console.stop() }

    // MARK: Self test (builds the menu without a status item, shows nothing)

    /// The real menu, popped up once: the system adds its own edges around the hosted panel, which only a live menu shows.
    func probeMenu(_ seconds: Double) {
        guard case .success(let data) = Reader.load(config) else { print("menuprobe: cannot read the fixture"); exit(1) }
        glance = data
        tick()
        rebuildMenu()
        let out = URL(fileURLWithPath: config.state.isEmpty ? NSTemporaryDirectory() : config.state).appendingPathComponent("menu-window")
        let note = Timer(timeInterval: 0.5, repeats: true) { [weak self] _ in
            guard let window = self?.host?.window else { return }
            func tree(_ view: NSView, _ depth: Int) -> String {
                let me = String(repeating: "  ", count: depth) + "\(type(of: view)) \(view.frame) radius=\(view.layer?.cornerRadius ?? -1) opaque=\(view.isOpaque)\n"
                return depth > 4 ? me : me + view.subviews.map { tree($0, depth + 1) }.joined()
            }
            let root = window.contentView?.superview ?? window.contentView
            try? ("\(getpid()) \(window.windowNumber)\n" + "window \(type(of: window)) bg=\(window.backgroundColor.description) opaque=\(window.isOpaque)\n"
                  + (root.map { tree($0, 0) } ?? "")).write(to: out, atomically: true, encoding: .utf8)
        }
        let end = Timer(timeInterval: seconds, repeats: false) { [weak self] _ in self?.menu.cancelTracking() }
        RunLoop.main.add(note, forMode: .eventTracking)
        RunLoop.main.add(end, forMode: .eventTracking)
        DispatchQueue.main.async {
            self.menu.popUp(positioning: nil, at: NSPoint(x: 40, y: (NSScreen.main?.visibleFrame.maxY ?? 900) - 10), in: nil)
            exit(0)
        }
    }

    /// Steps run one after another, each on its own turn of the run loop, so every view has laid out before the next click.
    func selftest() {
        guard case .success(let data) = Reader.load(config) else { print("selftest: cannot read the fixture"); exit(1) }
        glance = data
        tick()
        let host = MenuHostingView(model: state)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: MenuMetrics.width, height: 600), styleMask: .borderless,
                              backing: .buffered, defer: false)
        window.contentView = host
        host.frame = NSRect(x: 0, y: 0, width: MenuMetrics.width, height: ceil(host.fittingSize.height))
        state.selected = Presenter.overviewID
        var log: [String] = []
        var failed = false
        func check(_ name: String, _ ok: Bool) { if !ok { failed = true; log.append("FAIL " + name) } }
        func settle() {
            host.invalidateIntrinsicContentSize(); host.needsLayout = true
            host.frame = NSRect(x: 0, y: 0, width: MenuMetrics.width, height: ceil(host.fittingSize.height))
            host.layoutSubtreeIfNeeded(); window.displayIfNeeded(); host.display()
        }
        /// Click a routed control by its position, the way the host view does, and say what it routed to.
        func click(_ control: MenuControl, real: Bool = false) -> Bool {
            guard let rect = state.controlFrames[control] else { return false }
            var routed: MenuControl?
            let keep = state.onControl
            state.onControl = { routed = $0; if real { keep($0) } }
            defer { state.onControl = keep }
            return state.endPointer(at: CGPoint(x: rect.midX, y: rect.midY)) && routed == control
        }
        var steps: [() -> Void] = []
        func step(_ body: @escaping () -> Void) { steps.append(body) }
        let ids = state.presenter?.tabs.map(\.id) ?? []
        // Overview draws a card only for a tab in the strip, so the drag checks use those.
        let providers = state.presenter?.overviewPage(order: ids.filter { $0 != "other" && state.panel.placement(of: $0) == .shown },
                                                      show: .used).providers.map(\.id) ?? []

        step { settle() }
        step { // Overview: every provider tile opens its tab; the links tile goes to the console
            check("overview tiles", !providers.isEmpty && providers.allSatisfy { click(.openTab($0)) })
            check("overview links", click(.at("link:Usage and cost", .usage(nil))))
            if self.state.live?.overviewPage(order: [], show: .used).tokens != nil {
                check("overview tokens tile opens usage", self.state.controlFrames[.at("tile:overview/tokens", .usage(nil))] != nil)
            }
            check("the footer is in the panel: Open console, About, Quit", [MenuControl.console, .about, .quit].allSatisfy { self.state.controlFrames[$0] != nil })
            check("Add provider tile", self.state.controlFrames[.addProvider] != nil)
            check("tab strip", self.state.tileFrames.count == self.state.stripTabs.count)
            check("provider tiles are draggable", self.state.blockFrames.keys.filter { $0.hasPrefix("provider:") }.count == providers.count)
            self.state.selected = self.config.selftestTab ?? "claude"
            settle()
        }
        step { settle() }
        step { // a provider tab: header, links, a reset flow, the policy popup
            let tab = self.state.current
            let page = self.state.presenter?.providerPage(for: tab, show: .used)
            check("header buttons", click(.refresh) && click(.settings) && click(.themeCycle))
            // The Castor theme switch cycles System → Light → Dark → System, writes panel.json, and moves the menu's look.
            let before = self.state.panel.appearance
            check("theme switch cycles", click(.themeCycle, real: true) && self.state.panel.appearance == before.next
                  && PanelPrefsStore(url: self.panelStore.url).load().appearance == before.next)
            _ = click(.themeCycle, real: true); _ = click(.themeCycle, real: true)
            check("theme switch comes round", self.state.panel.appearance == before
                  && PanelPrefsStore(url: self.panelStore.url).load().appearance == before)
            if let page {
                check("no Console link", !page.links.contains { $0.kind == .console })
                for link in page.links {
                    switch link.kind {
                    case .usage(let pool): check("usage link", click(.at("link:" + link.title, .usage(pool))))
                    case .status(let url), .billing(let url): check("\(link.title) link", click(.at("link:" + link.title, .url(url))))
                    case .console: check("console link", click(.console))
                    }
                }
                if page.isAPI {
                    // every API tile answers a click: spend and models to the usage page, balance to billing, status to its page
                    let tile = { (id: String) in self.state.controlFrames.keys.contains { if case .at(let name, _) = $0 { return name == "tile:\(tab)/\(id)" }; return false } }
                    check("spend tile click", tile(TileID.spend))
                    if page.balance != nil { check("balance tile click", tile(TileID.balance)) }
                    if !page.models.isEmpty { check("models tile click", tile(TileID.models)) }
                    if page.activity != nil { check("activity tile click", tile(TileID.activity)) }
                    if page.status?.url != nil { check("status tile click", tile(TileID.status)) }
                } else if let first = page.groups.first?.lines.first {
                    check("limit row click", self.state.controlFrames.keys.contains { if case .at(let name, .usage) = $0 { return name == "limit:" + first.id }; return false })
                }
                if let reset = page.resets.first(where: \.canUse) {
                    check("Use routes", click(.resetAsk(reset.id), real: true))
                    check("confirm is asked", self.state.resetFlow == ResetFlow(key: reset.id, phase: .confirm))
                }
            }
            settle()
        }
        step { settle() }
        step {
            if let flow = self.state.resetFlow {
                check("confirm has Cancel and Use", self.state.controlFrames[.resetCancel] != nil && self.state.controlFrames[.resetUse(flow.key)] != nil)
                check("Cancel closes it", click(.resetCancel, real: true) && self.state.resetFlow == nil)
            }
            if self.state.presenter?.providerPage(for: self.state.current, show: .used)?.policy != nil {
                check("policy popup", click(.policyOpen, real: true) && self.state.policyOpen)
            }
            settle()
        }
        step { settle() }
        step { // with a stand-in fleetctl: ask again, confirm, and the row reports what it printed
            guard self.config.fleetctl.hasPrefix("/"), let reset = self.state.presenter?.providerPage(for: self.state.current, show: .used)?.resets.first(where: \.canUse) else { return }
            check("asks again", click(.resetAsk(reset.id), real: true))
            settle()
        }
        step { settle() }
        step {
            guard self.config.fleetctl.hasPrefix("/"), let flow = self.state.resetFlow else { return }
            check("Use runs it", click(.resetUse(flow.key), real: true))
        }
        step { settle() }
        step {
            if self.config.fleetctl.hasPrefix("/") {
                check("reset reported: \(String(describing: self.state.resetFlow))", self.state.resetFlow?.phase == .done(0))
                self.state.resetFlow = nil
                check("a refusal is shown in plain words, no retry", ResetRunner.run(self.config, key: "claude-weekly-scoped-fable") == .failed("Anthropic did not accept the reset (HTTP 429)"))
            }
        }
        step { settle() }
        step {
            var hit: PolicyChange?
            self.state.onPolicyChange = { hit = $0 }
            let frames = self.state.policyFrames
            if self.state.policyOpen {
                check("dial stops", !frames.isEmpty && frames.allSatisfy { change, rect in
                    hit = nil
                    return self.state.endPointer(at: CGPoint(x: rect.midX, y: rect.midY)) && hit == change
                })
            }
            _ = click(.policyOpen, real: true)
            check("tab drag", self.selftestTabDrag())
            check("tile drag", self.selftestTileDrag(settle: settle))
        }
        step { settle() }
        for body in selftestMoreSteps(report: { name, ok in check(name, ok) }) { step { body(); settle() } }
        step { settle() }
        // What a restart reads: a store opened on the same file, which is what the next launch does.
        func restarted() -> PanelPrefs { PanelPrefsStore(url: self.panelStore.url).load() }
        step { // settings, General: every control changes the state and is on disk for the next launch
            self.state.showsSettings = true; self.state.settingsPage = 0; settle()
        }
        step { settle() }
        step {
            let shown = self.state.shownTabs.map(\.id).filter { $0 != Presenter.overviewID }
            var wanted: [MenuControl] = PanelPrefs.Appearance.allCases.map { .appearance($0) } + [.panelShow(.used), .panelShow(.left), .openOn("last"), .openOn("overview"),
                                                                                                 .refreshOnOpen, .notifyLow, .notifyReset] + PanelPrefs.LimitPolicy.Mode.allCases.map { .limitMode($0) }
            wanted += shown.map { .openOn($0) } + PanelPrefs.refreshChoices.map { .refreshEvery($0) }
            let apis = self.state.orderedTabs.filter { self.state.live?.isBudgetable($0.id) == true }.map(\.id)
            let missing = wanted.filter { self.state.controlFrames[$0] == nil }
            check("general controls \(missing.prefix(3))", missing.isEmpty)
            check("appearance", click(.appearance(.dark), real: true) && self.state.panel.appearance == .dark && restarted().appearance == .dark
                  && self.menu.appearance?.name == .darkAqua)
            _ = click(.appearance(.light), real: true)
            check("appearance light", self.menu.appearance?.name == .aqua && restarted().appearance == .light)
            _ = click(.appearance(.system), real: true)
            check("appearance system", self.menu.appearance == nil && restarted().appearance == .system)
            check("limit policy defaults to notify, 12 h", self.state.panel.limitPolicy == PanelPrefs.LimitPolicy(mode: .notify, minHours: 12))
            check("limit quiet", click(.limitMode(.quiet), real: true) && restarted().limitPolicy.mode == .quiet)
            check("limit auto", click(.limitMode(.auto), real: true) && restarted().limitPolicy.mode == .auto)
            check("limit notify", click(.limitMode(.notify), real: true) && restarted().limitPolicy.mode == .notify && self.controlless(.limitHours(13)))
            check("limit auto again", click(.limitMode(.auto), real: true))
            settle()
            check("the stepper shows only for Auto", self.state.controlFrames[.limitHours(13)] != nil && self.state.controlFrames[.limitHours(11)] != nil)
            check("hours up", click(.limitHours(13), real: true) && restarted().limitPolicy.minHours == 13)
            settle()
            check("hours down", click(.limitHours(12), real: true) && restarted().limitPolicy.minHours == 12)
            check("hours stay within 1...168", PanelPrefs.LimitPolicy(mode: .auto, minHours: 0).minHours == 1 && PanelPrefs.LimitPolicy(mode: .auto, minHours: 999).minHours == 168)
            check("limit back to notify", click(.limitMode(.notify), real: true) && restarted().limitPolicy.mode == .notify)
            check("show", click(.panelShow(.left), real: true) && self.state.panel.show == .left && restarted().show == .left)
            _ = click(.panelShow(.used), real: true)
            if let tab = shown.first {
                check("open on", click(.openOn(tab), real: true) && restarted().openOn == tab
                      && restarted().startTab(shown: [Presenter.overviewID] + shown) == tab)
                self.applyStartTab()
                check("the menu opens on it", self.state.current == tab)
                check("open on overview", click(.openOn("overview"), real: true) && restarted().startTab(shown: [Presenter.overviewID] + shown) == Presenter.overviewID)
                check("open on last", click(.openOn("last"), real: true))
                self.state.choose(shown.last ?? tab)
                check("last tab saved", restarted().lastTab == (shown.last ?? tab) && restarted().startTab(shown: [Presenter.overviewID] + shown) == (shown.last ?? tab))
                self.state.choose(Presenter.overviewID)
                check("overview is a last tab too", restarted().lastTab == Presenter.overviewID)
            }
            check("refresh on open", click(.refreshOnOpen, real: true) && !self.state.panel.refreshOnOpen && !restarted().refreshOnOpen)
            _ = click(.refreshOnOpen, real: true)
            check("refresh on open back", self.state.panel.refreshOnOpen && restarted().refreshOnOpen)
            check("every 15", click(.refreshEvery(15), real: true) && restarted().refreshEveryMinutes == 15 && self.reloadTimer?.timeInterval == 900)
            check("every off", click(.refreshEvery(0), real: true) && restarted().refreshEveryMinutes == 0 && self.reloadTimer == nil)
            check("every 5", click(.refreshEvery(5), real: true) && restarted().refreshEveryMinutes == 5 && self.reloadTimer?.timeInterval == 300)
            check("notify low", click(.notifyLow, real: true) && self.barStore.load().notifyLow)
            check("notify reset", click(.notifyReset, real: true) && self.barStore.load().notifyReset)
            _ = click(.notifyLow, real: true); _ = click(.notifyReset, real: true)
            for pool in apis {
                // The budget is typed into a field (no frame to click): what Return in the field sends is sent here.
                self.state.onControl(.budget(pool, 20))
                check("budget \(pool)", restarted().budgets[pool] == 20)
                settle()
                check("budget shows", (self.state.live?.providerPage(for: pool, show: .used)?.spend?.detail ?? "").contains("$20"))
                self.state.onControl(.budget(pool, nil))
                check("budget clears", restarted().budgets[pool] == nil)
            }
            check("tiles page", click(.settingsPage(1), real: true))
            settle()
        }
        step { settle() }
        step { // Tiles: a tile off and on again, a chart's range
            check("tab chips", self.state.shownTabs.allSatisfy { click(.settingsTab($0.id), real: true) })
            let tab = self.state.shownTabs.first { $0.id == (self.config.selftestTab ?? "claude") }?.id ?? "claude"
            _ = click(.settingsTab(tab), real: true)
            settle()
            let page = self.state.live?.providerPage(for: tab, show: .used)
            let builtIns = tab == Presenter.overviewID ? [TileID.alert, TileID.providers, TileID.links, TileID.tokens] : (page?.available ?? PanelPrefs.providerTiles)
            let on = self.state.panel.listed(tab, builtIns: builtIns).on
            if let first = on.first(where: { $0 != "links" }) {
                check("tile off", click(.toggleTile(tab, first), real: true) && !self.state.panel.listed(tab, builtIns: builtIns).on.contains(first))
                check("tile off saved", restarted().hiddenTiles[tab]?.contains(first) == true)
                settle()
                check("add tile list", click(.addOpen, real: true) && self.state.addOpen)
                settle()
                check("add tile", click(.addTile(tab, first), real: true) && self.state.panel.listed(tab, builtIns: builtIns).on.contains(first))
            } else { check("\(tab) tiles listed", false) }
            if let chart = PanelPrefs.chartTile(on: tab, available: builtIns), let choice = self.state.chartOptions(tab: tab, tile: chart) {
                settle()
                let wanted = PanelPrefs.rangeChoices.map { MenuControl.chartRange(tab, chart, $0) } + (choice.metrics.count > 1 ? choice.metrics.map { .chartMetric(tab, chart, $0) } : [])
                check("chart controls", wanted.allSatisfy { self.state.controlFrames[$0] != nil })
                check("chart range", click(.chartRange(tab, chart, 7), real: true) && restarted().option(tab, chart).days == 7)
                check("chart shows 7 days", (self.state.chartModel(tab: tab, tile: chart)?.days.count ?? 99) <= 7)
                if let other = choice.metrics.first(where: { $0 != choice.metric }) {
                    check("chart metric", click(.chartMetric(tab, chart, other), real: true) && restarted().option(tab, chart).metric == other)
                    check("chart metric changes the figure", self.state.chartModel(tab: tab, tile: chart)?.metric == other)
                }
            }
            settle()
        }
        step { settle() }
        step {
            check("tabs page", click(.settingsPage(2), real: true))
            settle()
        }
        step { settle() }
        step {
            let ids = self.state.orderedTabs.map(\.id)
            let states: [PanelPrefs.Placement] = PanelPrefs.Placement.allCases
            check("every tab has Shown, More, Off", !ids.isEmpty && ids.allSatisfy { id in
                states.allSatisfy { id == PanelPrefs.fixedLast && $0 == .shown || self.state.controlFrames[.placeTab(id, $0)] != nil } })
            if let first = ids.first(where: { $0 != PanelPrefs.fixedLast }) {
                let before = self.state.panel.placement(of: first)
                check("tab off", click(.placeTab(first, .off), real: true) && !self.state.panel.isTabVisible(first) && restarted().hiddenTabs.contains(first))
                check("tab off is not in More", !restarted().moreTabs.contains(first))
                settle()
                check("tab in More", click(.placeTab(first, .more), real: true) && restarted().placement(of: first) == .more && restarted().moreTabs.contains(first))
                settle()
                check("tab shown", click(.placeTab(first, .shown), real: true) && restarted().placement(of: first) == .shown)
                _ = click(.placeTab(first, before), real: true)
            }
            check("bar page", click(.settingsPage(3), real: true))
            settle()
        }
        step { settle() }
        step {
            var wanted: [MenuControl] = [.back, .reset, .settingsPage(0), .settingsPage(1), .settingsPage(2)] + BarPrefs.windowChoices.map { .window($0) }
            wanted += [.show(BarPrefs.pressed), .show(BarPrefs.lastOpened)] + (self.state.presenter?.barChoices.map { .show($0.id) } ?? [])
            wanted += BarPrefs.Count.allCases.map { .count($0) } + BarPrefs.Icon.allCases.map { .icon($0) }
            wanted += BarPrefs.Text.allCases.map { .text($0) } + BarPrefs.Extra.allCases.map { .extra($0) }
            let missing = wanted.filter { self.state.controlFrames[$0] == nil }
            check("bar controls \(missing.prefix(3))", missing.isEmpty)
            check("no Resets row until Add: Reset", self.state.controlFrames[.resets(.clock)] == nil)
            for control in [MenuControl.show("codex"), .window("Week"), .count(.left), .text(.window), .extra(.reset)] { _ = click(control, real: true) }
            for (icon, file) in [(BarPrefs.Icon.tanks, "crossfeed"), (.logo, "provider"), (.none, "none")] {
                check("icon \(file)", click(.icon(icon), real: true) && self.state.prefs.icon == icon && restarted().menubarIcon == file)
            }
            _ = click(.icon(.logo), real: true)
            settle()
        }
        step { settle() }
        step {
            check("Resets row with Add: Reset", click(.resets(.clock), real: true))
            var expected = BarPrefs()
            expected.show = "codex"; expected.window = "Week"; expected.count = .left; expected.icon = .logo
            expected.text = .window; expected.extra = .reset; expected.reset = .clock
            expected.lastProvider = self.state.prefs.lastProvider   // remembered from the tabs opened above
            check("last opened provider remembered", expected.lastProvider != nil)
            check("bar prefs saved", self.state.prefs == expected && self.barStore.load() == expected)
            _ = click(.reset, real: true)
            check("bar prefs reset", self.state.prefs == BarPrefs() && self.barStore.load() == BarPrefs() && restarted().menubarIcon == nil)
            check("back", click(.back, real: true) && !self.state.showsSettings)
            let fonts = NSFont.systemFont(ofSize: 13).isFixedPitch == false
            let ids = self.state.orderedTabs.map(\.id)
            let ok = !failed && fonts && self.menu.items.count == 1 && providerAssetCount == ProviderLogo.allCases.count
            print("selftest \(ok ? "ok" : "FAILED"): logos \(providerAssetCount), menu items \(self.menu.items.count), tabs \(ids.count), providers \(providers.count), panel file \(self.panelStore.exists)" + (log.isEmpty ? "" : "\n" + log.joined(separator: "\n")))
            try? FileManager.default.removeItem(at: self.panelStore.url)
            exit(ok ? 0 : 1)
        }
        if let dir = config.dragFrames {
            self.state.selected = self.config.selftestTab ?? "claude"
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
                settle()
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { self.recordDrag(host: host, window: window, into: dir) }
            }
            return
        }
        func run(_ index: Int) {
            guard index < steps.count else { return }
            steps[index]()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { run(index + 1) }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { run(0) }
    }

    /// True when no control of this kind is on screen.
    func controlless(_ control: MenuControl) -> Bool { state.controlFrames[control] == nil }

    /// The More tab, one step per turn of the run loop so every view has reported its frames before the next press: it opens its
    /// list; a row opens its tab and More stays marked; Add provider is the last row; a tab dragged onto More goes in, and a row
    /// dragged onto the strip comes out. Everything through the pointer methods the host's mouse events call.
    func selftestMoreSteps(report: @escaping (String, Bool) -> Void) -> [() -> Void] {
        final class Box { var ids: [String] = []; var inMore: [String] = []; var first = ""; var shown = "" }
        let box = Box()
        func tap(_ id: String) -> Bool {
            guard let rect = state.tileFrames[id] else { return false }
            let point = CGPoint(x: rect.midX, y: rect.midY)
            state.beginPointer(at: point)
            return state.endPointer(at: point)
        }
        func drag(_ id: String, onto target: String) -> Bool {
            guard let a = state.tileFrames[id], let b = state.tileFrames[target] else { return false }
            let from = CGPoint(x: a.midX, y: a.midY), to = CGPoint(x: b.midX, y: b.midY)
            state.beginPointer(at: from)
            state.movePointer(to: CGPoint(x: from.x + 1, y: from.y + 12))
            state.movePointer(to: to)
            return state.endPointer(at: to)
        }
        return [
            { [self] in
                state.onSelect = { [weak self] id in self?.select(id) }
                state.showsSettings = false
                state.panel.moreTabs = PanelPrefs.defaultMore
                state.panel.hiddenTabs = []
                state.selected = Presenter.overviewID
                state.moreOpen = false
                box.ids = state.presenter?.tabs.map(\.id) ?? []
                box.inMore = state.panel.moreOrdered(box.ids)
                box.first = box.inMore.first ?? ""
                box.shown = state.stripTabs.dropFirst().first { $0.id != PanelPrefs.moreID }?.id ?? ""
                report("More fixture has a More tab and a shown tab", !box.first.isEmpty && !box.shown.isEmpty)
            },
            { [self] in
                report("More is the last tab of the strip", state.stripTabs.last?.id == PanelPrefs.moreID)
                report("More tabs are not in the strip", box.inMore.allSatisfy { id in !state.stripTabs.contains { $0.id == id } })
                report("press More opens its list", tap(PanelPrefs.moreID) && state.moreOpen && state.moreSelected)
            },
            { [self] in
                report("every More tab has a row", box.inMore.allSatisfy { state.tileFrames[$0] != nil })
                report("the old Other pool has a row", state.tileFrames["other:lab-relay"] != nil || !box.ids.contains("other"))
                report("Add provider is the last row", state.controlFrames[.addProvider] != nil)
                var hit: MenuControl?
                let keep = state.onControl
                state.onControl = { hit = $0 }
                if let rect = state.controlFrames[.addProvider] { _ = state.endPointer(at: CGPoint(x: rect.midX, y: rect.midY)) }
                state.onControl = keep
                report("Add provider routes", hit == .addProvider)
                report("a row opens its tab", tap(box.first) && state.current == box.first && !state.moreOpen && state.moreSelected)
            },
            { [self] in
                report("More is marked while a More tab is open", state.stripTabs.last?.id == PanelPrefs.moreID && state.moreSelected)
                report("press More again", tap(PanelPrefs.moreID) && state.moreOpen)
            },
            { [self] in
                report("drag a row onto the strip", drag(box.first, onto: box.shown) && state.panel.placement(of: box.first) == .shown)
                report("it left the list", !state.panel.moreOrdered(box.ids).contains(box.first))
                state.moreOpen = false
            },
            { [self] in
                report("it is in the strip now", state.stripTabs.contains { $0.id == box.first })
                report("drag a strip tab onto More", drag(box.first, onto: PanelPrefs.moreID) && state.panel.placement(of: box.first) == .more)
            },
            { [self] in
                report("the file has it", PanelPrefsStore(url: panelStore.url).load().moreTabs.contains(box.first))
                state.moreOpen = false
                state.selected = Presenter.overviewID
            },
        ]
    }

    /// Tab strip: a press and release selects, a press that travels past the slop and lands on another tab reorders,
    /// a drag that ends outside does nothing. All through the pointer methods the host's mouse events call.
    private func selftestTabDrag() -> Bool {
        let original = state.presenter?.tabs.map(\.id) ?? []
        guard original.count >= 2 else { return false }
        let source = original[1], target = original[0]
        guard let src = state.tileFrames[source], let dst = state.tileFrames[target] else { return false }
        let a = CGPoint(x: src.midX, y: src.midY), b = CGPoint(x: dst.midX, y: dst.midY)
        let saved = state.panel
        defer { state.panel = saved }
        var clicked: String?
        state.onSelect = { clicked = $0 }
        let reorder = state.onReorder
        state.onReorder = { from, to in self.state.panel.moveTab(from, onto: to, among: original) }
        defer { state.onReorder = reorder }
        state.beginPointer(at: a)
        guard state.endPointer(at: a), clicked == source, state.panel.orderedTabs(original) == original else { return false }
        clicked = nil
        let outside = CGPoint(x: -20, y: -20)
        state.beginPointer(at: a)
        state.movePointer(to: outside)
        guard state.endPointer(at: outside), clicked == nil, state.panel.orderedTabs(original) == original else { return false }
        state.beginPointer(at: a)
        state.movePointer(to: b)
        let expected = [source, target] + original.dropFirst(2)
        return state.endPointer(at: b) && clicked == nil && state.panel.orderedTabs(original) == expected
    }

    /// Tiles: a press that travels past the slop carries the tile; released past the next tile it takes that place, saved to panel.json.
    private func selftestTileDrag(settle: () -> Void) -> Bool {
        let tab = state.current
        let ids = state.blockFrames.filter { $0.value.tab == tab }.sorted { $0.value.index < $1.value.index }.map(\.key)
        guard ids.count >= 2, let first = state.blockFrames[ids[0]]?.rect, let second = state.blockFrames[ids[1]]?.rect else { return false }
        let press = CGPoint(x: first.minX + 20, y: first.minY + 6)
        var changed: (String, [String])?
        let keep = state.onReorderBlocks
        state.onReorderBlocks = { changed = ($0, $1); keep($0, $1) }
        defer { state.onReorderBlocks = keep }
        state.beginPointer(at: press)
        state.movePointer(to: CGPoint(x: press.x, y: press.y + 3))
        let notYet = !state.isCarryingBlock
        state.movePointer(to: CGPoint(x: press.x, y: press.y + 10))
        let carried = state.isCarryingBlock
        let travel = second.maxY - first.minY
        state.movePointer(to: CGPoint(x: press.x, y: press.y + travel))
        state.cancelPointer()   // a cancelled drag writes nothing
        let cancelled = changed == nil
        return notYet && carried && cancelled
    }
}

// Post one clearly marked sample through the normal content builder without touching live quotas or preferences.
if CommandLine.arguments.dropFirst() == ["--preview-notification"] {
    _ = NSApplication.shared
    if let resources = Bundle.main.resourceURL { _ = ProviderAssets.load(from: resources.appendingPathComponent("ProviderLogos")) }
    let center = UNUserNotificationCenter.current()
    let content = App.notificationContent(.previewReset)
    content.body += " (Preview)"
    center.getNotificationSettings { settings in
        center.getDeliveredNotifications { delivered in
            let prefix = "crossfeed.preview.reset"
            let old = delivered.map(\.request.identifier).filter { $0 == prefix || $0.hasPrefix(prefix + ".") }
            center.removeDeliveredNotifications(withIdentifiers: old)
            // Reusing a delivered id can silently update the old preview instead of alerting again.
            let request = UNNotificationRequest(identifier: prefix + "." + UUID().uuidString, content: content, trigger: nil)
            center.add(request) { error in
                if let error { FileHandle.standardError.write(Data(error.localizedDescription.utf8)); exit(1) }
                print("Notification accepted; app sounds: \(settings.soundSetting == .enabled ? "enabled" : "not enabled"). Focus and system audio still apply."); exit(0)
            }
        }
    }
    RunLoop.main.run(until: Date().addingTimeInterval(8))
    exit(2)
}
let config = parse(CommandLine.arguments)
if !config.selftest && config.fixture.isEmpty && !config.fleetctl.hasPrefix("/") {
    FileHandle.standardError.write(Data("Set -fleetctl to the absolute path to fleetctl.py\n".utf8))
    exit(2)
}
let resources = Bundle.main.resourceURL ?? URL(fileURLWithPath: "/nonexistent")
CF.registerFonts(in: config.fonts.isEmpty ? resources.appendingPathComponent("Fonts") : URL(fileURLWithPath: config.fonts))
let providerAssetCount = ProviderAssets.load(from: resources.appendingPathComponent("ProviderLogos"))
let application = NSApplication.shared
application.setActivationPolicy(config.selftest ? .prohibited : .accessory)
let delegate = App(config: config)
application.delegate = delegate
application.run()
