// Crossfeed menu: what the B+ tiles draw. Pure functions of (Glance, now, Used/Left): every word, bar segment and
// colour decision is made here so the tests can read it. Fewest words: a figure, the window, a pace word.
import Foundation

public enum TileID {
    public static let limits = "limits", resets = "resets", tokens = "tokens", policy = "policy", credits = "credits", links = "links"
    public static let alert = "alert", providers = "providers", subscriptions = "subscriptions", renewals = "renewals", meteredAPI = "metered-api"
    public static let status = "status", spend = "spend", balance = "balance", models = "models", activity = "activity"
    public static func provider(_ id: String) -> String { "provider:" + id }
    public static func isPlugin(_ id: String) -> Bool { id.hasPrefix("plugin:") }
}

/// One stretch of a pace bar, in percent of its length. Deficit and surplus are both drawn as stripes;
/// `other` marks usage on a shared account from other devices or family members.
public struct BarSegment: Equatable {
    public enum Kind: Equatable { case fill, other, deficit, surplus }
    public var from: Double, to: Double
    public var kind: Kind
    public init(from: Double, to: Double, kind: Kind) { self.from = from; self.to = to; self.kind = kind }
}

public struct PaceBarModel: Equatable {
    public var segments: [BarSegment]
    /// Where an even burn would be by now (in Used mode: the share of the window that has passed).
    public var tick: Double?
    public init(segments: [BarSegment], tick: Double?) { self.segments = segments; self.tick = tick }

    /// The bar for `used` percent with a pace tick at `elapsed`. Used mode grows from the left with what is spent;
    /// Left mode shows what remains. Past the tick the stripes are terracotta (deficit); short of it they are green
    /// (surplus): from the fill's end exactly to the tick, the full height of the bar.
    public static func make(used: Double, elapsed: Double?, show: PanelPrefs.Show, full: Bool, otherUsed: Double? = nil) -> PaceBarModel {
        let u = min(100, max(0, used))
        let left = show == .left
        let v = left ? 100 - u : u
        let other = (!left && !full) ? min(u, max(0, otherUsed ?? 0)) : 0
        func splitFill(to end: Double) -> [BarSegment] {
            guard other >= 1, end > 0 else { return [BarSegment(from: 0, to: end, kind: .fill)] }
            let localEnd = max(0, min(end, u - other))
            return [BarSegment(from: 0, to: localEnd, kind: .fill), BarSegment(from: localEnd, to: end, kind: .other)]
        }
        if full { return PaceBarModel(segments: left ? [] : [BarSegment(from: 0, to: 100, kind: .deficit)], tick: nil) }
        guard let elapsed else { return PaceBarModel(segments: splitFill(to: v).filter { $0.to > $0.from }, tick: nil) }
        let e = min(100, max(0, elapsed))
        let t = left ? 100 - e : e
        let deficit = u > e
        var segments: [BarSegment] = []
        if deficit {
            if left {
                segments = [BarSegment(from: 0, to: v, kind: .fill), BarSegment(from: v, to: t, kind: .deficit)]
            } else {
                segments = splitFill(to: t) + [BarSegment(from: t, to: v, kind: .deficit)]
            }
        } else {
            if left {
                segments = [BarSegment(from: 0, to: t, kind: .fill), BarSegment(from: t, to: v, kind: .surplus)]
            } else {
                segments = splitFill(to: v) + [BarSegment(from: v, to: t, kind: .surplus)]
            }
        }
        return PaceBarModel(segments: segments.filter { $0.to > $0.from }, tick: t)
    }
}

public struct PaceWord: Equatable {
    public enum Kind: Equatable { case deficit, surplus, onPace }
    public var text: String
    public var kind: Kind
    public init(text: String, kind: Kind) { self.text = text; self.kind = kind }
}

/// One window: the figure, the window named with its reset, the bar, and how it runs against an even burn.
public struct LimitLine: Equatable, Identifiable {
    public var id: String
    public var figure: String            // "58% used", "42% left", "Used up", "Not read"
    public var hot: Bool
    public var window: String            // "Weekly", "Fable weekly"
    public var resets: String            // "resets Tue 14:00", "reset time unknown"
    public var bar: PaceBarModel
    public var pace: PaceWord?           // "17% deficit", "25% surplus"
    public var runsOut: String?          // "Runs out in 2d 1h"
    public var used: Double
    public var full: Bool
    /// Limit resets held that clear this window. While one is held the window never "runs out": it says so instead.
    public var held: Int
    /// Shared-account breakdown when another device or family member used >= 1% of the window.
    public var splitLine: String?

    public init(id: String, figure: String, hot: Bool, window: String, resets: String, bar: PaceBarModel, pace: PaceWord?,
                runsOut: String?, used: Double, full: Bool, held: Int = 0, splitLine: String? = nil) {
        self.id = id; self.figure = figure; self.hot = hot; self.window = window; self.resets = resets; self.bar = bar
        self.pace = pace; self.runsOut = runsOut; self.used = used; self.full = full; self.held = held; self.splitLine = splitLine
    }

    /// "🎟️ 1 held": the words that stand where "Runs out in 2d" would.
    public var heldText: String? { held > 0 ? "🎟️ \(held) held" : nil }

    public var accessibility: String {
        [figure, window, resets, pace?.text, runsOut, held > 0 ? "\(held) limit reset\(held == 1 ? "" : "s") held" : nil, splitLine]
            .compactMap { $0 }.joined(separator: ", ")
    }
}

public struct LimitGroup: Equatable, Identifiable {
    public var id: String
    public var title: String?            // "Gemini", "Claude and GPT"
    public var note: String?             // "Shares the Gemini 5-hour limit"
    public var lines: [LimitLine]
}

public struct ResetRow: Equatable, Identifiable {
    public var id: String
    public var name: String              // "Weekly", "Fable", "Limit"
    public var next: Bool
    public var until: String?            // "10 Dec"
    public var key: String?
    public var canUse: Bool
    public var ask: String               // "Use the weekly reset?"
    public var effect: String?           // "Weekly 58% → 0% · Fable 16% → 0%"
}

/// A tile's chart: today's figure and the bars. `days` holds the metric as whole numbers (cost is in cents).
public struct TokensModel: Equatable {
    public var today: String             // "958M", "$0.40"
    public var days: [Int64]
    public var metric = ChartMetric.tokens
    /// The range asked for (7, 14 or 30 days); `days` has at most that many.
    public var window = 14
    /// What the pool has to plot; the metric chips offer these.
    public var available: [ChartMetric] = [.tokens]
    public var caption = " tokens today"

    public init(today: String, days: [Int64], metric: ChartMetric = .tokens, window: Int = 14, available: [ChartMetric] = [.tokens],
                caption: String = " tokens today") {
        self.today = today; self.days = days; self.metric = metric; self.window = window; self.available = available; self.caption = caption
    }
}

public struct CreditsModel: Equatable {
    public var amount: String            // "11,872 credits"
    public var until: String?            // "until 1 Jan"
}

public struct LinkItem: Equatable, Identifiable {
    public enum Kind: Equatable { case usage(String?), status(URL), billing(URL), console }
    public var title: String
    public var kind: Kind
    public var id: String { title }
}

public struct IncidentNote: Equatable {
    public var word: String              // "Minor issue", "Major outage"
    public var text: String
    public var severe: Bool
}

public struct HeaderBadge: Equatable {
    public var word: String
    public var hot: Bool
}

/// A provider tab: a header, then the tiles the operator chose, each with what it draws.
public struct PlanBilling: Equatable {
    public var text: String
    public var soon: Bool
}

public struct ProviderPage: Equatable {
    public var id: String
    public var title: String
    public var plan: String?
    public var billing: PlanBilling? = nil
    public var logo: ProviderLogo?
    public var updated: String
    public var badge: HeaderBadge?
    public var incident: IncidentNote?
    public var groups: [LimitGroup]
    public var notMetered: [String]
    public var resets: [ResetRow]
    public var tokens: TokensModel?
    public var policy: PolicyModel?
    public var credits: CreditsModel?
    public var links: [LinkItem]
    /// Status tile: nil on Other, which holds many providers.
    public var status: StatusModel?
    /// The pool the console's /usage page opens at for this tab.
    public var usagePool: String?
    /// An API tab (OpenRouter, Gemini API, Crossfeed Chat): spend, balance, models and activity instead of limits.
    public var isAPI = false
    public var spend: ApiSpendModel?
    public var balance: ApiBalanceModel?
    public var models: [ApiModelRow] = []
    public var activity: TokensModel?
    public var balanceURL: URL?
    public var chat: ChatUsageModel?
    public var chatActivity: ConversationCounts?

    /// The built-in tiles that have something to show now.
    public var available: [String] {
        var ids: [String] = chatActivity == nil ? [] : ["chat-starts"]
        if chat != nil {
            ids.append(TileID.limits)
        } else if isAPI {
            ids.append(TileID.spend)
            if balance != nil { ids.append(TileID.balance) }
            if !models.isEmpty { ids.append(TileID.models) }
            if activity != nil { ids.append(TileID.activity) }
        } else {
            ids.append(TileID.limits)
            if !resets.isEmpty { ids.append(TileID.resets) }
            if tokens != nil { ids.append(TileID.tokens) }
            if policy != nil { ids.append(TileID.policy) }
            if credits != nil { ids.append(TileID.credits) }
        }
        if status != nil { ids.append(TileID.status) }
        ids.append(TileID.links)
        return ids
    }
}

/// A provider on Overview: its tightest window, in the same parts as a limit row.
public struct ProviderCard: Equatable, Identifiable {
    public var id: String
    public var title: String
    public var logo: ProviderLogo?
    public var tickets: Int
    public var line: LimitLine?
    public var window: String
    /// Another window of this provider that is used up or nearly so, while the main one is not:
    /// "Claude and GPT used up · resets Sat 10:31". The card's own figure stays the main window's.
    public var also: String? = nil
    public var chat: ChatUsageModel? = nil
}

public struct SubscriptionRow: Equatable, Identifiable {
    public var id: String
    public var name: String
    public var share: String?            // "½"
    public var full: String?             // "£183", shown when the plan is split
    public var yours: String             // "£183", "$100", "No price"
    public var priced: Bool
}

public struct SubscriptionsModel: Equatable {
    public var rows: [SubscriptionRow]
    public var total: String?            // "≈ $348"
}

public struct RenewalRow: Equatable, Identifiable {
    public var id: String
    public var name: String
    public var logo: ProviderLogo?
    public var dateText: String          // "17 Dec"
    public var inText: String            // "in 4d", "today", "tomorrow"
    public var priceText: String?        // "$10", "$221"
    public var days: Int
    public var soon: Bool
}

public struct OverviewPage: Equatable {
    /// `tab` is the provider the sentence is about, when it names one: a click opens it.
    public struct Alert: Equatable { public var text: String; public var hot: Bool; public var tab: String? }
    public var alert: Alert?
    public var providers: [ProviderCard]
    public var subscriptions: SubscriptionsModel?
    public var renewals: [RenewalRow] = []
    public var tokens: TokensModel?
    /// What the providers report as wrong now. The tile shows by itself only while this is not empty.
    public var incidents: [IncidentRow] = []
    public var links: [LinkItem]
}

// MARK: Building them

extension Presenter {
    // MARK: Words

    /// "14:00" today, "Tue 14:00" within a week, else "10 Dec": when a window resets, in the viewer's time zone.
    public func whenText(_ date: Date) -> String {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = timeZone
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_GB"); f.timeZone = timeZone
        if calendar.isDate(date, inSameDayAs: now) { f.dateFormat = "HH:mm" }
        else if date.timeIntervalSince(now) < 6.5 * 86400, date > now { f.dateFormat = "EEE HH:mm" }
        else { f.dateFormat = "d MMM" }
        return f.string(from: date)
    }

    func dayText(_ date: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_GB"); f.timeZone = timeZone
        f.dateFormat = "d MMM"
        return f.string(from: date)
    }

    static func span(_ seconds: Double) -> String {
        let s = Int(seconds), d = s / 86400, h = (s % 86400) / 3600, m = (s % 3600) / 60
        return d > 0 ? "\(d)d \(h)h" : (h > 0 ? "\(h)h \(m)m" : "\(max(1, m))m")
    }

    /// 958000542 -> "958M", 1.2e9 -> "1.2B", 12345 -> "12k".
    public static func big(_ n: Int64) -> String {
        let v = Double(n)
        func trim(_ x: Double) -> String { let s = String(format: "%.1f", x); return s.hasSuffix(".0") ? String(s.dropLast(2)) : s }
        if v >= 1e9 { return (v >= 1e10 ? String(Int((v / 1e9).rounded())) : trim(v / 1e9)) + "B" }
        if v >= 1e6 { return "\(Int((v / 1e6).rounded()))M" }
        if v >= 1e3 { return "\(Int((v / 1e3).rounded()))k" }
        return String(n)
    }

    // MARK: Limits

    /// The word the glance already chose for a window ("19% surplus"): its status and points, else its words. The sum from
    /// elapsed time is only for a pace that carries neither. A held reset never touches it: the glance judges a held window
    /// by the provider's own figure, and the "🎟️ 1 held" mark is added beside the word, not instead of it.
    static func paceWord(_ pace: Pace?, used: Double) -> PaceWord? {
        guard let pace else { return nil }
        let kinds: [String: PaceWord.Kind] = ["surplus": .surplus, "deficit": .deficit]
        if pace.status == "on_pace" { return PaceWord(text: "on pace", kind: .onPace) }
        if let status = pace.status, let kind = kinds[status], let points = pace.points {
            return PaceWord(text: "\(points)% \(status)", kind: kind)
        }
        if let words = pace.words?.lowercased() {
            if words.hasPrefix("on pace") { return PaceWord(text: "on pace", kind: .onPace) }
            let number = words.prefix { $0.isNumber }
            for (name, kind) in kinds where !number.isEmpty && words.contains(name) { return PaceWord(text: "\(number)% \(name)", kind: kind) }
        }
        guard let elapsed = pace.elapsedPercent else { return nil }
        let delta = used - elapsed
        return abs(delta) < 1 ? PaceWord(text: "on pace", kind: .onPace)
            : PaceWord(text: "\(Int(abs(delta).rounded()))% \(delta > 0 ? "deficit" : "surplus")", kind: delta > 0 ? .deficit : .surplus)
    }

    func limitLine(_ limit: Limit, id: String, show: PanelPrefs.Show) -> LimitLine {
        let scope = limit.scope.map { $0.hasSuffix(" only") ? String($0.dropLast(5)) : $0 }.flatMap { $0.isEmpty ? nil : $0 }
        let title = limit.title ?? "Usage"
        let window = scope.map { "\($0) \(title.lowercased())" } ?? title
        let resets: String
        if limit.resetUnknown != true, let at = limit.resetAt, let date = Self.controlDate(at) { resets = "resets " + whenText(date) }
        else { resets = "reset time unknown" }
        guard let raw = limit.usedPercent else {
            return LimitLine(id: id, figure: "Not read", hot: false, window: window, resets: resets,
                             bar: PaceBarModel(segments: [], tick: nil), pace: nil, runsOut: nil, used: 0, full: false)
        }
        let used = min(100, max(0, raw))
        let full = used >= Self.usedUp
        let elapsed = full ? nil : limit.pace?.elapsedPercent
        let pace = Self.paceWord(limit.pace, used: used)
        var runsOut: String?
        // A window with a held reset is not about to run out: the reset is the way on, so the words say that instead.
        if !full, limit.held == 0, limit.pace?.status == "deficit", let s = limit.pace?.runsOutInS, s > 0 { runsOut = "Runs out in " + Self.span(s) }
        let figure = full ? "Used up" : (show == .used ? "\(Int(used.rounded()))% used" : "\(Int((100 - used).rounded()))% left")
        let attr = limit.attribution
        let otherUsed = (attr?.otherPercent ?? 0) >= 1 ? attr?.otherPercent : nil
        let splitLine: String? = if let attr, attr.otherPercent >= 1 {
            Self.splitText(attr)
        } else {
            nil
        }
        return LimitLine(id: id, figure: figure, hot: full || runsOut != nil || (used >= 90 && limit.held == 0), window: window, resets: resets,
                         bar: PaceBarModel.make(used: used, elapsed: elapsed, show: show, full: full, otherUsed: otherUsed),
                         pace: full ? nil : pace, runsOut: runsOut, used: used, full: full, held: limit.held, splitLine: splitLine)
    }

    private static func splitText(_ attr: LimitAttribution) -> String {
        let locP = Int(attr.localPercent.rounded())
        let othP = Int(attr.otherPercent.rounded())
        let locT = attr.localTokens.map { " (\(Self.compactTokens($0)))" } ?? ""
        let exact = attr.basis == "peer_reported"
        let othT = attr.otherTokensEst.map { " (\(exact ? "" : "~")\(Self.compactTokens($0))\(exact ? "" : " est."))" } ?? ""
        let label = (attr.otherLabel?.isEmpty == false ? attr.otherLabel! : "Other / shared")
        return "This Mac \(locP)%\(locT) · \(label) \(othP)%\(othT)"
    }

    private static func compactTokens(_ value: Int64) -> String {
        let v = Double(value)
        for (size, unit) in [(1e9, "B"), (1e6, "M"), (1e3, "k")] {
            if v >= size {
                let s = String(format: "%.1f", v / size)
                return (s.hasSuffix(".0") ? String(s.dropLast(2)) : s) + unit
            }
        }
        return "\(value)"
    }

    /// Only windows the provider reports: a placeholder ("Starts with your next message") is never a row.
    func limitLines(_ pool: Pool, show: PanelPrefs.Show) -> [LimitLine] {
        var windows = pool.limits.filter { $0.kind == "window" && $0.isActive }
        if windows.isEmpty, pool.limits.isEmpty, pool.measured, let used = pool.usedPercent {
            windows = [Limit(kind: "window", title: "Usage", usedPercent: used, resets: pool.resets, resetAt: pool.resetAt, pace: pool.pace)]
        }
        return windows.enumerated().sorted { ($0.element.minutes ?? 1e9, $0.offset) < ($1.element.minutes ?? 1e9, $1.offset) }
            .map { limitLine($0.element, id: "\(pool.pool):\($0.element.name ?? String($0.offset))", show: show) }
    }

    // MARK: A provider tab

    static func agyFamilyRank(_ id: String) -> Int {
        if id == "antigravity-gemini" || id.hasSuffix("-gemini") { return 0 }
        if id == "antigravity-3p" || id.hasSuffix("-3p") { return 1 }
        if id == "antigravity-argon" || id.hasSuffix("-argon") { return 2 }
        return 3
    }

    static func agyFamilyTitle(_ pool: Pool) -> String {
        if let fixed = agyTitles[pool.pool] { return fixed }
        if pool.pool.hasSuffix("-gemini") { return "Gemini" }
        if pool.pool.hasSuffix("-3p") { return "Claude and GPT" }
        if pool.pool.hasSuffix("-argon") { return "Argon" }
        return pool.name
    }

    static let agyTitles = ["antigravity-gemini": "Gemini", "antigravity-3p": "Claude and GPT", "antigravity-argon": "Argon"]

    func planBilling(_ pools: [Pool], tab: String) -> PlanBilling? {
        guard let spend = glance.spend, !spend.unavailable else { return nil }
        let subID = pools.compactMap(\.subscription).first
        let poolID = pools.first?.pool
        guard let plan = spend.plans.first(where: { $0.id == subID || $0.id == tab || $0.id == poolID }) else { return nil }
        var parts: [String] = []
        let periodSuffix = plan.period == "yearly" ? "/yr" : "/mo"
        if let amount = plan.amount, let num = Double(amount) {
            if num == 0 {
                if tab.hasPrefix("antigravity-") { parts.append("Included in family") }
            } else if let full = Self.money(amount, plan.currency) {
                if plan.share != nil, let own = plan.operatorAmount, let ownMoney = Self.money(own, plan.currency), ownMoney != full {
                    parts.append("\(full)\(periodSuffix) (\(ownMoney) yours)")
                } else {
                    parts.append("\(full)\(periodSuffix)")
                }
            }
        }
        var soon = false
        if let raw = plan.renewsOn {
            let parser = DateFormatter()
            parser.locale = Locale(identifier: "en_US_POSIX")
            parser.timeZone = TimeZone(secondsFromGMT: 0)
            parser.dateFormat = "yyyy-MM-dd"
            let outFmt = DateFormatter()
            outFmt.locale = Locale(identifier: "en_GB")
            outFmt.timeZone = TimeZone(secondsFromGMT: 0)
            outFmt.dateFormat = "d MMM"
            if let date = parser.date(from: raw) {
                let days = plan.renewsInDays ?? max(0, Int((date.timeIntervalSince(now) / 86400).rounded()))
                let inText = days <= 0 ? "today" : (days == 1 ? "tomorrow" : "in \(days)d")
                parts.append("renews \(outFmt.string(from: date)) (\(inText))")
                soon = days <= 7
            }
        }
        guard !parts.isEmpty else { return nil }
        return PlanBilling(text: parts.joined(separator: " · "), soon: soon)
    }

    func planLabel(_ pools: [Pool], tab: String) -> String? {
        let subscription = pools.compactMap(\.subscription).first
        let name = glance.spend?.plans.first { $0.id == subscription || $0.id == tab }?.name
        if let name, !name.isEmpty {
            for prefix in ["Claude ", "ChatGPT ", "OpenCode ", "GitHub Copilot "] where name.hasPrefix(prefix) {
                return String(name.dropFirst(prefix.count))
            }
            return name
        }
        if let pool = pools.first?.pool, pool.hasPrefix("github-copilot-"), let last = pool.split(separator: "-").last { return last.prefix(1).uppercased() + last.dropFirst() }
        return pools.first?.billing?.plan.map { $0.prefix(1).uppercased() + $0.dropFirst() }
    }

    /// Speaks for the provider's main window (see `tightestLine(main:)`): AGY's used-up Claude and GPT pool alone
    /// does not make Antigravity "Used up"; its own row in the tab says so.
    func headerBadge(_ pools: [Pool], lines: [LimitLine]) -> HeaderBadge? {
        let own = pools.filter { !$0.pool.hasSuffix("-3p") }
        let states = (own.isEmpty ? pools : own).compactMap { $0.state?.uppercased() }
        if states.contains("EXHAUSTED") || lines.contains(where: \.full) { return HeaderBadge(word: "Used up", hot: true) }
        if states.contains(where: { ["CRITICAL", "LOW", "CONSERVE", "SCARCE"].contains($0) }) { return HeaderBadge(word: "Low", hot: true) }
        return nil
    }

    func incidentNote(_ pools: [Pool]) -> IncidentNote? {
        for pool in pools {
            guard let incident = pool.incident, let word = Self.incidentWords[incident.level] else { continue }
            let text = incident.text ?? incident.affected.joined(separator: ", ")
            guard !text.isEmpty else { continue }
            return IncidentNote(word: word, text: text, severe: incident.level == "major" || incident.level == "critical")
        }
        return nil
    }

    func resetRows(_ pools: [Pool], tab: String, lines: [LimitLine]) -> [ResetRow] {
        var rows: [ResetRow] = []
        func win(_ key: String) -> String {
            if key == "weekly" { return "Weekly" }
            if key == "session" { return "5-hour" }
            if key.hasPrefix("claude-weekly-scoped-") {
                let name = String(key.dropFirst("claude-weekly-scoped-".count))
                return name.prefix(1).uppercased() + name.dropFirst()
            }
            return key
        }
        for pool in pools {
            for (index, reset) in pool.limitResets.enumerated() where reset.left > 0 {
                let name: String
                if reset.clears.contains("weekly") { name = "Weekly" }
                else if let first = reset.clears.first { name = win(first) }
                else { name = "Limit" }
                let until = reset.expiresAt.flatMap(Self.controlDate).map(dayText)
                let effect = reset.clears.compactMap { clear -> String? in
                    guard let line = lines.first(where: { $0.id == "\(pool.pool):\(clear)" }), line.figure != "Not read" else { return nil }
                    return "\(win(clear)) \(Int(line.used.rounded()))% → 0%"
                }.joined(separator: " · ")
                let ask = "Use the " + (name == "Weekly" ? "weekly" : name) + " reset?"
                rows.append(ResetRow(id: reset.key ?? "\(pool.pool)-\(index)", name: reset.left > 1 ? "\(name) ×\(reset.left)" : name,
                                     next: reset.next, until: until, key: reset.key,
                                     canUse: ResetRunnerPool.usable.contains(pool.pool) && tab == pool.pool && reset.key != nil
                                         && reset.usableNow,
                                     ask: ask, effect: effect.isEmpty ? nil : effect))
            }
        }
        return rows
    }

    func tokensModel(_ pools: [Pool], tab: String = "overview", tile: String = TileID.tokens) -> TokensModel? {
        chart(tab: tab, tile: tile, pools: pools)
    }

    func creditsModel(_ pools: [Pool]) -> CreditsModel? {
        for pool in pools {
            if let credits = pool.credits, credits.unit != "limit resets", let balance = credits.balance {
                let amount = credits.unit == "USD" ? "$" + balance.formatted(.number.precision(.fractionLength(2)))
                    : balance.rounded(.down).formatted(.number.precision(.fractionLength(0))) + " " + (credits.unit ?? "credits")
                let date = (credits.renewsAt ?? credits.expiresAt).flatMap(Self.controlDate).map(dayText)
                return CreditsModel(amount: amount, until: date.map { (credits.renewsAt != nil ? "renews " : "until ") + $0 })
            }
            if let grant = pool.billing?.grants.first(where: { ($0.credits ?? 0) > 0 }), let left = grant.credits {
                return CreditsModel(amount: left.rounded(.down).formatted(.number.precision(.fractionLength(0))) + " credits",
                                    until: grant.expiresAt.flatMap(Self.controlDate).map { "until " + dayText($0) })
            }
        }
        return nil
    }

    static func statusURL(_ raw: String?) -> URL? {
        guard let raw, let parts = URLComponents(string: raw), parts.scheme == "https", let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil else { return nil }
        return parts.url
    }

    public func providerPage(for tab: String, show: PanelPrefs.Show) -> ProviderPage? {
        guard let group = groups.first(where: { $0.id == tab }) else { return nil }
        let pools = group.pools
        let agy = tab == "agy"
        let agyAccount = agy || tab.hasPrefix("antigravity-")
        var groups: [LimitGroup] = []
        if agyAccount {
            let ordered = pools.sorted {
                let r0 = Self.agyFamilyRank($0.pool), r1 = Self.agyFamilyRank($1.pool)
                return r0 != r1 ? r0 < r1 : $0.pool < $1.pool
            }
            let geminiPool = ordered.first { $0.pool == "antigravity-gemini" || $0.pool.hasSuffix("-gemini") }
            for pool in ordered {
                var lines = limitLines(pool, show: show)
                var note: String?
                if pool.pool == "antigravity-argon" || pool.pool.hasSuffix("-argon") {
                    // Argon reports Gemini's own 5-hour window: say so, do not draw it twice.
                    let geminiNames = Set((geminiPool?.limits ?? []).compactMap(\.name))
                    let own = pool.limits.filter { $0.kind == "window" && $0.isActive }
                    lines = zip(own.sorted { ($0.minutes ?? 1e9) < ($1.minutes ?? 1e9) }, lines).filter { !geminiNames.contains($0.0.name ?? "") }.map(\.1)
                    if lines.isEmpty { note = "Shares the Gemini 5-hour limit" }
                }
                groups.append(LimitGroup(id: pool.pool, title: Self.agyFamilyTitle(pool), note: note, lines: lines))
            }
        } else if tab == "other" {
            groups = []
        } else {
            let multi = pools.count > 1
            groups = pools.map { LimitGroup(id: $0.pool, title: multi ? $0.name : nil, note: nil, lines: limitLines($0, show: show)) }
        }
        let allLines = groups.flatMap(\.lines)
        let head = pools.first
        let policy: PolicyModel?
        if agyAccount {
            let subID = agy ? "antigravity" : tab
            policy = glance.subscriptions.first { $0.id == subID }.flatMap { subscription in
                let attribution = subscription.levelControl ?? pools.compactMap(\.levelControl)
                    .compactMap { record in Self.controlDate(record.when).map { ($0, record) } }.max { $0.0 < $1.0 }?.1
                return PolicyModel(id: subscription.id, rawLevel: subscription.level, attribution: attribution)
            }
        } else if pools.count == 1, tab != "other", let pool = head {
            policy = PolicyModel(id: pool.pool, rawLevel: pool.level, attribution: pool.levelControl)
        } else {
            policy = nil
        }
        let chat = head.flatMap(ChatUsageModel.init)
        let chatAge = head?.runs?.observedAt.flatMap(Self.controlDate).map { max(0, now.timeIntervalSince($0)) }
        let age = chat == nil ? (pools.compactMap { $0.staleAgeS }.max() ?? ageSeconds()) : (chatAge ?? ageSeconds())
        let api = chat == nil && pools.count == 1 && head.map(Self.isAPI) == true
        let read = chat != nil || pools.contains { $0.measured || $0.usedPercent != nil } || (api && head?.api != nil)
        let title = agy ? "Antigravity" : (Self.titles[tab] ?? (agyAccount ? (head?.planName ?? head?.shortLabel ?? tab) : (pools.count > 1 ? tab : (head?.label ?? head?.name ?? tab))))
        let status = pools.compactMap { Self.statusURL($0.statusURL) }.first
        let billing = head.flatMap { api ? Self.billingURL($0) : nil }
        let usagePool = agy ? "antigravity" : head?.pool
        var links = [LinkItem(title: "Usage and cost", kind: .usage(usagePool))]
        if let status, tab != "other" { links.append(LinkItem(title: "Status", kind: .status(status))) }
        if let billing { links.append(LinkItem(title: "Billing", kind: .billing(billing))) }
        let apiPool = api ? head : nil
        let activity = apiPool.flatMap { chart(tab: tab, tile: TileID.activity, pools: [$0]) }
        return ProviderPage(id: tab, title: title, plan: tab == "other" || api ? nil : planLabel(pools, tab: tab),
                            billing: tab == "other" || api ? nil : planBilling(pools, tab: tab),
                            logo: tab == "other" ? nil : head.flatMap { ProviderLogo.forPool($0.pool) },
                            updated: tab == "other" ? "Not metered" : (api ? Self.apiUpdated(head?.api, now: now, loadedAt: loadedAt) : Self.updated(age: age, hasReading: read)),
                            badge: api ? nil : headerBadge(pools, lines: tightestLine(pools, tab: tab, show: show, main: true).map { [$0.line] } ?? allLines), incident: incidentNote(pools),
                            groups: groups, notMetered: tab == "other" ? pools.map { $0.name } : [],
                            resets: resetRows(pools, tab: tab, lines: allLines),
                            tokens: api ? nil : chart(tab: tab, tile: TileID.tokens, pools: pools),
                            policy: api ? nil : policy, credits: creditsModel(pools), links: links,
                            status: tab == "other" ? nil : statusModel(pools), usagePool: usagePool, isAPI: api,
                            spend: apiPool.map { apiSpend($0, show: show) ?? Self.unreadSpend }, balance: apiPool.flatMap { apiBalance($0, show: show) },
                            models: apiPool.map(apiModels) ?? [], activity: activity, balanceURL: billing, chat: chat, chatActivity: head?.chatActivity)
    }

    static let unreadSpend = ApiSpendModel(basis: .none, figure: "Not read", caption: "no spend reported", detail: nil, bar: nil, pace: nil,
                                           runsOut: nil, today: nil, week: nil, month: nil, hot: false, used: nil, expected: nil,
                                           source: nil, read: false, card: nil)

    /// The billing page of a pool the menu knows, else the one its reading names.
    static func billingURL(_ pool: Pool) -> URL? {
        if let url = pool.api?.billingURL { return url }
        let known = ["openrouter-free": "https://openrouter.ai/settings/credits", "gemini-metered": "https://aistudio.google.com/usage"]
        return known[pool.pool].flatMap(statusURL)
    }

    /// "Updated 2 min ago" from the api block's own reading time.
    static func apiUpdated(_ api: ApiBlock?, now: Date, loadedAt: Date) -> String {
        guard let api else { return "No reading" }
        guard let at = api.observedAt.flatMap(controlDate) else { return "Updated just now" }
        return updated(age: max(0, now.timeIntervalSince(at)), hasReading: true)
    }

    // MARK: Overview

    /// The tightest window of these pools. `main` keeps only the provider's main window: its own pools (not "-3p"), unscoped
    /// windows (AGY's Gemini, not its Claude and GPT pool; Claude's weekly, not its Fable-only week).
    func tightestLine(_ pools: [Pool], tab: String, show: PanelPrefs.Show, main: Bool = false) -> (line: LimitLine, section: String?, runsOut: Double?)? {
        let live = pools.filter { !$0.isRetired }
        var best: (line: LimitLine, section: String?, runsOut: Double?, score: Double)?
        let all = live.isEmpty ? pools : live
        let own = all.filter { !$0.pool.hasSuffix("-3p") }   // AGY's Claude and GPT pool is third-party models resold in the plan
        for pool in main ? (own.isEmpty ? all : own) : all {
            let windows = pool.limits.filter { $0.kind == "window" && $0.isActive && $0.usedPercent != nil && (!main || ($0.scope ?? "").isEmpty) }
            let single = windows.isEmpty && pool.limits.isEmpty && pool.measured && pool.usedPercent != nil
            let list: [Limit] = single ? [Limit(kind: "window", title: "Usage", usedPercent: pool.usedPercent, resets: pool.resets, resetAt: pool.resetAt, pace: pool.pace)] : windows
            for (index, limit) in list.enumerated() {
                let line = limitLine(limit, id: "\(pool.pool):\(limit.name ?? String(index))", show: show)
                let runs = (limit.pace?.status == "deficit" && !line.full && limit.held == 0) ? limit.pace?.runsOutInS : nil
                let score = line.full ? 1e12 : (runs.map { 1e9 - $0 } ?? line.used)
                if best == nil || score > best!.score { best = (line, Self.agyTitles[pool.pool], runs, score) }
            }
        }
        return best.map { ($0.line, $0.section, $0.runsOut) }
    }

    public func overviewPage(order: [String], show: PanelPrefs.Show) -> OverviewPage {
        let byID = Dictionary(uniqueKeysWithValues: groups.map { ($0.id, $0.pools) })
        let titles = Dictionary(uniqueKeysWithValues: tabs.map { ($0.id, $0) })
        var cards: [ProviderCard] = []
        var soonest: (words: String, seconds: Double, tab: String)?
        // The tightest window that holds a reset and is 90% used or more: said as "Claude 96% · 🎟️ 1 held", never "runs out".
        var heldWindow: (words: String, used: Double, full: Bool, tab: String)?
        for id in order {
            guard id != "other", let pools = byID[id], let tab = titles[id] else { continue }
            if let chat = pools.first.flatMap(ChatUsageModel.init) {
                cards.append(ProviderCard(id: id, title: tab.title, logo: tab.logo, tickets: 0, line: nil, window: "", chat: chat))
                continue
            }
            let tight = tightestLine(pools, tab: id, show: show)
            if pools.count == 1, let pool = pools.first, Self.isAPI(pool) {
                let line = apiSpend(pool, show: show)?.card
                cards.append(ProviderCard(id: id, title: tab.title, logo: tab.logo, tickets: 0, line: line, window: line?.window ?? ""))
                continue
            }
            // The card speaks for the main window; a secondary one that is used up or nearly so is one line under it.
            let mainTight = tightestLine(pools, tab: id, show: show, main: true) ?? tight
            var also: String?
            if let t = tight, let m = mainTight, t.line.id != m.line.id, t.line.full || t.line.used >= 90, !(m.line.full) {
                let name = t.section ?? t.line.window
                also = "\(name) " + (t.line.full ? "used up" : "\(Int(t.line.used.rounded()))% used") + " · " + t.line.resets
            }
            var line = mainTight?.line
            var window = line?.window ?? ""
            if let section = mainTight?.section, section != "Claude and GPT", pools.count > 1, var l = line {
                window = "\(section) \(l.window.lowercased())"
                l.window = window
                line = l
            } else if window.hasPrefix("Premium ") {
                let rest = String(window.dropFirst(8))
                window = rest.prefix(1).uppercased() + rest.dropFirst()
                line?.window = window
            }
            if let seconds = tight?.runsOut, soonest == nil || seconds < soonest!.seconds {
                let span = Self.span(seconds)
                let words = id == "agy" && tight?.section == "Gemini" && !meteredToday.isEmpty
                    ? "AGY quota · \(span) left" : "\(tight?.section ?? tab.title) runs out in \(span)"
                soonest = (words, seconds, id)
            }
            if let l = line, l.held > 0, l.full || l.used >= 90, heldWindow == nil || l.used > heldWindow!.used {
                let name = tight?.section ?? tab.title
                heldWindow = ("\(name) " + (l.full ? "used up" : "\(Int(l.used.rounded()))%") + " · " + (l.heldText ?? ""), l.used, l.full, id)
            }
            // A card with no number says why, so a failed read never looks like a provider gone quiet.
            if line == nil, also == nil, let error = pools.compactMap(\.gaugeError).first {
                also = Self.sentence(error, limit: 60)
            }
            let tickets = pools.flatMap(\.limitResets).filter { $0.left > 0 }.count
            cards.append(ProviderCard(id: id, title: tab.title, logo: tab.logo, tickets: tickets, line: line, window: window, also: also))
        }
        var alert: OverviewPage.Alert?
        if let soonest { alert = .init(text: soonest.words, hot: true, tab: soonest.tab) }
        else if let heldWindow { alert = .init(text: heldWindow.words, hot: heldWindow.full, tab: heldWindow.tab) }
        else if cards.contains(where: { $0.line != nil }) { alert = .init(text: "Nothing runs out before it refills", hot: false, tab: nil) }
        return OverviewPage(alert: alert, providers: cards, subscriptions: subscriptionsModel(),
                            renewals: renewalsModel(),
                            tokens: tokensModel(glance.pools), incidents: incidents(order: order),
                            links: [LinkItem(title: "Usage and cost", kind: .usage(nil))])
    }

    // MARK: Subscriptions

    static func shareMark(_ fraction: String) -> String {
        let marks = ["1/2": "½", "1/3": "⅓", "2/3": "⅔", "1/4": "¼", "3/4": "¾"]
        if let mark = marks[fraction] { return mark }
        let parts = fraction.split(separator: "/").compactMap { Double($0) }
        return parts.count == 2 && parts[1] > 0 ? "\(Int((parts[0] / parts[1] * 100).rounded()))%" : fraction
    }

    static func money(_ amount: String?, _ currency: String?) -> String? {
        guard let amount, let value = Double(amount), value >= 0 else { return nil }
        let code = (currency ?? "").uppercased()
        let symbols = ["GBP": "£", "EUR": "€", "USD": "$"]
        let number = value == value.rounded() ? String(Int(value)) : String(format: "%.2f", value)
        return (symbols[code] ?? (code.isEmpty ? "" : code + " ")) + number
    }

    func subscriptionsModel() -> SubscriptionsModel? {
        guard let spend = glance.spend, !spend.unavailable, !spend.plans.isEmpty else { return nil }
        let rows = spend.plans.map { plan -> SubscriptionRow in
            let full = Self.money(plan.amount, plan.currency)
            let usd = plan.operatorUSD.flatMap(Double.init).map { "$\(Int($0.rounded()))" }
            let yours = usd ?? Self.money(plan.operatorAmount ?? plan.amount, plan.currency)
            return SubscriptionRow(id: plan.id, name: plan.name, share: plan.share.map(Self.shareMark),
                                   full: plan.share != nil ? full : nil, yours: yours ?? "No price", priced: yours != nil)
        }
        var total: String?
        if let own = spend.usd?.operatorAmount, let value = Double(own) {
            total = "≈ $\(Int(value.rounded()))"
        } else if spend.monthly.count == 1, let m = spend.monthly.first, let own = m.operator_, let text = Self.money(own, m.currency) {
            total = text
        }
        return SubscriptionsModel(rows: rows, total: total)
    }

    func renewalsModel() -> [RenewalRow] {
        guard let spend = glance.spend, !spend.unavailable else { return [] }
        let parser = DateFormatter()
        parser.locale = Locale(identifier: "en_US_POSIX")
        parser.timeZone = TimeZone(secondsFromGMT: 0)
        parser.dateFormat = "yyyy-MM-dd"
        let outFmt = DateFormatter()
        outFmt.locale = Locale(identifier: "en_GB")
        outFmt.timeZone = TimeZone(secondsFromGMT: 0)
        outFmt.dateFormat = "d MMM"
        var rows: [RenewalRow] = []
        for plan in spend.plans {
            guard let raw = plan.renewsOn, let date = parser.date(from: raw) else { continue }
            let days = plan.renewsInDays ?? max(0, Int((date.timeIntervalSince(now) / 86400).rounded()))
            let inText = days <= 0 ? "today" : (days == 1 ? "tomorrow" : "in \(days)d")
            let usd = plan.operatorUSD.flatMap(Double.init).map { "$\(Int($0.rounded()))" }
            let price = usd ?? Self.money(plan.operatorAmount ?? plan.amount, plan.currency)
            rows.append(RenewalRow(id: plan.id, name: plan.name, logo: ProviderLogo.forPool(plan.id),
                                   dateText: outFmt.string(from: date), inText: inText, priceText: price,
                                   days: days, soon: days <= 7))
        }
        return rows.sorted { $0.days != $1.days ? $0.days < $1.days : $0.name < $1.name }
    }
}
