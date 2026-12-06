// Crossfeed menu: the More list (what sits behind the strip's last tab) and the Add provider tile and row.
import CrossfeedCore
import SwiftUI

/// The tabs in More, as a compact list: logo, name, the tightest window. A row opens its tab (the strip then marks More);
/// a row of a tab can be dragged onto the strip to bring it back, or onto another row to take its place.
struct MoreListView: View {
    @ObservedObject var state: MenuState

    var body: some View {
        let rows = state.moreRows
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("More").font(CF.face(16, .semibold))
                Spacer(minLength: 4)
                RefreshButton(state: state)
                ThemeToggleButton(state: state)
                HeaderButton(symbol: "slider.horizontal.3", label: "Settings", control: .settings, state: state)
            }
            .padding(.leading, 16).padding(.trailing, 10).padding(.top, 4).padding(.bottom, 8)
            VStack(spacing: 0) {
                ForEach(Array(rows.enumerated()), id: \.element.id) { index, row in
                    if index > 0 { Rectangle().fill(CF.rule).frame(height: 0.5).padding(.leading, 40) }
                    MoreRowView(row: row, show: state.panel.show, state: state)
                }
                if !rows.isEmpty { Rectangle().fill(CF.rule).frame(height: 0.5).padding(.leading, 40) }
                AddProviderRow(state: state)
            }
            .padding(.horizontal, 4).padding(.vertical, 4)
            .background(RoundedRectangle(cornerRadius: 8).fill(CF.tile))
            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(CF.tileEdge, lineWidth: 0.5))
            .padding(.horizontal, 8).padding(.bottom, 10)
        }
    }
}

struct MoreRowView: View {
    let row: MoreRow
    let show: PanelPrefs.Show
    @ObservedObject var state: MenuState
    @State private var hovering = false

    private var figureText: String? {
        if let money = row.money { return money }
        guard let used = row.used else { return nil }
        let value = show == .left ? 100 - used : used
        return "\(Int(min(100, max(0, value)).rounded()))%"
    }

    var body: some View {
        HStack(spacing: 10) {
            Group {
                if let logo = row.logo { ProviderMark(logo: logo, size: 16) }
                else { Image(systemName: "ellipsis").font(.system(size: 12, weight: .semibold)).foregroundStyle(CF.quiet) }
            }
            .frame(width: 18, height: 18)
            Text(row.title).font(CF.face(13, .medium)).lineLimit(1)
            Spacer(minLength: 4)
            if let figureText {
                Text(figureText).font(CF.face(12, .medium)).monospacedDigit()
                    .foregroundStyle(row.hot ? CF.humanText : CF.quiet)
            }
            Image(systemName: "chevron.right").font(.system(size: 9, weight: .semibold)).foregroundStyle(CF.faint)
        }
        .padding(.horizontal, 8).frame(minHeight: 34)
        .background(RoundedRectangle(cornerRadius: 6).fill(hovering ? CF.hover : Color.clear))
        .overlay(alignment: .top) {
            if state.dropTile == row.id && state.draggedTile != row.id {
                Capsule().fill(CF.machine).frame(height: 2).padding(.horizontal, 6).allowsHitTesting(false).accessibilityHidden(true)
            }
        }
        .opacity(state.draggedTile == row.id ? 0.5 : 1)
        .background(GeometryReader { geo in
            Color.clear.preference(key: TileFrames.self, value: [row.id: geo.frame(in: .named(MenuMetrics.space))])
        })
        .contentShape(Rectangle())
        .onHover { hovering = $0 }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(row.title + (figureText.map { ", \($0) " + (row.money != nil ? "today" : (show == .left ? "left" : "used")) } ?? ""))
        .accessibilityAddTraits(.isButton)
        .accessibilityAction(named: "Open") { state.onSelect(row.id) }
        .accessibilityAction(named: "Move to the strip") {
            if row.movable, let first = state.stripTabs.dropFirst().first(where: { $0.id != PanelPrefs.moreID }) { state.onReorder(row.id, first.id) }
        }
    }
}

/// The last row of the More list: Add provider opens the console's form.
struct AddProviderRow: View {
    @ObservedObject var state: MenuState
    @State private var hovering = false

    var body: some View {
        Button { state.onControl(.addProvider) } label: {
            HStack(spacing: 10) {
                Image(systemName: "plus").font(.system(size: 12, weight: .semibold)).foregroundStyle(CF.quiet).frame(width: 18, height: 18)
                Text("Add provider").font(CF.face(13, .medium)).foregroundStyle(CF.quiet).lineLimit(1)
                Spacer(minLength: 4)
                Image(systemName: "arrow.up.right").font(.system(size: 9, weight: .semibold)).foregroundStyle(CF.faint)
            }
            .padding(.horizontal, 8).frame(minHeight: 34)
            .background(RoundedRectangle(cornerRadius: 6).fill(hovering ? CF.hover : Color.clear))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain).routed(.addProvider).onHover { hovering = $0 }
        .accessibilityLabel("Add provider")
        .accessibilityAddTraits(.isLink)
    }
}

/// The last tile of Overview: quiet, dashed edge, "+ Add provider". It opens the console's form in the browser.
struct AddProviderTile: View {
    @ObservedObject var state: MenuState
    @State private var hovering = false

    var body: some View {
        Button { state.onControl(.addProvider) } label: {
            HStack(spacing: 6) {
                Image(systemName: "plus").font(.system(size: 11, weight: .semibold))
                Text("Add provider").font(CF.face(13, .medium))
                Image(systemName: "arrow.up.right").font(.system(size: 9, weight: .semibold)).foregroundStyle(CF.faint)
            }
            .foregroundStyle(hovering ? CF.ink : CF.quiet)
            .frame(maxWidth: .infinity, minHeight: 36)
            .background(RoundedRectangle(cornerRadius: 8).fill(hovering ? CF.hover : Color.clear))
            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(CF.ruleStrong.opacity(0.55), style: StrokeStyle(lineWidth: 1, dash: [4, 3])))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain).routed(.addProvider).onHover { hovering = $0 }
        .accessibilityLabel("Add provider")
        .accessibilityAddTraits(.isLink)
    }
}
