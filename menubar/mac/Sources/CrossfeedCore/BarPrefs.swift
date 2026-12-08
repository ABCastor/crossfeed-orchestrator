// Crossfeed menu bar: what the operator chose to see in the bar and how resets read, saved in app preferences.
// Pure Foundation so the tests can read every rule. The same choices CodexBar offers (which provider,
// used or left, icon or number), cut to the five that matter here.
import Foundation

public struct BarPrefs: Equatable {
    public enum Count: String, CaseIterable { case used, left }
    /// `.tanks` is the Crossfeed mark and `.logo` the provider's logo; panel.json spells them "crossfeed" and "provider".
    public enum Icon: String, CaseIterable {
        case tanks, logo, none

        public var fileValue: String { self == .tanks ? "crossfeed" : (self == .logo ? "provider" : "none") }
        public init?(file: String) {
            switch file {
            case "crossfeed": self = .tanks
            case "provider": self = .logo
            case "none": self = .none
            default: return nil
            }
        }
    }
    /// How much of "Gemini 5h 59%" to print. `.none` leaves the icon alone.
    public enum Text: String, CaseIterable { case full, window, number, none }

    /// Something short after the number: when the window resets, how far ahead of an even burn it is, or today's estimated cost.
    public enum Extra: String, CaseIterable { case none, reset, pace, cost, apiSpend = "api_spend" }

    /// How a reset is written, in the card and after the bar number: "in 4d 8h" or the clock time it happens.
    public enum Reset: String, CaseIterable { case countdown, clock }

    public static let pressed = "pressed"
    /// The provider tab opened last in the menu; Most pressed until one has been opened (operator's ask, 8 Dec 2026).
    public static let lastOpened = "last"
    /// "tightest" (whichever window of the allowance is closest to its limit) or one window by its short name.
    public static let tightest = "tightest"
    public static let windowChoices = [tightest, "5h", "Week", "Month"]

    /// "pressed" (whatever is closest to its limit), "last" (the provider tab opened last) or a provider tab id such as "claude".
    public var show = BarPrefs.pressed
    /// The provider tab last opened in the menu (never Overview, More or Other): what "last" shows.
    public var lastProvider: String?
    public var window = BarPrefs.tightest
    public var count = Count.used
    public var icon = Icon.logo
    public var text = Text.window
    public var extra = Extra.none
    public var reset = Reset.countdown
    /// Notifications, off until the operator turns one on: an allowance nearly or fully used, and one that resets.
    public var notifyLow = false
    public var notifyReset = false

    public init() {}

    /// An item with no icon and no text would be invisible; the tanks stay.
    public var effective: BarPrefs {
        var copy = self
        if copy.icon == .none && copy.text == .none { copy.icon = .tanks }
        return copy
    }

    /// "Gemini 5h 59%", "5h 59%", "59%" or "41% left". Pure so the settings pane can print each choice.
    public static func format(name: String, window: String, used: Double, count: Count, text: Text) -> String {
        let value = Int((count == .used ? used : 100 - used).rounded())
        let amount = "\(max(0, min(100, value)))%" + (count == .left ? " left" : "")
        switch text {
        case .full: return "\(name) \(window) \(amount)"
        case .window: return "\(window) \(amount)"
        case .number: return amount
        case .none: return ""
        }
    }
}

/// UserDefaults-backed, tolerant of anything another version or a hand edit left there.
public struct BarPrefsStore {
    static let prefix = "crossfeed.bar."
    private let defaults: UserDefaults

    public init(defaults: UserDefaults) { self.defaults = defaults }

    /// Version of the saved choices. 2: the logo with the window is the default. The refresh interval lives in panel.json.
    static let version = 2

    public func load() -> BarPrefs {
        var prefs = BarPrefs()
        if let show = defaults.string(forKey: Self.prefix + "show"), !show.isEmpty, show.count <= 40 { prefs.show = show }
        if let last = defaults.string(forKey: Self.prefix + "lastProvider"), !last.isEmpty, last.count <= 80 { prefs.lastProvider = last }
        if let window = defaults.string(forKey: Self.prefix + "window"), BarPrefs.windowChoices.contains(window) { prefs.window = window }
        prefs.count = defaults.string(forKey: Self.prefix + "count").flatMap(BarPrefs.Count.init) ?? prefs.count
        prefs.icon = defaults.string(forKey: Self.prefix + "icon").flatMap(BarPrefs.Icon.init(rawValue:)) ?? prefs.icon
        prefs.text = defaults.string(forKey: Self.prefix + "text").flatMap(BarPrefs.Text.init) ?? prefs.text
        prefs.extra = defaults.string(forKey: Self.prefix + "extra").flatMap(BarPrefs.Extra.init) ?? prefs.extra
        prefs.reset = defaults.string(forKey: Self.prefix + "reset").flatMap(BarPrefs.Reset.init) ?? prefs.reset
        prefs.notifyLow = defaults.bool(forKey: Self.prefix + "notifyLow")
        prefs.notifyReset = defaults.bool(forKey: Self.prefix + "notifyReset")
        if defaults.integer(forKey: Self.prefix + "version") < Self.version {
            // Once: the tanks with the window text (the old pick) become the logo.
            if prefs.icon == .tanks && prefs.text == .window { prefs.icon = .logo; defaults.set(prefs.icon.rawValue, forKey: Self.prefix + "icon") }
            migrate()
        }
        return prefs
    }

    private func migrate() { defaults.set(Self.version, forKey: Self.prefix + "version") }

    public func save(_ prefs: BarPrefs) {
        defaults.set(prefs.show, forKey: Self.prefix + "show")
        if let last = prefs.lastProvider { defaults.set(last, forKey: Self.prefix + "lastProvider") }
        defaults.set(prefs.window, forKey: Self.prefix + "window")
        defaults.set(prefs.count.rawValue, forKey: Self.prefix + "count")
        defaults.set(prefs.icon.rawValue, forKey: Self.prefix + "icon")
        defaults.set(prefs.text.rawValue, forKey: Self.prefix + "text")
        defaults.set(prefs.extra.rawValue, forKey: Self.prefix + "extra")
        defaults.set(prefs.reset.rawValue, forKey: Self.prefix + "reset")
        defaults.set(prefs.notifyLow, forKey: Self.prefix + "notifyLow")
        defaults.set(prefs.notifyReset, forKey: Self.prefix + "notifyReset")
        migrate()
    }

    public func reset() {
        for key in ["show", "lastProvider", "window", "count", "icon", "text", "extra", "reset", "notifyLow", "notifyReset"] { defaults.removeObject(forKey: Self.prefix + key) }
    }
}

/// When the status item may be repainted. Setting its image or title while a click is landing, or while its menu
/// is open, can swallow the click or leave the item half drawn; an unchanged summary is never painted at all.
public struct PaintGate {
    public private(set) var painted: BarSummary?

    public init() {}

    /// True when `summary` should be applied now. Background polls defer while `busy`; an explicit `live` setting
    /// change repaints immediately so the operator sees it in the menu bar without closing Settings.
    public mutating func shouldPaint(_ summary: BarSummary, busy: Bool, live: Bool = false) -> Bool {
        guard summary != painted, (!busy || live) else { return false }
        painted = summary
        return true
    }

    /// Forget what is on screen, so the next paint always happens (after a display change, a Space switch, wake).
    public mutating func forget() { painted = nil }
}
