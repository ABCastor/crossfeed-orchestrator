import Foundation

public struct ConversationCounts: Decodable, Equatable {
    public struct Row: Decodable, Equatable {
        public let today, sevenDays: Int
        public let since: String?
        enum CodingKeys: String, CodingKey { case today, sevenDays = "seven_days", since }
    }
    public let gpt, gemini: Row?
}

/// The Crossfeed Chat jobs counted by the glance, with calendar days oldest first.
public struct ChatRuns: Decodable, Equatable {
    public let today: Int
    public let last7Days: Int?
    public let days: [Int64]
    public let observedAt: String?

    enum CodingKeys: String, CodingKey {
        case today, last7Days = "last_7d", days, observedAt = "observed_at"
    }
}

/// The estimate has no provider reset, pace or routing authority.
public struct ChatProUsage: Equatable {
    public let title: String
    public let count: Int
    public let allowance: Int
    public let used: Double
    public let note: String

    public var hot: Bool { used >= 90 }
    public var figure: String { "\(count.formatted()) of ~\(allowance.formatted()) this week" }
    public func bar(show: PanelPrefs.Show) -> PaceBarModel {
        .make(used: used, elapsed: nil, show: show, full: used >= 100)
    }
}

public struct ChatUsageModel: Equatable {
    public let today: Int
    public let week: Int
    public let days: [Int64]
    public let pro: ChatProUsage?

    public let hasConversationCounter: Bool
    public func unit(_ count: Int) -> String {
        hasConversationCounter ? (count == 1 ? "request" : "requests") : (count == 1 ? "chat" : "chats")
    }
    public var chartLabel: String {
        "\(hasConversationCounter ? "Requests" : "Chats started") per day, last \(days.count) days"
    }
    public var summary: String { "\(today.formatted()) \(unit(today)) today · \(week.formatted()) this week" }

    // BR-CHAT-USAGE-001
    init?(_ pool: Pool) {
        guard pool.pool == PanelPrefs.relayPool, let runs = pool.runs, let week = runs.last7Days else { return nil }
        hasConversationCounter = pool.chatActivity != nil
        today = runs.today
        self.week = week
        days = runs.days
        pro = pool.limits.first { $0.kind == "count" && $0.name == "gpt6-pro" && $0.estimated == true }.flatMap { limit in
            guard let title = limit.title, let used = limit.usedPercent, let count = limit.usedCount,
                  let allowance = limit.allowance, allowance > 0, let note = limit.note else { return nil }
            return ChatProUsage(title: title, count: count, allowance: allowance, used: used, note: note)
        }
    }
}
