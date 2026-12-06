// Crossfeed menu: the strip's More tab. Every tab is Shown (in the strip), In More (behind the strip's last tab) or Off.
// The old Other pools are rows of the More list, so Other is not a tab of its own any more.
import Foundation

/// One row of the More list: a tab (logo, name, its tightest window), or one pool that has no window of its own.
public struct MoreRow: Equatable, Identifiable {
    /// The tab id; `other:<pool>` for a pool of the old Other tab.
    public var id: String
    /// The tab the row opens (Other's rows all open "other", which lists those pools).
    public var tab: String
    public var title: String
    public var logo: ProviderLogo?
    public var used: Double?
    public var hot: Bool
    /// Rows of tabs can be dragged out to the strip or into another place; Other's rows stay where they are.
    public var movable: Bool
    public var money: String? = nil
}

extension Presenter {
    /// The rows of the More list, in More's own order, then the old Other pools. Add provider is drawn after them.
    public func moreRows(panel: PanelPrefs) -> [MoreRow] {
        let all = tabs
        let byID = Dictionary(uniqueKeysWithValues: all.map { ($0.id, $0) })
        var rows = panel.moreOrdered(all.map(\.id)).compactMap { id in
            let money = groups.first { $0.id == id }?.pools.first?.api.flatMap(meteredAmount)
            return byID[id].map { MoreRow(id: id, tab: id, title: $0.title, logo: $0.logo, used: $0.used, hot: $0.hot, movable: true, money: money) }
        }
        if panel.placement(of: "other") == .more, let other = groups.first(where: { $0.id == "other" }) {
            rows += other.pools.map { MoreRow(id: "other:" + $0.pool, tab: "other", title: $0.label ?? $0.name, logo: nil, used: nil, hot: false, movable: false) }
        }
        return rows
    }

    /// The strip: Overview, the tabs that are Shown in their order, then More while anything sits in it.
    public func stripTabs(panel: PanelPrefs) -> [TabModel] {
        let all = tabs
        let byID = Dictionary(uniqueKeysWithValues: all.map { ($0.id, $0) })
        let shown = panel.orderedTabs(all.map(\.id)).filter { panel.placement(of: $0) == .shown }.compactMap { byID[$0] }
        var strip = [TabModel(id: Presenter.overviewID, title: "Overview", logo: nil, used: nil, pace: .unknown, hot: false)] + shown
        if let more = moreTab(panel: panel, tabs: all) { strip.append(more) }
        return strip
    }

    /// The strip's last tab: the tightest window of what is behind it gives its bar.
    func moreTab(panel: PanelPrefs, tabs all: [TabModel]) -> TabModel? {
        let inMore = all.filter { panel.placement(of: $0.id) == .more }
        guard !inMore.isEmpty else { return nil }
        let tight = inMore.compactMap { tab in tab.used.map { (tab, $0) } }.max { $0.1 < $1.1 }
        return TabModel(id: PanelPrefs.moreID, title: "More", logo: nil, used: tight?.1,
                        pace: inMore.contains { $0.pace == .deficit } ? .deficit : (tight?.0.pace ?? .unknown), hot: inMore.contains { $0.hot })
    }

    /// Every tab that opens on its own (Overview, Shown, In More): where "Open on" may point and what Overview lists.
    public func openableTabs(panel: PanelPrefs) -> [TabModel] {
        let all = tabs
        let byID = Dictionary(uniqueKeysWithValues: all.map { ($0.id, $0) })
        return [TabModel(id: Presenter.overviewID, title: "Overview", logo: nil, used: nil, pace: .unknown, hot: false)]
            + panel.orderedTabs(all.map(\.id)).filter { panel.isTabVisible($0) }.compactMap { byID[$0] }
    }
}
