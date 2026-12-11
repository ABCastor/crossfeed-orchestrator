// Crossfeed menu bar: when to tell the operator something. Pure Foundation so the tests can read every rule.
//
// What is told, and when:
//   Used up (Settings > General, "When a limit runs out": Notify, Quiet or Auto): once per window per natural reset, with what can help
//     ("🎟️ 1 reset", "🪙 11,872 credits"). Quiet says nothing. Auto leaves it to fleetctl to spend one held reset when the natural reset
//     is more than the chosen hours away (and says "Used the weekly reset automatically"); with no reset to spend it behaves as Notify.
//   Running low (off until the operator turns it on): once when an allowance window reaches 90% used. Quiet silences it too.
//   Reset (off until the operator turns it on): once when a window that was over 50% used starts over.
//   A plan reset (the glance's `plan_reset` notice, no switch of its own): once per notice id, under Notify and Auto, never under Quiet.
// What was last told is remembered per window and saved, so a relaunch repeats nothing. The first reading of a
// window only sets the baseline: an allowance already at 100% when the app starts is not news.
import Foundation

public struct AlertWindow: Equatable {
    public var key: String        // "claude|secondary"
    public var label: String      // "Claude weekly"
    public var used: Double       // 0...100
    public var resetAt: Date?
    public var resetText: String? // "Resets in 3d 4h", or the clock time when the operator chose clocks
    public var held = 0           // usable limit resets held that clear this window
    public var tab: String?       // the provider's tab, where the reset can be used
    public var credits: String?   // "11,872 credits": funded credits the provider holds, when it reports any
    public var pool: String?      // the provider's pool id, for the logo its notices carry

    public init(key: String, label: String, used: Double, resetAt: Date?, resetText: String?, held: Int = 0, tab: String? = nil,
                credits: String? = nil, pool: String? = nil) {
        self.key = key; self.label = label; self.used = used; self.resetAt = resetAt; self.resetText = resetText
        self.held = held; self.tab = tab; self.credits = credits; self.pool = pool
    }

    /// "🎟️ 1 held" when a reset is held, else nil.
    public var heldText: String? { held > 0 ? "🎟️ \(held) held" : nil }

    /// What can help once the window is used up, fewest words: "🎟️ 1 reset", "🪙 11,872 credits". Empty when nothing can.
    public var helpText: String {
        var parts: [String] = []
        if held > 0 { parts.append("🎟️ \(held) reset\(held == 1 ? "" : "s")") }
        if let credits, !credits.isEmpty { parts.append("🪙 " + credits) }
        return parts.joined(separator: " · ")
    }
}

public struct AlertMemory: Codable, Equatable {
    public var level: Int         // 0 below 90%, 1 from 90%, 2 used up
    public var used: Double
    public var peak: Double       // the most used since this window last started over
    public var resetAt: Date?
}

public struct AlertState: Codable, Equatable {
    public var windows: [String: AlertMemory] = [:]
    /// Ids of the glance notices already told (the newest 200: the glance keeps a plan reset's id for 14 days), so each is said once.
    public var told: [String] = []
    public init() {}

    enum CodingKeys: String, CodingKey { case windows, told }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        windows = (try? c.decode([String: AlertMemory].self, forKey: .windows)) ?? [:]
        told = (try? c.decode([String].self, forKey: .told)) ?? []
    }
}

public struct AlertEvent: Equatable {
    public enum Kind: String { case low, out, reset, auto, planReset, apiSpend, resetHeld }
    public var kind: Kind
    public var id: String
    public var title: String
    public var body: String
    /// A reset is held for this window: the notice offers Use, which opens the provider's tab on the reset.
    public var offersUse = false
    /// Funded credits are held for this window: the notice offers to open the provider's tab.
    public var offersCredits = false
    public var tab: String?
    /// The provider the notice is about (its pool id); nil for Crossfeed's own notices, which carry no provider logo.
    public var pool: String?

    public static let previewReset = AlertEvent(kind: .planReset, id: "preview", title: "Gemini 5-hour reset", body: "0% used", pool: "antigravity")
    public var bannerTitle: String {
        guard (kind == .planReset || kind == .reset), title.hasSuffix(" reset") else { return title }
        return String(title.dropLast(6)) + " limit reset"
    }
    public var bannerBody: String {
        guard kind == .planReset, body.hasSuffix("% used"), let used = Double(body.dropLast(6)), (0...100).contains(used) else { return body }
        return (100 - used).formatted(.number.precision(.fractionLength(0...2))) + "% available."
    }

    /// The provider logo the notice shows beside its text, if it is about one provider.
    public var logo: ProviderLogo? { pool.flatMap(ProviderLogo.forPool) }
}

public enum AlertEngine {
    public static let lowAt = 90.0
    public static let usedUpAt = Presenter.usedUp
    public static let resetAfter = 50.0

    /// Every window with a reading, on pools that are still in use. A window that is not running has none.
    public static func windows(of presenter: Presenter) -> [AlertWindow] {
        var found: [AlertWindow] = []
        for pool in presenter.glance.pools where pool.measured && !pool.isRetired {
            let name = Presenter.barName(pool)
            var limits = pool.limits.filter { $0.kind == "window" && $0.isActive && $0.usedPercent != nil }
            if limits.isEmpty, pool.limits.isEmpty, let used = pool.usedPercent {
                limits = [Limit(kind: "window", title: "Usage", usedPercent: used, resets: pool.resets, resetAt: pool.resetAt)]
            }
            for (index, limit) in limits.enumerated() {
                guard let used = limit.usedPercent else { continue }
                var label = "\(name) \(Presenter.barWindow(limit).long)"
                if let scope = limit.scope, !scope.isEmpty { label += " · " + scope }
                found.append(AlertWindow(
                    key: "\(pool.pool)|\(limit.name ?? limit.title ?? String(index))|\(limit.scope ?? "")", label: label,
                    used: min(100, max(0, used)), resetAt: limit.resetAt.flatMap { Presenter.iso.date(from: $0) },
                    resetText: presenter.resetText(limit), held: limit.held, tab: Presenter.groupID(pool),
                    credits: presenter.creditsModel([pool])?.amount, pool: pool.pool))
            }
        }
        return found
    }

    /// Fleetctl spends one held reset by itself (mode Auto) only for a Claude window with a reset held whose natural reset is more than
    /// `minHours` away. Then the used-up notice is not sent: the automatic-use notice says what happened.
    public static func autoCovers(_ window: AlertWindow, policy: PanelPrefs.LimitPolicy, now: Date) -> Bool {
        guard policy.mode == .auto, window.held > 0, window.tab == "claude", let at = window.resetAt else { return false }
        return at.timeIntervalSince(now) > Double(policy.minHours) * 3600
    }

    /// One reading in, the new memory and what to say out. Memory always moves on, whether or not the
    /// operator wants the notification, so turning one on later does not release a burst of old news.
    public static func step(_ state: AlertState, _ windows: [AlertWindow], now: Date, low: Bool, reset: Bool,
                            policy: PanelPrefs.LimitPolicy = PanelPrefs.LimitPolicy())
        -> (state: AlertState, events: [AlertEvent]) {
        var next = state
        var events: [AlertEvent] = []
        let quiet = policy.mode == .quiet
        for window in windows {
            let level = window.used >= usedUpAt ? 2 : (window.used >= lowAt ? 1 : 0)
            guard let before = state.windows[window.key] else {
                next.windows[window.key] = AlertMemory(level: level, used: window.used, peak: window.used, resetAt: window.resetAt)
                continue
            }
            let passed = before.resetAt.map { $0 <= now } ?? false
            let startedOver = before.peak > resetAfter && window.used < before.used && (passed || window.used <= 5)
            var memory = AlertMemory(level: level, used: window.used, peak: max(before.peak, window.used),
                                     resetAt: window.resetAt ?? before.resetAt)
            let stamp = Int((window.resetAt ?? before.resetAt ?? now).timeIntervalSince1970)
            if startedOver {
                memory.peak = window.used
                memory.resetAt = window.resetAt
                if reset {
                    events.append(AlertEvent(kind: .reset, id: "\(window.key)|reset|\(stamp)", title: "\(window.label) reset",
                                             body: "Ready to use again.", pool: window.pool))
                }
            } else if level > before.level, !quiet {
                let when = window.resetText ?? ""
                if level == 2 {
                    if !autoCovers(window, policy: policy, now: now) {
                        let help = window.helpText
                        events.append(AlertEvent(kind: .out, id: "\(window.key)|out|\(stamp)", title: "\(window.label) used up",
                                                 body: help.isEmpty ? when : help, offersUse: window.held > 0,
                                                 offersCredits: window.credits?.isEmpty == false, tab: window.tab, pool: window.pool))
                    }
                } else if low {
                    // A held reset changes the news: the window is not about to run out, there is a way on.
                    let held = window.heldText.map { " · " + $0 }
                    events.append(AlertEvent(kind: .low, id: "\(window.key)|low|\(stamp)",
                                             title: "\(window.label) at \(Int(window.used.rounded()))%" + (held ?? ""),
                                             body: window.held > 0 ? "A reset is held. " + when : when, offersUse: window.held > 0, tab: window.tab,
                                             pool: window.pool))
                }
            }
            next.windows[window.key] = memory
        }
        return (next, events)
    }

    /// How long after the reset a plan-reset notice is still news. An older one (a long sleep, a first run) is remembered, not said.
    static let planResetNewsHours = 24.0

    /// The glance's own lines, each said once (Notify and Auto; Quiet says nothing but remembers). An automatic reset use says its
    /// line; a plan reset says its title and body. The memory keeps the ids told, so a relaunch repeats nothing.
    public static func notices(_ state: AlertState, _ notices: [GlanceNotice], policy: PanelPrefs.LimitPolicy, now: Date = Date())
        -> (state: AlertState, events: [AlertEvent]) {
        var next = state
        var events: [AlertEvent] = []
        func remember(_ id: String) -> Bool {
            guard !next.told.contains(id) else { return false }
            next.told = Array((next.told + [id]).suffix(200))
            return true
        }
        for notice in notices {
            if notice.kind == "auto_reset", !notice.text.isEmpty {
                let id = "auto|" + (notice.at ?? notice.text)
                if remember(id), policy.mode != .quiet { events.append(AlertEvent(kind: .auto, id: id, title: notice.text, body: "", pool: notice.pool)) }
            } else if notice.kind == "api_spend", let raw = notice.id, let title = notice.title,
                      let at = notice.at.flatMap({ Presenter.iso.date(from: $0) }),
                      (0...3600).contains(now.timeIntervalSince(at)) {
                // A historical (backfilled) amount has no `at`: it stays visible without using the day's popup.
                let id = "api|" + raw
                if remember(id), policy.mode != .quiet {
                    events.append(AlertEvent(kind: .apiSpend, id: id, title: title, body: notice.body ?? "",
                                             tab: notice.pool, pool: notice.pool))
                }
            } else if notice.kind == "reset_held", let raw = notice.id, !raw.isEmpty, let title = notice.title, !title.isEmpty {
                // A new held reset, or one about to expire unused: said once, with Use on the provider's tab (BR-QUOTA-013).
                let id = "held|" + raw
                if remember(id), policy.mode != .quiet {
                    var event = AlertEvent(kind: .resetHeld, id: id, title: title, body: notice.body ?? "", tab: notice.pool, pool: notice.pool)
                    event.offersUse = notice.pool != nil
                    events.append(event)
                }
            } else if notice.kind == "plan_reset", let raw = notice.id, !raw.isEmpty, let title = notice.title, !title.isEmpty {
                let id = "plan|" + raw
                if remember(id), policy.mode != .quiet, isNews(planResetID: raw, now: now) {
                    events.append(AlertEvent(kind: .planReset, id: id, title: title, body: notice.body ?? "", pool: notice.pool))
                }
            }
        }
        return (next, events)
    }

    /// The reset time at the end of a plan-reset id ("claude:weekly:<ISO reset time>") is recent. An id without one is news.
    static func isNews(planResetID id: String, now: Date) -> Bool {
        let parts = id.split(separator: ":", maxSplits: 2, omittingEmptySubsequences: false)
        guard parts.count == 3, let at = Presenter.iso.date(from: String(parts[2])) else { return true }
        return now.timeIntervalSince(at) <= planResetNewsHours * 3600
    }

    /// The glance says a plan's window started over, so the app's own "Reset" notice for that window (an opt-in switch) stays
    /// quiet: one notice, not two. Under Quiet the glance's notice is not said, so the operator's own switch is left alone.
    public static func withoutRepeatedResets(_ events: [AlertEvent], notices: [GlanceNotice], policy: PanelPrefs.LimitPolicy) -> [AlertEvent] {
        guard policy.mode != .quiet else { return events }
        let covered = notices.compactMap { notice -> String? in
            guard notice.kind == "plan_reset", let pool = notice.pool, let window = notice.window else { return nil }
            return "\(pool)|\(window)|"
        }
        return events.filter { event in event.kind != .reset || !covered.contains { event.id.hasPrefix($0) } }
    }
}

/// The last thing told, per window, kept in app preferences.
public struct AlertStore {
    static let key = "crossfeed.alerts.state"
    private let defaults: UserDefaults

    public init(defaults: UserDefaults) { self.defaults = defaults }

    public func load() -> AlertState {
        defaults.data(forKey: Self.key).flatMap { try? JSONDecoder().decode(AlertState.self, from: $0) } ?? AlertState()
    }

    public func save(_ state: AlertState) {
        if let data = try? JSONEncoder().encode(state) { defaults.set(data, forKey: Self.key) }
    }
}
