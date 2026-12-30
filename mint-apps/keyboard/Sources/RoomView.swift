// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window: the keyboard in the middle, and under it one of three things: the shelf, what the keyboard is built of, or a single key.

import SwiftUI

enum Ink {
    static let ground = Color(red: 0.072, green: 0.086, blue: 0.086), side = Color(red: 0.098, green: 0.115, blue: 0.114)
    static let mint = Color(nsColor: Look.mint), text = Color.white.opacity(0.94), soft = Color.white.opacity(0.62), faint = Color.white.opacity(0.4), line = Color.white.opacity(0.08)
    static let onMint = Color(red: 0.02, green: 0.13, blue: 0.09)
}
/// One value a view keeps for itself.
final class Kept<T>: ObservableObject { @Published var it: T; init(_ it: T) { self.it = it } }

private struct Drawn: NSViewRepresentable {
    let view: BoardView
    func makeNSView(context: Context) -> BoardView { view }
    func updateNSView(_ view: BoardView, context: Context) {}
}

struct RoomView: View {
    static let size = CGSize(width: 1000, height: 742)
    @ObservedObject var room: Room
    var height = Self.size.height
    /// Lower on a small screen: what doesn't fit under the keyboard scrolls then.
    static func height(on screen: CGFloat?) -> CGFloat { min(size.height, max(560, screen ?? size.height)) }
    @StateObject private var aimed = Kept(false)
    @Namespace private var slides
    @Environment(\.accessibilityReduceMotion) private var calm

    var body: some View {
        VStack(spacing: 0) {
            top.frame(height: 52)
            stage.frame(height: 414)
            Group {
                switch room.tab {
                case .shelf: ShelfView(room: room)
                case .build: whole(BuildView(room: room))
                case .keys: whole(KeyView(room: room))
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Ink.side)
            .overlay(alignment: .top) { Ink.line.frame(height: 1) }
        }
        .frame(width: Self.size.width, height: height)
        .foregroundColor(Ink.text)
        .background(background)
        .overlay(alignment: .bottom) { complaint }
        .overlay { if aimed.it { RoundedRectangle(cornerRadius: 14).strokeBorder(Ink.mint, lineWidth: 3).padding(4).allowsHitTesting(false) } }
        .onDrop(of: [.fileURL], isTargeted: $aimed.it) { Drops.files($0) { room.dropped($0) } }
        .animation(calm ? nil : .easeOut(duration: 0.2), value: room.trouble)
    }

    @ViewBuilder private func whole(_ page: some View) -> some View {
        if height < Self.size.height { ScrollView { page.frame(height: Self.size.height - 466) } } else { page }
    }
    /// The colour of the light under the keys, very faint, over the whole upper part.
    private var background: some View {
        let light = Color(nsColor: room.state.paint.light.color())
        return ZStack {
            Ink.ground
            RadialGradient(colors: [light.opacity(0.16), .clear], center: UnitPoint(x: 0.5, y: 0.3), startRadius: 40, endRadius: 620)
        }
        .animation(calm ? nil : .easeInOut(duration: 0.6), value: room.state.paint.id)
    }

    private var top: some View {
        ZStack {
            HStack {
                Text("Mint Keyboard").font(.system(size: 13, weight: .semibold)).foregroundColor(Ink.soft).padding(.leading, 90)
                Spacer()
                Volume(room: room)
                Button { room.say(["settings": true]) } label: { Image(systemName: "gearshape").font(.system(size: 14)).frame(width: 30, height: 30).contentShape(Rectangle()) }
                    .buttonStyle(.plain).foregroundColor(Ink.soft).help("When it keeps quiet, shortcuts and more").accessibilityLabel("Settings").padding(.trailing, 14)
            }
            HStack(spacing: 2) {
                ForEach(Room.Tab.allCases, id: \.self) { tab in
                    Button { withAnimation(calm ? nil : .spring(response: 0.32, dampingFraction: 0.82)) { room.tab = tab } } label: {
                        Text(tab.rawValue).font(.system(size: 12.5, weight: .medium)).foregroundColor(room.tab == tab ? Ink.onMint : Ink.soft).frame(width: 96, height: 28)
                            .background { if room.tab == tab { Capsule().fill(Ink.mint).matchedGeometryEffect(id: "tab", in: slides) } }.contentShape(Capsule())
                    }
                    .buttonStyle(.plain).accessibilityAddTraits(room.tab == tab ? .isSelected : [])
                }
            }
            .padding(3).background(Capsule().fill(Color.white.opacity(0.07)))
        }
    }

    private var stage: some View {
        VStack(spacing: 0) {
            HStack(spacing: 14) {
                arrow("chevron.left", "The one before", -1)
                VStack(spacing: 1) {
                    Text(room.state.now.name).font(.system(size: 21, weight: .semibold)).contentTransition(.opacity)
                    Text(under).font(.system(size: 12)).foregroundColor(room.quiet.isEmpty ? Ink.soft : .orange).lineLimit(1)
                }
                .frame(width: 420)
                .animation(calm ? nil : .easeOut(duration: 0.2), value: room.state.board)
                arrow("chevron.right", "The next one", 1)
            }
            .frame(height: 46)
            Drawn(view: room.drawing).frame(width: BoardView.size.width, height: BoardView.size.height)
        }
    }
    private var under: String {
        if room.state.silent { return "Sounds are off. The speaker at the top turns them on." }
        if !room.quiet.isEmpty { return room.quiet }
        return room.state.now.about
    }
    private func arrow(_ symbol: String, _ words: String, _ by: Int) -> some View {
        Button { room.step(by) } label: { Image(systemName: symbol).font(.system(size: 13, weight: .semibold)).foregroundColor(Ink.soft).frame(width: 32, height: 32).background(Circle().fill(Color.white.opacity(0.07))).contentShape(Circle()) }
            .buttonStyle(Press()).help(words).accessibilityLabel(words)
    }
    @ViewBuilder private var complaint: some View {
        if let words = room.trouble {
            Text(words).font(.system(size: 12.5, weight: .medium)).multilineTextAlignment(.center).padding(.horizontal, 18).padding(.vertical, 11).frame(maxWidth: 560)
                .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(room.isGood ? Color(red: 0.15, green: 0.25, blue: 0.22) : Color(red: 0.32, green: 0.17, blue: 0.13))).padding(.bottom, 18).transition(.opacity)
        }
    }
}

/// Buttons that give a little when pressed.
struct Press: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) private var calm
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.scaleEffect(configuration.isPressed && !calm ? 0.95 : 1).opacity(configuration.isPressed ? 0.8 : 1)
            .animation(calm ? nil : .spring(response: 0.22, dampingFraction: 0.6), value: configuration.isPressed)
    }
}

private struct Volume: View {
    @ObservedObject var room: Room
    var body: some View {
        HStack(spacing: 8) {
            Button { room.edit { $0.silent.toggle() } } label: {
                Image(systemName: room.state.silent ? "speaker.slash.fill" : "speaker.wave.2.fill").font(.system(size: 13)).foregroundColor(room.state.silent ? .orange : Ink.mint).frame(width: 26, height: 28).contentShape(Rectangle())
            }
            .buttonStyle(.plain).help(room.state.silent ? "Turn the sounds on" : "Turn the sounds off").accessibilityLabel("Sounds").accessibilityValue(room.state.silent ? "off" : "on")
            Bar(value: room.state.level, low: 0.05, label: "Volume", words: "\(Int((room.state.level * 100).rounded())) percent", set: { level in room.edit { $0.level = level } }, done: { room.say(["demo": true]) })
                .frame(width: 110).opacity(room.state.silent ? 0.4 : 1).disabled(room.state.silent)
        }
    }
}

/// A slider in Mint's look. `middle`: it fills from the middle, for things that go both ways.
struct Bar: View {
    var value: Double, low = 0.0, high = 1.0, middle = false, label: String, words: String
    let set: (Double) -> Void
    var done: () -> Void = {}
    @Environment(\.isEnabled) private var on

    var body: some View {
        GeometryReader { box in
            let wide = box.size.width - 14, part = CGFloat((value - low) / (high - low)), from = middle ? min(0.5, part) : 0, to = middle ? max(0.5, part) : part
            ZStack(alignment: .leading) {
                Capsule().fill(Color.white.opacity(0.13)).frame(height: 5)
                Capsule().fill(Ink.mint).frame(width: max(0, wide * (to - from)) + (middle ? 0 : 7), height: 5).offset(x: middle ? 7 + wide * from : 0)
                Circle().fill(.white).frame(width: 14, height: 14).shadow(color: .black.opacity(0.35), radius: 2, y: 1).offset(x: wide * part)
            }
            .frame(maxHeight: .infinity).contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 0).onChanged { set(at($0.location.x, wide)) }.onEnded { _ in done() })
        }
        .frame(height: 22)
        .accessibilityElement().accessibilityLabel(label).accessibilityValue(words)
        .accessibilityAdjustableAction { way in
            let step = (high - low) / 10
            set(min(high, max(low, value + (way == .increment ? step : -step))))
            done()
        }
    }
    private func at(_ x: CGFloat, _ wide: CGFloat) -> Double {
        let raw = low + min(1, max(0, Double((x - 7) / wide))) * (high - low)
        return middle && abs(raw - (low + high) / 2) < (high - low) * 0.03 ? (low + high) / 2 : (raw * 100).rounded() / 100
    }
}

/// A choice as a small button.
struct Chip: View {
    let title: String
    var symbol: String? = nil, on: Bool, help = ""
    let act: () -> Void
    @StateObject private var over = Kept(false)
    var body: some View {
        Button(action: act) {
            HStack(spacing: 6) {
                if let symbol { Image(systemName: symbol).font(.system(size: 11)).frame(width: 15) }
                Text(title).font(.system(size: 12, weight: .medium)).lineLimit(1)
            }
            .foregroundColor(on ? Ink.onMint : Ink.text).padding(.horizontal, 11).frame(height: 27)
            .background(Capsule().fill(on ? Ink.mint : Color.white.opacity(over.it ? 0.16 : 0.08))).contentShape(Capsule())
        }
        .buttonStyle(Press()).onHover { over.it = $0 }.help(help).accessibilityAddTraits(on ? .isSelected : [])
    }
}

// --- the shelf

struct ShelfView: View {
    @ObservedObject var room: Room
    private let columns = Array(repeating: GridItem(.flexible(), spacing: 12), count: 6)
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 11) {
                if !room.state.own.isEmpty { heading("Yours"); cards(room.state.own) }
                heading("Keyboards")
                cards(Shelf.keyboards)
                heading("Something else").padding(.top, 4)
                LazyVGrid(columns: columns, spacing: 12) {
                    ForEach(Shelf.others) { Card(room: room, board: $0) }
                    Button { room.pickPack() } label: {
                        VStack(spacing: 6) {
                            Image(systemName: "plus").font(.system(size: 18, weight: .light)).foregroundColor(Ink.mint)
                            Text("Add a sound pack").font(.system(size: 12, weight: .medium))
                            Text("Or drop it here").font(.system(size: 10.5)).foregroundColor(Ink.soft)
                        }
                        .frame(maxWidth: .infinity).frame(height: 112)
                        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Ink.mint.opacity(0.4), style: StrokeStyle(lineWidth: 1.2, dash: [5, 5]))).contentShape(Rectangle())
                    }
                    .buttonStyle(Press()).help("A .zip or folder, such as the packs made for Mechvibes")
                }
            }
            .padding(.horizontal, 26).padding(.vertical, 16)
        }
    }
    private func heading(_ words: String) -> some View { Text(words).font(.system(size: 12, weight: .semibold)).foregroundColor(Ink.soft).accessibilityAddTraits(.isHeader) }
    private func cards(_ boards: [Board]) -> some View { LazyVGrid(columns: columns, spacing: 12) { ForEach(boards) { Card(room: room, board: $0) } } }
}

private struct Card: View {
    @ObservedObject var room: Room
    let board: Board
    @StateObject private var over = Kept(false)
    @Environment(\.accessibilityReduceMotion) private var calm
    var body: some View {
        let on = room.state.board == board.id
        Button { room.choose(board.id) } label: {
            VStack(spacing: 7) {
                Small(paint: room.state.paint(of: board), waves: over.it && !calm).frame(height: 56)
                VStack(spacing: 1) {
                    Text(board.name).font(.system(size: 12, weight: .semibold)).lineLimit(1)
                    Text(board.about).font(.system(size: 10.5)).foregroundColor(Ink.soft).lineLimit(1)
                }
            }
            .padding(.horizontal, 8).padding(.top, 11).padding(.bottom, 9).frame(maxWidth: .infinity).frame(height: 112)
            .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.white.opacity(on ? 0.11 : over.it ? 0.085 : 0.045)))
            .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(on ? Ink.mint : .clear, lineWidth: 2)).contentShape(Rectangle())
        }
        .buttonStyle(Press()).onHover { over.it = $0 }
        .help(board.about)
        .contextMenu { if board.isOwn { Button("Remove \(board.name)") { room.remove(board.id) } } }
        .accessibilityLabel("\(board.name). \(board.about)").accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// A tiny keyboard in its colours. Under the pointer its keys go up and down.
struct Small: View {
    let paint: Paint, waves: Bool
    private static let rows: [[(Double, Int)]] = [[(1, 2), (1, 0), (1, 0), (1, 0), (1, 0), (1, 0), (1, 0), (1.6, 1)], [(1.5, 1), (1, 0), (1, 0), (1, 0), (1, 0), (1, 0), (2.1, 2)], [(1.2, 1), (1.2, 1), (4.2, 0), (1, 1), (1, 1)]]
    var body: some View {
        if waves { TimelineView(.animation(minimumInterval: 1 / 40)) { time in draw(time.date.timeIntervalSinceReferenceDate) } } else { draw(nil) }
    }
    private func draw(_ time: Double?) -> some View {
        Canvas { pen, size in
            let wide: CGFloat = min(size.width, size.height * 2.45), high: CGFloat = wide / 2.45, rim: CGFloat = wide * 0.045
            let left: CGFloat = (size.width - wide) / 2, up: CGFloat = (size.height - high) / 2
            fill(pen, CGRect(x: left, y: up, width: wide, height: high), wide * 0.075, paint.body.color(0.06))
            let unit: CGFloat = (wide - rim * 2) / 8.6, tall: CGFloat = (high - rim * 2) / 3
            for (y, row) in Self.rows.enumerated() {
                var x: CGFloat = 0
                let above: CGFloat = up + rim + CGFloat(y) * tall + 0.8
                for (long, kind) in row {
                    let color: UInt32 = [paint.keys, paint.sides, paint.accent][kind]
                    let box = CGRect(x: left + rim + x * unit + 0.8, y: above, width: CGFloat(long) * unit - 1.6, height: tall - 1.6)
                    fill(pen, box, 2.6, color.color(-0.3))
                    fill(pen, CGRect(x: box.minX, y: box.minY + push(time, x + CGFloat(y)) * tall, width: box.width, height: box.height - tall * 0.17), 2.6, color.color())
                    x += CGFloat(long)
                }
            }
        }
        .accessibilityHidden(true)
    }
    private func push(_ time: Double?, _ place: CGFloat) -> CGFloat {
        guard let time else { return 0 }
        return CGFloat(max(0, sin(time * 7 - Double(place) * 0.75)) * 0.16)
    }
    private func fill(_ pen: GraphicsContext, _ box: CGRect, _ round: CGFloat, _ color: NSColor) {
        pen.fill(Path(roundedRect: box, cornerRadius: round, style: .continuous), with: .color(Color(nsColor: color)))
    }
}

enum Drops {
    static func files(_ given: [NSItemProvider], _ then: @escaping @MainActor ([URL]) -> Void) -> Bool {
        guard !given.isEmpty else { return false }
        Task {
            var out: [URL] = []
            for one in given {
                let url: URL? = await withCheckedContinuation { done in _ = one.loadObject(ofClass: URL.self) { url, _ in done.resume(returning: url) } }
                if let url, url.isFileURL { out.append(url) }
            }
            let urls = out
            if !urls.isEmpty { await then(urls) }
        }
        return true
    }
}
