// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What a keyboard is built of: a key taken apart, layer by layer, and next to it what each layer can be. And the page of a single key.

import SwiftUI

extension Parts {
    /// The layers of the drawing, from the top.
    enum Layer: String, CaseIterable { case caps = "Keycaps", key = "Switch", plate = "Plate", foam = "Foam", body = "Case" }
}
extension Parts.Switch {
    var name: String { ["Linear", "Tactile", "Clicky", "Silent", "Spring", "Rubber"][Self.allCases.firstIndex(of: self)!] }
    var help: String { ["Smooth all the way down", "A small bump on the way", "Clicks on the way down and up", "Lands on soft pads", "A spring that snaps, and sings a little", "A rubber dome, as in most office keyboards"][Self.allCases.firstIndex(of: self)!] }
    var color: UInt32 { [0xE4574F, 0xB07A4B, 0x3E7FE0, 0xE58BB0, 0x9AA3AB, 0x8B7BC9][Self.allCases.firstIndex(of: self)!] }
}
extension Parts.Caps {
    var name: String { ["Thick", "Thin", "Ceramic", "Soft"][Self.allCases.firstIndex(of: self)!] }
    var help: String { ["Lower and fuller", "Brighter and harder", "Like small tiles", "Rubber on top"][Self.allCases.firstIndex(of: self)!] }
}
extension Parts.Plate {
    var name: String { ["Plastic", "Fibreglass", "Aluminium", "Brass"][Self.allCases.firstIndex(of: self)!] }
    var help: String { ["Soft and deep", "In the middle", "Crisp", "Heavy, with a ring"][Self.allCases.firstIndex(of: self)!] }
    var color: UInt32 { [0xDCE3E1, 0x6FA287, 0xB7C0C8, 0xD2A752][Self.allCases.firstIndex(of: self)!] }
}
extension Parts.Case {
    var name: String { ["Plastic", "Aluminium", "Wood", "Acrylic"][Self.allCases.firstIndex(of: self)!] }
    var help: String { ["A little hollow", "Tight. Without foam it rings", "Warm and dry", "Clear and lively"][Self.allCases.firstIndex(of: self)!] }
    var color: UInt32 { [0x55605D, 0x9AA4AD, 0x8D6340, 0xA9D4E2][Self.allCases.firstIndex(of: self)!] }
}

struct BuildView: View {
    @ObservedObject var room: Room
    @StateObject private var name = Kept("")
    @FocusState private var naming: Bool
    private var board: Board { room.state.now }

    private func put(slides: String? = nil, _ how: (inout Board) -> Void) {
        room.edit(slides: slides) { $0.change(how) }
    }
    private func put(_ how: (inout Parts) -> Void) { put { (board: inout Board) in if board.parts != nil { how(&board.parts!) } }; room.say(["demo": true]) }

    var body: some View {
        HStack(alignment: .top, spacing: 26) {
            if let parts = board.parts {
                Apart(parts: parts, paint: room.state.paint, finger: room.finger) { layer in
                    put { (parts: inout Parts) in
                        switch layer {
                        case .caps: parts.caps = parts.caps.after
                        case .key: parts.key = parts.key.after
                        case .plate: parts.plate = parts.plate.after
                        case .body: parts.body = parts.body.after
                        case .foam: parts.foam = parts.foam >= 0.95 ? 0 : min(1, ((parts.foam + 0.5) * 2).rounded(.down) / 2)
                        }
                    }
                }
                .frame(width: 208)
                VStack(alignment: .leading, spacing: 9) {
                    row("Keycaps", Parts.Caps.allCases.map { ($0.name, $0.help, parts.caps == $0) }) { n in put { (parts: inout Parts) in parts.caps = Parts.Caps.allCases[n] } }
                    row("Switch", Parts.Switch.allCases.map { ($0.name, $0.help, parts.key == $0) }) { n in put { (parts: inout Parts) in parts.key = Parts.Switch.allCases[n] } }
                    row("Plate", Parts.Plate.allCases.map { ($0.name, $0.help, parts.plate == $0) }) { n in put { (parts: inout Parts) in parts.plate = Parts.Plate.allCases[n] } }
                    row("Case", Parts.Case.allCases.map { ($0.name, $0.help, parts.body == $0) }) { n in put { (parts: inout Parts) in parts.body = Parts.Case.allCases[n] } }
                    HStack(spacing: 30) {
                        slider("Foam", parts.foam, "Rings", "Muted") { value in put(slides: "foam") { (board: inout Board) in board.parts?.foam = value } }
                        slider("Oil", parts.oil, "Scratchy", "Smooth") { value in put(slides: "oil") { (board: inout Board) in board.parts?.oil = value } }
                    }
                    .padding(.top, 4)
                    both
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                VStack(alignment: .leading, spacing: 14) {
                    Text("\(board.name) isn't built of parts, but you can change how high it is\(board.pack == nil ? " and how much of the room you hear" : "").").font(.system(size: 13)).foregroundColor(Ink.soft).frame(maxWidth: 520, alignment: .leading)
                    both.frame(maxWidth: 560)
                    Button { room.build() } label: { Label("Build a keyboard instead", systemImage: "hammer") }.buttonStyle(Quiet())
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            looks.frame(width: 204)
        }
        .padding(.horizontal, 30).padding(.top, 18).padding(.bottom, 14)
        .frame(maxHeight: .infinity, alignment: .top)
        .onAppear { name.it = board.name }
        .onChange(of: board.id) { name.it = board.name }
        .onChange(of: board.name) { if !naming { name.it = board.name } }
    }

    private var both: some View {
        HStack(spacing: 30) {
            slider("Tone", board.tone, "Deep", "Bright", low: -1) { value in put(slides: "tone") { (board: inout Board) in board.tone = value } }
            if board.pack == nil { slider("Room", board.room, "Close", "Far") { value in put(slides: "room") { (board: inout Board) in board.room = value } } }
        }
    }
    private func row(_ title: String, _ all: [(String, String, Bool)], _ choose: @escaping (Int) -> Void) -> some View {
        HStack(spacing: 6) {
            Text(title).font(.system(size: 12.5)).foregroundColor(Ink.soft).frame(width: 62, alignment: .leading)
            ForEach(all.indices, id: \.self) { n in Chip(title: all[n].0, on: all[n].2, help: all[n].1) { choose(n) } }
        }
        .accessibilityElement(children: .contain).accessibilityLabel(title)
    }
    private func slider(_ title: String, _ value: Double, _ left: String, _ right: String, low: Double = 0, _ set: @escaping (Double) -> Void) -> some View {
        HStack(spacing: 8) {
            Text(title).font(.system(size: 12.5)).foregroundColor(Ink.soft).frame(width: 42, alignment: .leading)
            Bar(value: value, low: low, middle: low < 0, label: title, words: "\(Int((value * 100).rounded())) percent", set: set, done: { room.say(["demo": true]) }).help("\(left) to \(right.lowercased())")
            Text(value < low + (1 - low) * 0.34 ? left : value > low + (1 - low) * 0.66 ? right : "Medium").font(.system(size: 11)).foregroundColor(Ink.faint).frame(width: 52, alignment: .leading)
        }
    }

    private var looks: some View {
        VStack(alignment: .leading, spacing: 10) {
            if board.isOwn {
                TextField("Name", text: $name.it).textFieldStyle(.plain).font(.system(size: 13, weight: .medium)).focused($naming).padding(.horizontal, 11).frame(height: 30)
                    .background(RoundedRectangle(cornerRadius: 9, style: .continuous).fill(Color.white.opacity(0.08))).accessibilityLabel("The keyboard's name")
                    .onSubmit { naming = false }.onChange(of: name.it) { if naming { room.rename(name.it) } }.onChange(of: naming) { if !naming { room.wrote(); name.it = board.name } }
            } else { Text("Change how it sounds, and it becomes yours. The first one stays on the shelf.").font(.system(size: 12)).foregroundColor(Ink.soft).fixedSize(horizontal: false, vertical: true) }
            Text("Colours").font(.system(size: 12, weight: .semibold)).foregroundColor(Ink.soft)
            LazyVGrid(columns: Array(repeating: GridItem(.fixed(32), spacing: 10), count: 5), alignment: .leading, spacing: 9) {
                ForEach(Paint.all, id: \.id) { paint in
                    let on = room.state.paint.id == paint.id
                    Button { room.edit { $0.looks[$0.board] = paint.id } } label: {
                        ZStack {
                            Circle().fill(Color(nsColor: paint.keys.color()))
                            Circle().trim(from: 0, to: 0.5).fill(Color(nsColor: paint.sides.color())).rotationEffect(.degrees(45))
                            Circle().fill(Color(nsColor: paint.accent.color())).frame(width: 9, height: 9)
                        }
                        .frame(width: 25, height: 25).padding(3).overlay(Circle().strokeBorder(on ? Ink.mint : .clear, lineWidth: 2)).contentShape(Circle())
                    }
                    .buttonStyle(Press()).help(paint.name).accessibilityLabel(paint.name).accessibilityAddTraits(on ? .isSelected : [])
                }
            }
            Spacer(minLength: 0)
            HStack(spacing: 8) {
                Button { room.surprise() } label: { Label("Surprise me", systemImage: "dice") }.buttonStyle(Quiet())
                if board.isOwn { Button { room.remove(board.id) } label: { Image(systemName: "trash") }.buttonStyle(Quiet()).help("Remove \(board.name)").accessibilityLabel("Remove \(board.name)") }
            }
        }
    }
}

struct Quiet: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.system(size: 12, weight: .medium)).lineLimit(1).padding(.horizontal, 12).frame(height: 29).background(RoundedRectangle(cornerRadius: 9, style: .continuous).fill(Color.white.opacity(configuration.isPressed ? 0.18 : 0.09))).contentShape(Rectangle())
    }
}

extension CaseIterable where Self: Equatable, AllCases == [Self] {
    /// The next one, round and round.
    var after: Self { let all = Self.allCases; return all[(all.firstIndex(of: self)! + 1) % all.count] }
}

/// One key taken apart. A press pushes the layers together; a click on a layer changes it.
private struct Apart: View {
    let parts: Parts, paint: Paint
    @ObservedObject var finger: Kept<Bool>
    let change: (Parts.Layer) -> Void
    @StateObject private var over = Kept<Parts.Layer?>(nil)
    @Environment(\.accessibilityReduceMotion) private var calm

    private func color(_ layer: Parts.Layer) -> UInt32 {
        switch layer {
        case .caps: return paint.keys
        case .key: return parts.key.color
        case .plate: return parts.plate.color
        case .foam: return 0x3B4442
        case .body: return parts.body.color
        }
    }
    private func words(_ layer: Parts.Layer) -> String {
        switch layer {
        case .caps: return parts.caps.name
        case .key: return parts.key.name
        case .plate: return parts.plate.name
        case .foam: return parts.foam < 0.05 ? "None" : "\(Int((parts.foam * 100).rounded())) %"
        case .body: return parts.body.name
        }
    }

    var body: some View {
        let down = finger.it
        VStack(spacing: 0) {
            ZStack(alignment: .top) {
                ForEach(Array(Parts.Layer.allCases.enumerated().reversed()), id: \.element) { n, layer in
                    let lift = down ? [30.0, 21, 10, 5, 0][n] : 0
                    Piece(layer: layer, color: color(layer), foam: parts.foam, lit: over.it == layer)
                        .frame(width: 150, height: 74)
                        .offset(y: [0.0, 35, 84, 115, 144][n] + lift)
                        .onHover { over.it = $0 ? layer : over.it == layer ? nil : over.it }
                        .onTapGesture { change(layer) }
                        .accessibilityElement().accessibilityAddTraits(.isButton).accessibilityLabel("\(layer.rawValue): \(words(layer))").accessibilityHint("Changes it").accessibilityAction { change(layer) }
                }
            }
            .frame(width: 200, height: 218, alignment: .top)
            .animation(calm ? nil : down ? .easeOut(duration: 0.05) : .spring(response: 0.3, dampingFraction: 0.5), value: down)
            .animation(calm ? nil : .easeOut(duration: 0.15), value: over.it)
            Text(over.it.map { "\($0.rawValue): \(words($0))" } ?? "Click a layer to change it").font(.system(size: 11)).foregroundColor(over.it == nil ? Ink.faint : Ink.text).lineLimit(1).frame(height: 16)
        }
    }
}

/// One layer, seen from above and the side.
private struct Piece: View {
    let layer: Parts.Layer, color: UInt32, foam: Double, lit: Bool

    var body: some View {
        Canvas { pen, size in
            func slab(_ middle: CGPoint, _ wide: Double, _ deep: Double, _ high: Double, _ color: UInt32, taper: Double = 0, alpha: Double = 1) {
                let w = wide / 2, d = deep / 2, tw = w * (1 - taper), td = d * (1 - taper), y = middle.y
                let left = CGPoint(x: middle.x - w, y: y + high), front = CGPoint(x: middle.x, y: y + d + high), right = CGPoint(x: middle.x + w, y: y + high)
                let topLeft = CGPoint(x: middle.x - tw, y: y), topFront = CGPoint(x: middle.x, y: y + td), topRight = CGPoint(x: middle.x + tw, y: y), topBack = CGPoint(x: middle.x, y: y - td)
                func face(_ points: [CGPoint], _ light: Double) {
                    var path = Path()
                    path.addLines(points)
                    path.closeSubpath()
                    let shade = GraphicsContext.Shading.color(Color(nsColor: color.color(light + (lit ? 0.14 : 0), alpha)))
                    pen.fill(path, with: shade)
                    pen.stroke(path, with: shade, style: StrokeStyle(lineWidth: 5, lineJoin: .round))          // (soft corners)
                }
                face([topLeft, topFront, front, left], -0.18)
                face([topFront, topRight, right, front], -0.36)
                face([topLeft, topBack, topRight, topFront], 0.08)
            }
            let x = size.width / 2
            switch layer {
            case .caps:
                slab(CGPoint(x: x, y: 22), 92, 46, 17, color, taper: 0.2)
                slab(CGPoint(x: x, y: 23), 62, 31, 0.5, color.mixed(0.05))
            case .key:
                slab(CGPoint(x: x, y: 41), 58, 29, 13, 0xE9ECEB, alpha: 0.92)
                slab(CGPoint(x: x, y: 33), 46, 23, 8, 0xF6F8F7, taper: 0.12, alpha: 0.85)
                slab(CGPoint(x: x, y: 19), 20, 10, 13, color)
            case .plate:
                slab(CGPoint(x: x, y: 28), 136, 60, 4, color)
                slab(CGPoint(x: x, y: 28), 48, 24, 0.5, 0x141A19)
            case .foam: slab(CGPoint(x: x, y: 30 - foam * 5), 128, 56, 1 + foam * 13, color, alpha: 0.35 + foam * 0.65)
            case .body:
                slab(CGPoint(x: x, y: 32), 140, 58, 11, color)
                slab(CGPoint(x: x, y: 32), 120, 48, 0.5, color.mixed(-0.45))
            }
        }
        .contentShape(Rectangle().inset(by: 12))
    }
}
private extension UInt32 {
    func mixed(_ light: Double) -> UInt32 {
        let color = color(light)
        return UInt32(color.redComponent * 255) << 16 | UInt32(color.greenComponent * 255) << 8 | UInt32(color.blueComponent * 255)
    }
}

// --- one key

private struct BigCap: View {
    let name: String, paint: Paint
    @ObservedObject var finger: Kept<Bool>
    @Environment(\.accessibilityReduceMotion) private var calm
    var body: some View {
        ZStack(alignment: .top) {
            RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Color(nsColor: paint.keys.color(-0.26))).frame(width: 118, height: 112)
            RoundedRectangle(cornerRadius: 17, style: .continuous).fill(LinearGradient(colors: [Color(nsColor: paint.keys.color(0.1)), Color(nsColor: paint.keys.color(-0.03))], startPoint: .top, endPoint: .bottom)).frame(width: 98, height: 90)
                .overlay(Text(name).font(.system(size: name.count > 2 ? 15 : 32, weight: .medium)).foregroundColor(Color(nsColor: paint.ink.color())).multilineTextAlignment(.center).padding(6)).padding(.top, 5)
        }
        .offset(y: finger.it ? 5 : 0).animation(calm ? nil : finger.it ? .easeOut(duration: 0.04) : .spring(response: 0.25, dampingFraction: 0.5), value: finger.it).accessibilityHidden(true)
    }
}

struct KeyView: View {
    @ObservedObject var room: Room
    private var code: Int { room.chosen }
    private var own: Own { room.state.keys["\(code)"] ?? Own() }

    private var says: String {
        if own.sound.isEmpty { return "Sounds like the keyboard" }
        if let id = own.board { return "Sounds like \(room.state.find(id)?.name ?? "the keyboard")" }
        return own.title.isEmpty ? Tune.effects.first { $0.id == own.sound }?.name ?? "Its own sound" : own.title
    }
    private func give(_ sound: String, _ title: String = "") {
        room.own(code) { $0.sound = sound; $0.title = title }
        room.ring()
    }

    var body: some View {
        let name = room.drawing.name(of: code), paint = room.state.paint
        HStack(alignment: .top, spacing: 30) {
            VStack(spacing: 12) {
                BigCap(name: name, paint: paint, finger: room.finger)
                VStack(spacing: 3) {
                    Text(name).font(.system(size: 14, weight: .semibold))
                    Text(says).font(.system(size: 12)).foregroundColor(own.isPlain ? Ink.soft : Ink.mint).lineLimit(2).multilineTextAlignment(.center)
                }
                Text("Click any key above, then choose its sound.").font(.system(size: 11)).foregroundColor(Ink.faint).multilineTextAlignment(.center)
            }
            .frame(width: 160)
            VStack(alignment: .leading, spacing: 11) {
                HStack(spacing: 7) {
                    Chip(title: "As the keyboard", symbol: "keyboard", on: own.sound.isEmpty) { give("") }
                    Menu {
                        ForEach(room.state.all) { board in Button(board.name) { give("board:\(board.id)") } }
                    } label: { Text(own.board.flatMap { room.state.find($0)?.name } ?? "From another keyboard").font(.system(size: 12, weight: .medium)) }
                        .menuStyle(.borderlessButton).fixedSize().padding(.horizontal, 11).frame(height: 27).background(Capsule().fill(own.board == nil ? Color.white.opacity(0.08) : Ink.mint.opacity(0.35)))
                    Chip(title: own.file == nil ? "Your own sound…" : own.title.isEmpty ? "Your own sound" : String(own.title.prefix(24)), symbol: "waveform", on: own.file != nil, help: "A sound file. You can also drop one on the window.") { room.pickSound() }
                }
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 8), count: 6), spacing: 8) {
                    ForEach(Tune.effects, id: \.id) { effect in Tile(name: effect.name, symbol: effect.symbol, on: own.sound == effect.id) { give(effect.id) } }
                }
                HStack(spacing: 30) {
                    slider("Pitch", own.pitch / 12, low: -1, high: 1, own.pitch == 0 ? "As it is" : own.pitch > 0 ? "+\(Int(own.pitch.rounded()))" : "\(Int(own.pitch.rounded()))") { value in room.own(code, slides: "pitch \(code)") { $0.pitch = (value * 12).rounded() } }
                    slider("Loudness", own.level / 2, low: 0, high: 1, "\(Int((own.level * 100).rounded())) %") { value in room.own(code, slides: "level \(code)") { $0.level = (value * 20).rounded() / 10 } }
                }
                HStack(spacing: 8) {
                    Button("This key as before") { room.own(code) { $0 = Own() }; room.ring() }.buttonStyle(Quiet()).disabled(own.isPlain).opacity(own.isPlain ? 0.4 : 1)
                    Button("All keys as before") { room.edit { $0.keys = [:] } }.buttonStyle(Quiet()).disabled(room.state.keys.isEmpty).opacity(room.state.keys.isEmpty ? 0.4 : 1)
                    if !room.state.keys.isEmpty { Text(room.state.keys.count == 1 ? "1 key has its own sound, on every keyboard." : "\(room.state.keys.count) keys have their own sound, on every keyboard.").font(.system(size: 11.5)).foregroundColor(Ink.soft) }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.horizontal, 34).padding(.top, 18).frame(maxHeight: .infinity, alignment: .top)
    }
    private func slider(_ title: String, _ value: Double, low: Double, high: Double, _ words: String, _ set: @escaping (Double) -> Void) -> some View {
        HStack(spacing: 8) {
            Text(title).font(.system(size: 12.5)).foregroundColor(Ink.soft).frame(width: 62, alignment: .leading)
            Bar(value: value, low: low, high: high, middle: true, label: title, words: words, set: set, done: { room.ring() })
            Text(words).font(.system(size: 11).monospacedDigit()).foregroundColor(Ink.faint).frame(width: 48, alignment: .leading)
        }
    }
}

private struct Tile: View {
    let name: String, symbol: String, on: Bool
    let act: () -> Void
    @StateObject private var over = Kept(false)
    var body: some View {
        Button(action: act) {
            HStack(spacing: 8) {
                Image(systemName: symbol).font(.system(size: 13)).foregroundColor(on ? Ink.onMint : Ink.mint).frame(width: 18)
                Text(name).font(.system(size: 12, weight: .medium)).lineLimit(1)
                Spacer(minLength: 0)
            }
            .foregroundColor(on ? Ink.onMint : Ink.text).padding(.horizontal, 11).frame(height: 37).background(RoundedRectangle(cornerRadius: 11, style: .continuous).fill(on ? Ink.mint : Color.white.opacity(over.it ? 0.12 : 0.055))).contentShape(Rectangle())
        }
        .buttonStyle(Press()).onHover { over.it = $0 }.accessibilityAddTraits(on ? .isSelected : [])
    }
}
