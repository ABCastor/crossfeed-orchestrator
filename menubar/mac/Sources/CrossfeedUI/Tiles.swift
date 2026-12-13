// Crossfeed menu: the B+ tile parts. Every tile is a rounded white card on the sunk panel; the parts (limit row,
// resets, tokens, policy, credits, links, plugin rows) are the same wherever they appear.
import CrossfeedCore
import SwiftUI

/// The card: opaque tile colour (so a lifted tile covers what it passes over), a hairline edge, 8 pt corners.
struct TileChrome<Content: View>: View {
    var vertical: CGFloat = 10
    @ViewBuilder let content: Content

    var body: some View {
        content
            .padding(.horizontal, 12).padding(.vertical, vertical)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .background(RoundedRectangle(cornerRadius: 8).fill(CF.tile))
            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(CF.tileEdge, lineWidth: 0.5))
    }
}

/// Text in the figure style: tabular digits.
func figure(_ text: String, size: CGFloat = 13, weight: CF.Weight = .semibold) -> Text {
    Text(text).font(CF.face(size, weight)).monospacedDigit()
}

struct Triangle: Shape {
    func path(in rect: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: rect.midX, y: rect.minY))
        p.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY))
        p.addLine(to: CGPoint(x: rect.minX, y: rect.maxY))
        p.closeSubpath()
        return p
    }
}

/// The pace word with its mark: a terracotta triangle for deficit, an olive dot for surplus.
struct PaceWordView: View {
    let pace: PaceWord

    var body: some View {
        HStack(spacing: 5) {
            switch pace.kind {
            case .deficit: Triangle().fill(CF.human).frame(width: 7, height: 6)
            case .surplus: Circle().fill(CF.between).frame(width: 6, height: 6)
            case .onPace: Circle().fill(CF.machine).frame(width: 6, height: 6)
            }
            Text(pace.text).font(CF.face(12)).monospacedDigit()
                .foregroundStyle(pace.kind == .deficit ? CF.humanText : CF.quiet).lineLimit(1).fixedSize()
        }
        .accessibilityElement(children: .combine)
    }
}

/// A window: the figure where the eye lands, the window named top right, the bar, then the pace.
struct LimitRowView: View {
    let line: LimitLine
    /// A click on the row goes to the provider's section of the console.
    var usagePool: String??

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                figure(line.figure).foregroundStyle(line.hot ? CF.humanText : CF.ink).fixedSize()
                Spacer(minLength: 0)
                (Text(line.window).font(CF.face(12, .medium)).foregroundColor(CF.ink)
                    + Text(" · " + line.resets).font(CF.face(12)).foregroundColor(CF.quiet))
                    .monospacedDigit().lineLimit(1).minimumScaleFactor(0.8).truncationMode(.tail)
            }
            .frame(minHeight: 17)
            PaceBar(model: line.bar, label: line.accessibility).padding(.top, 5).padding(.bottom, 4)
            if line.pace != nil || line.runsOut != nil || line.held > 0 {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    if let pace = line.pace { PaceWordView(pace: pace) }
                    Spacer(minLength: 0)
                    if let runs = line.runsOut {
                        Text(runs).font(CF.face(12)).monospacedDigit().foregroundStyle(CF.humanText).lineLimit(1).fixedSize()
                    } else if let held = line.heldText {
                        Text(held).font(CF.face(12, .medium)).monospacedDigit().foregroundStyle(CF.betweenText).lineLimit(1).fixedSize()
                    }
                }
                .frame(minHeight: 16)
            }
            if let split = line.splitLine {
                HStack(spacing: 5) {
                    Circle().fill(CF.other).frame(width: 6, height: 6)
                    Text(split).font(CF.face(11)).monospacedDigit().foregroundStyle(CF.quiet).lineLimit(1).minimumScaleFactor(0.8)
                }
                .padding(.top, 2)
            }
        }
        .contentShape(Rectangle())
        .routedIf(usagePool.map { .at("limit:" + line.id, .usage($0)) })
        .accessibilityElement(children: .combine)
    }
}

struct LimitsTile: View {
    let groups: [LimitGroup]
    let notMetered: [String]
    var usagePool: String?

    var body: some View {
        TileChrome {
            if !notMetered.isEmpty {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Not metered").font(CF.face(13, .medium))
                    Text(notMetered.joined(separator: " · ")).font(CF.face(12)).foregroundStyle(CF.quiet)
                        .fixedSize(horizontal: false, vertical: true)
                }
            } else {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(groups.enumerated()), id: \.element.id) { index, group in
                        VStack(alignment: .leading, spacing: group.title != nil && group.lines.isEmpty ? 0 : 12) {
                            if index > 0 { Rectangle().fill(CF.rule).frame(height: 1).padding(.bottom, 0) }
                            if let title = group.title {
                                (Text(title).font(CF.face(12, .semibold)).foregroundColor(CF.quiet)
                                    + Text(group.note.map { " · " + $0 } ?? "").font(CF.face(12)).foregroundColor(CF.quiet))
                            }
                            ForEach(group.lines) { line in LimitRowView(line: line, usagePool: .some(usagePool)) }
                        }
                        .padding(.top, index > 0 ? 12 : 0)
                    }
                }
            }
        }
    }
}

// MARK: Resets

struct PrimaryButton: View {
    let title: String
    let control: MenuControl
    var primary = false
    var disabled = false
    @ObservedObject var state: MenuState
    @State private var hovering = false

    var body: some View {
        Button { state.onControl(control) } label: {
            Text(title).font(CF.face(12, primary ? .semibold : .medium)).lineLimit(1)
                .foregroundStyle(primary ? Color.white : CF.ink)
                .padding(.horizontal, primary ? 12 : 9).frame(height: primary ? 24 : 22)
                .background(RoundedRectangle(cornerRadius: 6).fill(primary ? CF.machine : (hovering ? CF.buttonHover : CF.button)))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain).routed(control).onHover { hovering = $0 }
        .disabled(disabled)
        .accessibilityLabel(title)
    }
}

struct ResetsTile: View {
    let rows: [ResetRow]
    @ObservedObject var state: MenuState

    var body: some View {
        TileChrome {
            VStack(alignment: .leading, spacing: 4) {
                Text("Resets").font(CF.face(12, .semibold)).foregroundStyle(CF.quiet)
                ForEach(rows) { row in
                    if let flow = state.resetFlow, flow.key == row.id {
                        switch flow.phase {
                        case .confirm: confirm(row)
                        case .running: line(row) { Text("Using…").font(CF.face(12)).foregroundStyle(CF.quiet) }
                        case .done(let left):
                            line(row) { Text("Used. Left: \(left)").font(CF.face(12)).monospacedDigit().foregroundStyle(CF.quiet) }
                        case .failed(let why):
                            line(row) { Text(why).font(CF.face(12)).foregroundStyle(CF.humanText).lineLimit(2).multilineTextAlignment(.trailing) }
                        }
                    } else {
                        line(row) {
                            if let until = row.until { Text("until " + until).font(CF.face(12)).monospacedDigit().foregroundStyle(CF.quiet).lineLimit(1) }
                            if row.canUse { PrimaryButton(title: "Use", control: .resetAsk(row.id), state: state) }
                        }
                    }
                }
            }
        }
    }

    private func line<Trailing: View>(_ row: ResetRow, @ViewBuilder trailing: () -> Trailing) -> some View {
        HStack(spacing: 6) {
            Text("🎟️").font(.system(size: 13)).frame(width: 16)
            Text(row.name).font(CF.face(13, .medium)).lineLimit(1).fixedSize()
            if row.next {
                Text("Next").font(CF.face(10, .semibold)).foregroundStyle(CF.machineText).padding(.horizontal, 4).frame(height: 16)
                    .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(CF.machineText.opacity(0.45), lineWidth: 1))
            }
            Spacer(minLength: 4)
            trailing()
        }
        .frame(minHeight: 24)
        .accessibilityElement(children: .contain)
    }

    private func confirm(_ row: ResetRow) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            (Text(row.ask).font(CF.face(13, .medium)) + Text("\n") + Text("This can't be undone.").font(CF.face(12)).foregroundColor(CF.quiet))
                .fixedSize(horizontal: false, vertical: true)
            if let effect = row.effect {
                Text(effect).font(CF.face(12)).monospacedDigit().foregroundStyle(CF.quiet).fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 6) {
                Spacer(minLength: 0)
                PrimaryButton(title: "Cancel", control: .resetCancel, state: state)
                PrimaryButton(title: "Use", control: .resetUse(row.id), primary: true, state: state)
            }
            .padding(.top, 6)
        }
        .padding(.horizontal, 12).padding(.vertical, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(CF.surface))
        .padding(.horizontal, -4)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(row.ask + " This can't be undone.")
    }
}

// MARK: Tokens, credits

struct TokensTile: View {
    let tokens: TokensModel
    let tab: String
    let tile: String
    @ObservedObject var state: MenuState
    var title: String?

    private var label: some View {
        (figure(tokens.today).foregroundColor(CF.ink) + Text(tokens.caption).font(CF.face(12)).foregroundColor(CF.quiet))
            .lineLimit(1).fixedSize()
    }

    private var series: String { "\(tokens.metric.title) per day, last \(tokens.days.count) days" }

    var body: some View {
        TileChrome {
            VStack(alignment: .leading, spacing: 6) {
                if let title { Text(title).font(CF.face(12, .semibold)).foregroundStyle(CF.quiet) }
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 8) {
                        label; Spacer(minLength: 0)
                        if !tokens.days.isEmpty { Sparkline(days: tokens.days, width: tokens.days.count > 14 ? 76 : 52, label: series) }
                    }
                    VStack(alignment: .leading, spacing: 6) {
                        label
                        if !tokens.days.isEmpty { Sparkline(days: tokens.days, width: nil, label: series) }
                    }
                    // A half tile: the figure, then its caption on its own line, never wider than the tile.
                    VStack(alignment: .leading, spacing: 2) {
                        figure(tokens.today).foregroundStyle(CF.ink).lineLimit(1).fixedSize()
                        Text(tokens.caption.trimmingCharacters(in: .whitespaces)).font(CF.face(12)).foregroundStyle(CF.quiet)
                            .lineLimit(1).minimumScaleFactor(0.85).truncationMode(.tail)
                        if !tokens.days.isEmpty { Sparkline(days: tokens.days, width: nil, label: series).padding(.top, 4) }
                    }
                }
            }
        }
        .accessibilityElement(children: .combine)
    }
}

struct CreditsTile: View {
    let credits: CreditsModel

    private var amount: some View {
        HStack(spacing: 6) {
            Text("🪙").font(.system(size: 13)).frame(width: 16)
            figure(credits.amount, weight: .medium).lineLimit(1).fixedSize()
        }
    }

    var body: some View {
        TileChrome {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 8) {
                    amount; Spacer(minLength: 0)
                    if let until = credits.until { Text(until).font(CF.face(12)).monospacedDigit().foregroundStyle(CF.quiet).lineLimit(1).fixedSize() }
                }
                VStack(alignment: .leading, spacing: 3) {
                    amount
                    if let until = credits.until { Text(until).font(CF.face(12)).monospacedDigit().foregroundStyle(CF.quiet).padding(.leading, 22) }
                }
            }
        }
    }
}

// MARK: Policy

struct PolicyTile: View {
    let policy: PolicyModel
    @ObservedObject var state: MenuState
    let now: Date
    @State private var hovering = false

    private var level: String {
        state.edits.selection(for: policy.id, stored: policy.level)?.label ?? "Mixed"
    }

    var body: some View {
        TileChrome {
            VStack(alignment: .leading, spacing: 6) {
                Text("Spend policy").font(CF.face(12)).foregroundStyle(CF.quiet)
                Button { state.onControl(.policyOpen) } label: {
                    HStack {
                        Text(level).font(CF.face(12, .semibold))
                        Spacer(minLength: 0)
                        Image(systemName: state.policyOpen ? "chevron.up" : "chevron.up.chevron.down")
                            .font(.system(size: 9, weight: .semibold)).foregroundStyle(CF.quiet)
                    }
                    .padding(.leading, 10).padding(.trailing, 8).frame(height: 24)
                    .background(RoundedRectangle(cornerRadius: 6).fill(hovering ? CF.buttonHover : CF.button))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain).routed(.policyOpen).onHover { hovering = $0 }
                .accessibilityLabel("Spend policy").accessibilityValue(level)
                if state.policyOpen { PolicyControl(policy: policy, state: state, now: now, showsTitle: false).padding(.top, 2) }
            }
        }
    }
}

// MARK: Links

/// "Usage and cost ↗", "Status ↗", "Console ↗": the places the menu sends you, last on every tab.
struct LinksTile: View {
    let links: [LinkItem]
    @ObservedObject var state: MenuState

    private func control(_ link: LinkItem) -> MenuControl {
        switch link.kind {
        case .usage(let pool): return .usage(pool)
        case .status(let url), .billing(let url): return .openURL(url)
        case .console: return .console
        }
    }

    var body: some View {
        TileChrome(vertical: 9) {
            HStack(spacing: 8) {
                ForEach(Array(links.enumerated()), id: \.element.id) { index, link in
                    if index > 0 { Spacer(minLength: 0) }
                    LinkLabel(title: link.title, control: .at("link:" + link.id, linkTarget(link)), state: state)
                }
            }
        }
    }

    private func linkTarget(_ link: LinkItem) -> LinkTarget {
        switch link.kind {
        case .usage(let pool): return .usage(pool)
        case .status(let url), .billing(let url): return .url(url)
        case .console: return .console
        }
    }
}

struct LinkLabel: View {
    let title: String
    let control: MenuControl
    @ObservedObject var state: MenuState
    @State private var hovering = false

    var body: some View {
        Button { state.onControl(control) } label: {
            HStack(spacing: 4) {
                Text(title).font(CF.face(12, .medium))
                Image(systemName: "arrow.up.right").font(.system(size: 9, weight: .semibold))
            }
            .foregroundStyle(CF.machineText).opacity(hovering ? 0.75 : 1)
            .frame(minHeight: 20).contentShape(Rectangle())
        }
        .buttonStyle(.plain).routed(control).onHover { hovering = $0 }
        .accessibilityAddTraits(.isLink)
    }
}

// MARK: Plugins

/// A plugin's tile document, drawn with the same parts as the built-ins.
struct PluginTile: View {
    let entry: PluginEntry
    let show: PanelPrefs.Show
    @ObservedObject var state: MenuState

    var body: some View {
        TileChrome {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 6) {
                    Text(entry.doc.title).font(CF.face(12, .semibold)).foregroundStyle(CF.quiet).lineLimit(1)
                    if entry.doc.status != .ok {
                        Circle().fill(entry.doc.status == .error ? CF.human : CF.between).frame(width: 6, height: 6)
                    }
                    Spacer(minLength: 0)
                }
                ForEach(Array(entry.doc.rows.enumerated()), id: \.offset) { _, row in rowView(row) }
            }
        }
    }

    @ViewBuilder private func rowView(_ row: PluginRow) -> some View {
        switch row.kind {
        case .bar(let used, let pace, let window, let resetsAt):
            let line = pluginLine(row.label, used: used, pace: pace, window: window, resetsAt: resetsAt)
            LimitRowView(line: line)
        case .value(let value, let tone):
            HStack(alignment: .firstTextBaseline) {
                Text(row.label).font(CF.face(13)).lineLimit(1)
                Spacer(minLength: 4)
                figure(value).foregroundStyle(tone == .error ? CF.humanText : (tone == .warn ? CF.betweenText : CF.ink)).lineLimit(1)
            }
            .accessibilityElement(children: .combine)
        case .sparkline(let values, let today):
            HStack(alignment: .center) {
                (figure(today ?? "", size: 13).foregroundColor(CF.ink) + Text((today == nil ? "" : " ") + row.label).font(CF.face(12)).foregroundColor(CF.quiet))
                    .lineLimit(1)
                Spacer(minLength: 4)
                Sparkline(days: values.map { Int64($0) })
            }
            .accessibilityElement(children: .combine)
        case .text:
            Text(row.label).font(CF.face(12)).foregroundStyle(CF.quiet).fixedSize(horizontal: false, vertical: true)
        case .link(let url):
            LinkLabel(title: row.label, control: .openURL(url), state: state)
        }
    }

    private func pluginLine(_ label: String, used: Double, pace: Double?, window: String?, resetsAt: String?) -> LimitLine {
        let full = used >= 99.5
        let delta = pace.map { used - $0 }
        let when = resetsAt.flatMap { Presenter.controlDate($0) }.flatMap { date in state.presenter?.whenText(date) }
        let word: PaceWord? = full ? nil : delta.map {
            abs($0) < 1 ? PaceWord(text: "on pace", kind: .onPace)
                : PaceWord(text: "\(Int(abs($0).rounded()))% \($0 > 0 ? "deficit" : "surplus")", kind: $0 > 0 ? .deficit : .surplus)
        }
        let figureText = full ? "Used up" : (show == .used ? "\(Int(used.rounded()))% used" : "\(Int((100 - used).rounded()))% left")
        let name = [label, window].compactMap { $0 }.joined(separator: " ")
        return LimitLine(id: label, figure: figureText, hot: full || used >= 90, window: name,
                         resets: when.map { "resets " + $0 } ?? "", bar: PaceBarModel.make(used: used, elapsed: full ? nil : pace, show: show, full: full),
                         pace: word, runsOut: nil, used: used, full: full)
    }
}

// MARK: Crossfeed Chat

struct ChatUsageReading: View {
    let chat: ChatUsageModel
    let show: PanelPrefs.Show

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            if let pro = chat.pro {
                VStack(alignment: .leading, spacing: 5) {
                    HStack(alignment: .firstTextBaseline, spacing: 5) {
                        Text(pro.title).font(CF.face(12, .semibold))
                        Spacer(minLength: 0)
                        figure(pro.figure, size: 12).foregroundStyle(pro.hot ? CF.humanText : CF.ink)
                    }
                    PaceBar(model: pro.bar(show: show), height: 5, label: "\(pro.figure), estimated allowance", fill: pro.hot ? CF.human : CF.machine)
                    Label("Estimated allowance", systemImage: "info.circle").font(CF.face(11)).foregroundStyle(CF.quiet)
                }
                .help(pro.note)
                .accessibilityElement(children: .combine)
                .accessibilityHint(pro.note)
            }
            Text(chat.summary).font(CF.face(12)).monospacedDigit().foregroundStyle(CF.quiet)
        }
    }
}

struct ChatUsageTile: View {
    let chat: ChatUsageModel
    let show: PanelPrefs.Show
    @State private var hovered: Int?

    var body: some View {
        TileChrome {
            VStack(alignment: .leading, spacing: 8) {
                ChatUsageReading(chat: chat, show: show)
                if !chat.days.isEmpty {
                    HStack {
                        Text("Last \(chat.days.count) days")
                        Spacer()
                        if let hovered, chat.days.indices.contains(hovered) {
                            let count = chat.days[hovered]
                            let daysAgo = chat.days.count - hovered - 1
                            Text((daysAgo == 0 ? "Today" : "\(daysAgo)d ago") + " · \(count.formatted()) \(chat.unit(Int(count)))")
                                .monospacedDigit()
                        }
                    }.font(CF.face(11)).foregroundStyle(CF.quiet)
                    HStack(alignment: .top, spacing: 5) {
                        VStack(alignment: .trailing, spacing: 4) {
                            Text(max(chat.days.max() ?? 1, 1).formatted())
                            Spacer(minLength: 0)
                            Text("0")
                        }.font(CF.face(10)).foregroundStyle(CF.quiet).frame(height: 32)
                        Sparkline(days: chat.days, width: nil, height: 32, label: chat.chartLabel)
                            .overlay {
                                HStack(spacing: 0) {
                                    ForEach(chat.days.indices, id: \.self) { index in
                                        Rectangle().fill(.clear).contentShape(Rectangle()).onHover { inside in
                                            if inside { hovered = index }
                                            else if hovered == index { hovered = nil }
                                        }
                                    }
                                }.accessibilityHidden(true)
                            }
                    }
                    Text("Today").font(CF.face(11)).foregroundStyle(CF.machineText).frame(maxWidth: .infinity, alignment: .trailing)
                }
            }
        }
    }
}

// MARK: Overview

struct ProviderCardTile: View {
    let card: ProviderCard
    @ObservedObject var state: MenuState

    /// "1" resets in hand; "1 held" when the window the card shows holds one (the pace word stays where it is).
    private var ticketWords: String {
        let held = card.line?.held ?? 0
        return held > 0 ? "\(held) held" : "\(card.tickets)"
    }

    var body: some View {
        if let chat = card.chat {
            Button { state.onControl(.openTab(card.id)) } label: {
                TileChrome(vertical: 8) {
                    VStack(alignment: .leading, spacing: 7) {
                        HStack(spacing: 7) {
                            if let logo = card.logo { ProviderMark(logo: logo, size: 16) }
                            Text(card.title).font(CF.face(13, .semibold))
                        }
                        ChatUsageReading(chat: chat, show: state.panel.show)
                    }
                }
            }
            .buttonStyle(.plain).routed(.openTab(card.id))
        } else {
            standardCard
        }
    }

    private var standardCard: some View {
        Button { state.onControl(.openTab(card.id)) } label: {
            TileChrome(vertical: 8) {
                VStack(alignment: .leading, spacing: 0) {
                    HStack(alignment: .center, spacing: 7) {
                        if let logo = card.logo { ProviderMark(logo: logo, size: 16) }
                        Text(card.title).font(CF.face(13, .semibold)).lineLimit(1)
                        if card.tickets > 0 {
                            HStack(spacing: 3) {
                                Text("🎟️").font(.system(size: 12))
                                Text(ticketWords).font(CF.face(12, .medium)).monospacedDigit().foregroundStyle(CF.betweenText)
                            }
                            .accessibilityLabel("\(card.tickets) limit resets held")
                        }
                        Spacer(minLength: 4)
                        figure(card.line?.figure ?? "Not read").foregroundStyle(card.line?.hot == true ? CF.humanText : CF.ink).fixedSize()
                    }
                    .frame(minHeight: 17)
                    if let line = card.line {
                        PaceBar(model: line.bar, height: 5, label: line.accessibility).padding(.top, 5).padding(.bottom, 4)
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            (Text(line.window).font(CF.face(12, .medium)).foregroundColor(CF.ink)
                                + Text(" · " + line.resets).font(CF.face(12)).foregroundColor(CF.quiet))
                                .monospacedDigit().lineLimit(1).minimumScaleFactor(0.8).truncationMode(.tail)
                            Spacer(minLength: 0)
                            if let pace = line.pace, !line.full { PaceWordView(pace: pace) }
                        }
                        .frame(minHeight: 16)
                        if let split = line.splitLine {
                            HStack(spacing: 5) {
                                Circle().fill(CF.other).frame(width: 6, height: 6)
                                Text(split).font(CF.face(11)).monospacedDigit().foregroundStyle(CF.quiet).lineLimit(1).minimumScaleFactor(0.8)
                            }
                            .padding(.top, 2)
                        }
                    } else {
                        Capsule().fill(CF.track).frame(height: 5).padding(.top, 5)
                    }
                    if let also = card.also {
                        Text(also).font(CF.face(12)).monospacedDigit().foregroundStyle(CF.humanText)
                            .lineLimit(1).minimumScaleFactor(0.8).truncationMode(.tail).padding(.top, 3)
                    }
                }
            }
        }
        .buttonStyle(.plain).routed(.openTab(card.id))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(card.title), " + (card.line?.accessibility ?? "not read") + (card.also.map { ". " + $0 } ?? ""))
        .accessibilityAddTraits(.isButton)
    }
}

struct RouteActivityTile: View {
    let usage: RouteUsage

    var body: some View {
        TileChrome {
            VStack(alignment: .leading, spacing: 5) {
                Text("Recorded jobs · \(usage.periodDays) days").font(CF.face(13, .semibold))
                ForEach(usage.rows) { row in
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(row.name).font(CF.face(12)).frame(maxWidth: .infinity, alignment: .leading)
                        Text(row.jobs.map { String($0) } ?? "Not read").font(CF.face(12)).monospacedDigit()
                    }.accessibilityElement(children: .combine)
                }
            }
        }
    }
}

struct SubscriptionsTile: View {
    let model: SubscriptionsModel

    var body: some View {
        TileChrome {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(model.rows) { row in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(row.name).font(CF.face(13)).lineLimit(1).frame(maxWidth: .infinity, alignment: .leading)
                        Text(row.share ?? "").font(CF.face(12)).foregroundStyle(CF.quiet).frame(width: 12)
                        Text(row.full ?? "").font(CF.face(12)).monospacedDigit().foregroundStyle(CF.quiet).frame(width: 44, alignment: .trailing)
                        Text(row.yours).font(CF.face(row.priced ? 13 : 12)).monospacedDigit()
                            .foregroundStyle(row.priced ? CF.ink : CF.quiet).lineLimit(1).frame(minWidth: 52, alignment: .trailing)
                    }
                    .frame(minHeight: 17)
                    .accessibilityElement(children: .combine)
                }
                if let total = model.total {
                    Rectangle().fill(CF.rule).frame(height: 1).padding(.top, 3)
                    HStack(alignment: .firstTextBaseline) {
                        Text("You pay a month").font(CF.face(13, .semibold))
                        Spacer(minLength: 4)
                        Text(total).font(CF.face(13, .semibold)).monospacedDigit()
                    }
                    .padding(.top, 3).accessibilityElement(children: .combine)
                }
            }
        }
    }
}

struct RenewalsTile: View {
    let rows: [RenewalRow]

    var body: some View {
        TileChrome {
            VStack(alignment: .leading, spacing: 4) {
                Text("Subscription renewals").font(CF.face(12, .semibold)).foregroundStyle(CF.quiet)
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(rows.enumerated()), id: \.element.id) { index, row in
                        HStack(alignment: .center, spacing: 8) {
                            ZStack {
                                VStack(spacing: 0) {
                                    Rectangle().fill(index == 0 ? Color.clear : CF.rule).frame(width: 1)
                                    Rectangle().fill(index == rows.count - 1 ? Color.clear : CF.rule).frame(width: 1)
                                }
                                Circle().fill(row.soon ? CF.human : CF.machine).frame(width: 5, height: 5)
                            }
                            .frame(width: 7, height: 24)
                            HStack(spacing: 5) {
                                if let logo = row.logo { ProviderMark(logo: logo, size: 14) }
                                Text(row.name).font(CF.face(12, .medium)).lineLimit(1).truncationMode(.tail)
                                if let price = row.priceText {
                                    Text(price).font(CF.face(11)).monospacedDigit().foregroundStyle(CF.quiet).fixedSize()
                                }
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                            Text("\(row.dateText) · \(row.inText)")
                                .font(CF.face(12, row.soon ? .medium : .regular)).monospacedDigit()
                                .foregroundStyle(row.soon ? CF.humanText : CF.quiet)
                                .lineLimit(1).fixedSize()
                        }
                        .frame(minHeight: 24)
                        .accessibilityElement(children: .combine)
                    }
                }
            }
        }
    }
}
