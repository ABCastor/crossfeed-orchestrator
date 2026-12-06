// Crossfeed menu: the `api` block a pool carries when it is billed per token, by prepaid credit or through a relay
// (OpenRouter, Gemini API, Crossfeed Chat). Every field is optional and every decoder is tolerant: a part that is
// missing or malformed is simply absent, never a failure.
import Foundation

public struct ApiSpend: Equatable {
    public var todayUSD: Double?
    public var weekUSD: Double?
    public var monthUSD: Double?
    public var todayUnpriced: Int64? = nil
    public var weekUnpriced: Int64? = nil
    public var monthUnpriced: Int64? = nil
}

public struct ApiDay: Equatable {
    public var date: String
    public var usd: Double?
    public var requests: Int64?
    public var tokens: Int64?
    public var unpriced: Int64? = nil
    public var piResponses: Int64? = nil
    public var mediaCalls: Int64? = nil
}

public struct ApiModelSpend: Equatable {
    public var model: String
    public var usd: Double?
    public var requests: Int64?
    public var unpriced: Int64? = nil
}

public struct ApiKeySpend: Decodable, Equatable, Identifiable {
    public var id: String
    public var name: String
    public var spend: ApiSpend?
    public var requests: Int64?
    public var tokens: Int64?

    enum CodingKeys: String, CodingKey { case id, name, spend, requests, tokens }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decode(String.self, forKey: .name)
        spend = (try? c.nestedContainer(keyedBy: ApiBlock.SpendKeys.self, forKey: .spend)).map(ApiBlock.decodeSpend)
        requests = try? c.decodeIfPresent(Int64.self, forKey: .requests)
        tokens = try? c.decodeIfPresent(Int64.self, forKey: .tokens)
    }
}

public struct ApiScan: Decodable, Equatable {
    public var status: String
    public var lastScan: Double?
    public var meterReplay: Bool?
    enum CodingKeys: String, CodingKey { case status, lastScan = "last_scan", meterReplay = "meter_replay" }
}

public struct ApiBlock: Decodable, Equatable {
    public var balanceUSD: Double?
    public var creditsUSD: Double?
    public var keyLimitUSD: Double?
    public var keyRemainingUSD: Double?
    public var spend: ApiSpend?
    /// The budget the reading carries (`source` says whose it is). The operator's own, from panel.json, wins.
    public var budgetUSD: Double?
    public var budgetSource: String?
    /// Up to 30 days, oldest first.
    public var days: [ApiDay]
    public var topModels: [ApiModelSpend]
    public var source: String?
    public var sourceLabel: String?
    public var estimated: Bool
    public var piScan: ApiScan?
    public var keys: [ApiKeySpend]
    public var observedAt: String?
    /// A billing page, when the reading names one (https only).
    public var billingURL: URL?

    enum CodingKeys: String, CodingKey {
        case balance = "balance_usd", credits = "credits_usd", keyLimit = "key_limit_usd", keyRemaining = "key_remaining_usd"
        case spend, budget, days, topModels = "top_models", source, sourceLabel = "source_label", keys, piScan = "pi_scan"
        case billingStatus = "billing_status", observedAt = "observed_at", billingURL = "billing_url"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        func number(_ key: CodingKeys) -> Double? {
            guard let v = try? c.decodeIfPresent(Double.self, forKey: key), v.isFinite else { return nil }
            return v
        }
        balanceUSD = number(.balance)
        creditsUSD = number(.credits)
        keyLimitUSD = number(.keyLimit)
        keyRemainingUSD = number(.keyRemaining)
        if let s = try? c.nestedContainer(keyedBy: SpendKeys.self, forKey: .spend) {
            let value = Self.decodeSpend(s)
            spend = value == ApiSpend() ? nil : value
        }
        if let b = try? c.nestedContainer(keyedBy: BudgetKeys.self, forKey: .budget) {
            if let v = try? b.decodeIfPresent(Double.self, forKey: .monthly), v.isFinite, v > 0 { budgetUSD = v }
            budgetSource = (try? b.decodeIfPresent(String.self, forKey: .source)).flatMap { $0 }
        }
        let dayItems = (try? c.decode([Lossy<DayItem>].self, forKey: .days)) ?? []
        self.days = Array(dayItems.compactMap(\.value).map(\.day).suffix(30))
        let modelItems = (try? c.decode([Lossy<ModelItem>].self, forKey: .topModels)) ?? []
        topModels = modelItems.compactMap(\.value).compactMap(\.spend)
        source = try? c.decodeIfPresent(String.self, forKey: .source)
        sourceLabel = try? c.decodeIfPresent(String.self, forKey: .sourceLabel)
        estimated = (try? c.decode(String.self, forKey: .billingStatus)) == "not_verified"
        piScan = try? c.decodeIfPresent(ApiScan.self, forKey: .piScan)
        keys = ((try? c.decode([Lossy<ApiKeySpend>].self, forKey: .keys)) ?? []).compactMap(\.value)
        observedAt = (try? c.decodeIfPresent(String.self, forKey: .observedAt)).flatMap { $0 }
        billingURL = (try? c.decodeIfPresent(String.self, forKey: .billingURL)).flatMap { $0 }.flatMap(Presenter.statusURL)
    }

    enum SpendKeys: String, CodingKey {
        case today = "today_usd", week = "week_usd", month = "month_usd"
        case todayUnpriced = "today_unpriced", weekUnpriced = "week_unpriced", monthUnpriced = "month_unpriced"
    }
    static func decodeSpend(_ s: KeyedDecodingContainer<SpendKeys>) -> ApiSpend {
        func part(_ key: SpendKeys) -> Double? {
            guard let v = try? s.decode(Double.self, forKey: key), v.isFinite, v >= 0 else { return nil }
            return v
        }
        func count(_ key: SpendKeys) -> Int64? { try? s.decode(Int64.self, forKey: key) }
        return ApiSpend(todayUSD: part(.today), weekUSD: part(.week), monthUSD: part(.month),
                        todayUnpriced: count(.todayUnpriced), weekUnpriced: count(.weekUnpriced), monthUnpriced: count(.monthUnpriced))
    }
    private enum BudgetKeys: String, CodingKey { case monthly = "monthly_usd", source }

    /// One element that may be malformed: it decodes to nil instead of failing the list.
    private struct Lossy<T: Decodable>: Decodable {
        let value: T?
        init(from decoder: Decoder) throws { value = try? T(from: decoder) }
    }

    private struct DayItem: Decodable {
        var day: ApiDay
        enum Keys: String, CodingKey { case date, usd, requests, tokens, unpriced, piResponses = "pi_responses", mediaCalls = "media_calls" }
        init(from decoder: Decoder) throws {
            let d = try decoder.container(keyedBy: Keys.self)
            day = ApiDay(date: (try? d.decode(String.self, forKey: .date)) ?? "",
                         usd: (try? d.decodeIfPresent(Double.self, forKey: .usd)).flatMap { $0 },
                         requests: (try? d.decodeIfPresent(Int64.self, forKey: .requests)).flatMap { $0 },
                         tokens: try? d.decodeIfPresent(Int64.self, forKey: .tokens),
                         unpriced: try? d.decodeIfPresent(Int64.self, forKey: .unpriced),
                         piResponses: try? d.decodeIfPresent(Int64.self, forKey: .piResponses),
                         mediaCalls: try? d.decodeIfPresent(Int64.self, forKey: .mediaCalls))
        }
    }

    private struct ModelItem: Decodable {
        var spend: ApiModelSpend?
        enum Keys: String, CodingKey { case model, usd, requests, unpriced }
        init(from decoder: Decoder) throws {
            let m = try decoder.container(keyedBy: Keys.self)
            if let name = try? m.decode(String.self, forKey: .model), !name.isEmpty {
                spend = ApiModelSpend(model: name, usd: (try? m.decodeIfPresent(Double.self, forKey: .usd)).flatMap { $0 },
                                      requests: try? m.decodeIfPresent(Int64.self, forKey: .requests),
                                      unpriced: try? m.decodeIfPresent(Int64.self, forKey: .unpriced))
            }
        }
    }

    /// Where the figures come from, in the words the tile says.
    public var sourceNote: String? {
        switch source {
        case "openrouter-api": return "OpenRouter account"
        case "admin-cost-api": return "Provider cost API"
        case "local-meter": return sourceLabel ?? "Measured by Crossfeed"
        default: return nil
        }
    }
}
