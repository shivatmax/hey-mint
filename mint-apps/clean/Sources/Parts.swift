// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// How it looks: a quiet window in Mint's colours, dark or light, and the few parts that every page is made of.

import AppKit
import SwiftUI

/// Mint's own themes (Settings ▸ Appearance), in the softer shades a whole window needs, on dark or on light.
struct Theme: Equatable {
    var key: String, title: String, one: UInt32, two: UInt32, three: UInt32          // the ring and the main button go from one to three
    static let all = [
        Theme(key: "mint", title: "Mint", one: 0x5FE3B5, two: 0x57CFD6, three: 0x6FB4F2),
        Theme(key: "sky", title: "Sky", one: 0x6FB8FF, two: 0x7FA2FA, three: 0xA192F5),
        Theme(key: "bubble", title: "Soap bubble", one: 0xC79BF2, two: 0x93AEF6, three: 0x74D6D6),
        Theme(key: "sunset", title: "Sunset", one: 0xFFC078, two: 0xFB9C86, three: 0xEE86AE),
        Theme(key: "rose", title: "Rose", one: 0xFFA9BE, two: 0xEE9AD3, three: 0xBE9DF3)]
    static func of(_ key: String) -> Theme { all.first { $0.key == key } ?? all[0] }
}

/// Every colour there is. Each knows how it looks on dark and on light, and changes with the window.
enum Tone {
    nonisolated(unsafe) static var theme = Theme.all[0]
    static func rgb(_ hex: UInt32, _ alpha: CGFloat = 1) -> NSColor {
        NSColor(srgbRed: CGFloat(hex >> 16 & 255) / 255, green: CGFloat(hex >> 8 & 255) / 255, blue: CGFloat(hex & 255) / 255, alpha: alpha)
    }
    private static func two(_ dark: NSColor, _ light: NSColor) -> NSColor {
        NSColor(name: nil) { $0.bestMatch(from: [.darkAqua, .aqua]) == .aqua ? light : dark }
    }
    /// The same colour, deep enough to be read on white.
    private static func deep(_ hex: UInt32) -> NSColor {
        let color = rgb(hex)
        return two(color, NSColor(hue: color.hueComponent, saturation: min(1, color.saturationComponent * 1.55 + 0.1), brightness: color.brightnessComponent * 0.70, alpha: 1))
    }
    private static func tinted(_ hex: UInt32, _ much: CGFloat) -> NSColor { rgb(hex).blended(withFraction: much, of: rgb(theme.two)) ?? rgb(hex) }

    static var main: Color { Color(nsColor: deep(theme.one)) }
    static var second: Color { Color(nsColor: deep(theme.three)) }
    static func of(_ page: Model.Page) -> Color { page == .storage || page == .memory ? second : main }
    static var sweep: [Color] { [theme.one, theme.two, theme.three].map { Color(nsColor: rgb($0)) } }
    static func cloud(_ page: Model.Page, first: Bool) -> Color { Color(nsColor: rgb((page == .storage || page == .memory) == first ? theme.three : theme.one)) }
    static var fill: LinearGradient { LinearGradient(colors: sweep, startPoint: .topLeading, endPoint: .bottomTrailing) }
    static let good = Color(nsColor: deep(0x5FE3B5)), warn = Color(nsColor: deep(0xF7C174))
    static let ink = Color(nsColor: two(NSColor.white.withAlphaComponent(0.94), rgb(0x14202B, 0.94))), soft = Color(nsColor: two(NSColor.white.withAlphaComponent(0.62), rgb(0x14202B, 0.68)))
    static let onFill = Color(nsColor: rgb(0x0C1F24, 0.88))
    static var back: NSColor { two(tinted(0x10141A, 0.035), tinted(0xF7F9FB, 0.06)) }
    static let side = Color(nsColor: two(NSColor.black.withAlphaComponent(0.16), NSColor.white.withAlphaComponent(0.5)))
    static let lift = Color(nsColor: two(rgb(0x27303A), rgb(0xFFFFFF)))
    static let card = Color(nsColor: two(NSColor.white.withAlphaComponent(0.05), NSColor.white.withAlphaComponent(0.72)))
    /// A little lighter than what is behind it, or a little darker on light.
    static func veil(_ much: Double) -> Color { Color(nsColor: two(NSColor.white.withAlphaComponent(much), rgb(0x14323C, much * 0.85))) }
}

/// What a view remembers by itself. (SwiftUI's own @State is a macro since macOS 27's tools, which Apple's command line tools can't build.)
final class Held<T>: ObservableObject {
    @Published var now: T
    init(_ now: T) { self.now = now }
}

struct Pill: ButtonStyle {
    var main = false
    @Environment(\.isEnabled) private var enabled
    @StateObject private var over = Held(false)
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: .medium)).lineLimit(1).fixedSize()
            .foregroundStyle(main ? Tone.onFill : Tone.ink)
            .padding(.horizontal, 15).frame(height: 30)
            .background { Capsule().fill(main ? AnyShapeStyle(Tone.fill) : AnyShapeStyle(Tone.veil(over.now ? 0.17 : 0.10))) }
            .brightness(main && over.now ? 0.06 : 0)
            .opacity(enabled ? configuration.isPressed ? 0.7 : 1 : 0.4)
            .contentShape(Capsule())
            .onHover { over.now = $0 }
    }
}

/// A round tick.
struct Tick: ToggleStyle {
    var part = false
    func makeBody(configuration: Configuration) -> some View {
        Button { configuration.isOn.toggle() } label: {
            ZStack {
                Circle().fill(configuration.isOn ? AnyShapeStyle(Tone.fill) : AnyShapeStyle(Tone.veil(0.07)))
                Circle().strokeBorder(Tone.veil(configuration.isOn ? 0 : 0.28), lineWidth: 1.2)
                if part { Capsule().fill(Tone.main).frame(width: 9, height: 2.5) }
                if configuration.isOn { Image(systemName: "checkmark").font(.system(size: 9, weight: .heavy)).foregroundStyle(Tone.onFill) }
            }.frame(width: 18, height: 18).contentShape(Circle().inset(by: -5))
        }.buttonStyle(.plain)
    }
}
@MainActor func tick(_ name: String, _ on: Bool, part: Bool = false, _ change: @escaping () -> Void) -> some View {
    Toggle(name, isOn: Binding(get: { on }, set: { _ in change() })).toggleStyle(Tick(part: part && !on)).labelsHidden()
        .accessibilityLabel(name).accessibilityValue(on ? "ticked" : part ? "partly ticked" : "not ticked")
}

extension View {
    /// A soft card.
    func card(_ inset: CGFloat = 16) -> some View {
        padding(inset).background { RoundedRectangle(cornerRadius: 18, style: .continuous).fill(Tone.card) }
    }
}

struct Ring: View {
    var part: Double, wide: CGFloat = 14, colors = Tone.sweep
    var body: some View {
        ZStack {
            Circle().stroke(Tone.veil(0.08), lineWidth: wide)
            Circle().trim(from: 0, to: max(0.004, min(1, part)))
                .stroke(AngularGradient(colors: colors + [colors[0]], center: .center), style: StrokeStyle(lineWidth: wide, lineCap: .round))
                .rotationEffect(.degrees(-90))
        }.padding(wide / 2).accessibilityHidden(true)
    }
}

struct Bar: View {
    var part: Double, tint = Tone.main
    var body: some View {
        GeometryReader { room in
            ZStack(alignment: .leading) {
                Capsule().fill(Tone.veil(0.07))
                Capsule().fill(tint.opacity(0.85)).frame(width: max(4, room.size.width * min(1, max(0, part))))
            }
        }.frame(height: 5).accessibilityHidden(true)
    }
}

/// The icon of an app, or of any file.
struct Icon: View {
    var path: String, size: CGFloat = 26
    private static let kept = NSCache<NSString, NSImage>()
    @MainActor static func of(_ path: String) -> NSImage {
        if let image = kept.object(forKey: path as NSString) { return image }
        let image = NSWorkspace.shared.icon(forFile: path)
        image.size = NSSize(width: 32, height: 32)
        kept.setObject(image, forKey: path as NSString)
        return image
    }
    var body: some View { Image(nsImage: Self.of(path)).resizable().frame(width: size, height: size).accessibilityHidden(true) }
}

/// A symbol on a soft round of its colour.
struct Badge: View {
    var symbol: String, tint: Color, size: CGFloat = 34
    var body: some View {
        Image(systemName: symbol).font(.system(size: size * 0.44, weight: .semibold)).foregroundStyle(tint)
            .frame(width: size, height: size).background { RoundedRectangle(cornerRadius: size * 0.32, style: .continuous).fill(tint.opacity(0.16)) }.accessibilityHidden(true)
    }
}

/// Two soft clouds of colour that drift behind the page. macOS's window server moves them: it costs this program nothing.
struct Clouds: NSViewRepresentable {
    var tint: Color, second: Color, isLight = false
    final class Sky: NSView {
        let one = CAGradientLayer(), two = CAGradientLayer()
        override init(frame: NSRect) {
            super.init(frame: frame)
            wantsLayer = true
            for cloud in [one, two] {
                cloud.type = .radial
                (cloud.startPoint, cloud.endPoint) = (CGPoint(x: 0.5, y: 0.5), CGPoint(x: 1, y: 1))
                layer?.addSublayer(cloud)
            }
        }
        required init?(coder: NSCoder) { nil }
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
        override func layout() {
            super.layout()
            let size = max(bounds.width, bounds.height)
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            one.frame = CGRect(x: bounds.width - size * 0.62, y: bounds.height - size * 0.6, width: size * 1.05, height: size * 1.05)
            two.frame = CGRect(x: -size * 0.35, y: -size * 0.55, width: size, height: size)
            CATransaction.commit()
        }
        override func viewDidMoveToWindow() {
            [one, two].forEach { $0.removeAllAnimations() }
            guard window != nil, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else { return }
            for (cloud, by, seconds) in [(one, CGSize(width: -110, height: -60), 17.0), (two, CGSize(width: 130, height: 50), 23.0)] {
                let drift = CABasicAnimation(keyPath: "transform.translation")
                (drift.fromValue, drift.toValue, drift.duration) = (CGSize.zero, by, seconds)
                (drift.autoreverses, drift.repeatCount) = (true, .infinity)
                drift.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
                drift.preferredFrameRateRange = CAFrameRateRange(minimum: 8, maximum: 24, preferred: 15)
                cloud.add(drift, forKey: "drift")
            }
        }
        func paint(_ first: NSColor, _ second: NSColor, _ much: CGFloat) {
            CATransaction.begin()
            CATransaction.setAnimationDuration(0.6)                    // (one page's light melts into the next one's)
            one.colors = Self.fade(first, 0.17 * much)
            two.colors = Self.fade(second, 0.12 * much)
            CATransaction.commit()
        }
        /// Out in many small steps, so that no ring shows.
        private static func fade(_ color: NSColor, _ top: CGFloat) -> [CGColor] {
            stride(from: 0.0, through: 1.0, by: 0.125).map { at in color.withAlphaComponent(top * pow(1 - at, 1.8)).cgColor }
        }
    }
    func makeNSView(context: Context) -> Sky { Sky() }
    func updateNSView(_ sky: Sky, context: Context) { sky.paint(NSColor(tint), NSColor(second), isLight ? 2.1 : 1) }
}

/// Soap bubbles that rise while something is being looked for.
struct Bubbles: NSViewRepresentable {
    var on: Bool
    final class Tub: NSView {
        let source = CAEmitterLayer()
        override init(frame: NSRect) {
            super.init(frame: frame)
            wantsLayer = true
            let bubble = CAEmitterCell()
            bubble.contents = Self.picture
            (bubble.birthRate, bubble.lifetime, bubble.lifetimeRange) = (5, 4.5, 1.5)
            (bubble.velocity, bubble.velocityRange, bubble.emissionLongitude, bubble.emissionRange) = (46, 22, .pi / 2, 0.35)
            (bubble.scale, bubble.scaleRange, bubble.scaleSpeed) = (0.22, 0.16, 0.03)
            (bubble.alphaSpeed, bubble.yAcceleration) = (-0.2, 5)
            source.emitterCells = [bubble]
            source.emitterShape = .line
            source.birthRate = 0
            layer?.addSublayer(source)
        }
        required init?(coder: NSCoder) { nil }
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
        override func layout() {
            super.layout()
            source.frame = bounds
            source.emitterPosition = CGPoint(x: bounds.midX, y: 6)
            source.emitterSize = CGSize(width: bounds.width * 0.7, height: 1)
        }
        private static var picture: CGImage? {
            NSImage(size: NSSize(width: 64, height: 64), flipped: false) { box in
            let round = NSBezierPath(ovalIn: box.insetBy(dx: 3, dy: 3))
            NSGradient(colors: [Tone.rgb(Tone.theme.three, 0.06), Tone.rgb(Tone.theme.one, 0.4)])?.draw(in: round, relativeCenterPosition: .zero)
            Tone.rgb(Tone.theme.two, 0.75).setStroke()
            round.lineWidth = 2
            round.stroke()
            NSColor.white.withAlphaComponent(0.8).setFill()
            NSBezierPath(ovalIn: NSRect(x: 18, y: 40, width: 10, height: 7)).fill()
            return true
        }.cgImage(forProposedRect: nil, context: nil, hints: nil)
        }
    }
    func makeNSView(context: Context) -> Tub { Tub() }
    func updateNSView(_ tub: Tub, context: Context) { tub.source.birthRate = on && !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion ? 1 : 0 }
}

/// A quiet page with one thing to do: before the first look, while looking, and when there is nothing.
struct Hero<Buttons: View>: View {
    var symbol: String, tint: Color, title: String, words: String, busy = false
    @ViewBuilder var buttons: Buttons
    var body: some View {
        VStack(spacing: 14) {
            ZStack {
                Bubbles(on: busy).frame(width: 260, height: 190).offset(y: -30)
                Circle().fill(tint.opacity(0.13)).frame(width: 112, height: 112)
                Circle().strokeBorder(LinearGradient(colors: [tint.opacity(0.75), tint.opacity(0.12)], startPoint: .topLeading, endPoint: .bottomTrailing), lineWidth: 1.2).frame(width: 112, height: 112)
                Ellipse().fill(.white.opacity(0.35)).frame(width: 20, height: 11).rotationEffect(.degrees(-38)).offset(x: -30, y: -33)
                Image(systemName: symbol).font(.system(size: 38, weight: .medium)).foregroundStyle(tint)
            }.frame(height: 150).accessibilityHidden(true)
            Text(title).font(.system(size: 22, weight: .semibold, design: .rounded)).foregroundStyle(Tone.ink)
            Text(words).font(.system(size: 13)).foregroundStyle(Tone.soft).multilineTextAlignment(.center).frame(maxWidth: 400).fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 10) { buttons }.padding(.top, 6)
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

struct Head<Side: View>: View {
    var title: String, words: String
    @ViewBuilder var side: Side
    var body: some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.system(size: 22, weight: .semibold, design: .rounded)).foregroundStyle(Tone.ink)
                Text(words).font(.system(size: 12.5)).foregroundStyle(Tone.soft).lineLimit(1)
            }
            Spacer(minLength: 12)
            side
        }.frame(height: 48)
    }
}

/// One of a few, side by side.
struct Choose<T: Hashable>: View {
    var all: [(T, String)]
    @Binding var now: T
    var body: some View {
        HStack(spacing: 2) {
            ForEach(all, id: \.0) { one, name in
                Button(name) { now = one }.buttonStyle(.plain).font(.system(size: 12.5, weight: .medium)).foregroundStyle(now == one ? Tone.ink : Tone.soft)
                    .padding(.horizontal, 13).frame(height: 26).background { Capsule().fill(Tone.veil(now == one ? 0.14 : 0)) }.contentShape(Capsule())
                    .accessibilityAddTraits(now == one ? .isSelected : [])
            }
        }.padding(3).background { Capsule().fill(Tone.veil(0.05)) }
    }
}
