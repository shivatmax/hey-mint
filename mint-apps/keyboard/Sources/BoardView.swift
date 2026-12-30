// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The keyboard in the window. It stands a little tilted, moves as you type, sends a wave of light out from each key, and can be clicked.

import AppKit

extension UInt32 {
    func color(_ light: Double = 0, _ alpha: Double = 1) -> NSColor {
        func part(_ shift: UInt32) -> CGFloat {
            let value = Double(self >> shift & 0xFF) / 255
            return CGFloat(light >= 0 ? value + (1 - value) * light : value * (1 + light))
        }
        return NSColor(srgbRed: part(16), green: part(8), blue: part(0), alpha: CGFloat(alpha))
    }
}

@MainActor
final class BoardView: NSView {
    static let unit: CGFloat = 54, rim: CGFloat = 20, size = NSSize(width: 920, height: 366)

    /// One key: what stays in the case, and the cap that goes down.
    private final class Cap {
        let key: Key, base = CALayer(), glow = CALayer(), cap = CALayer(), side = CALayer(), top = CAGradientLayer(), words = CATextLayer(), dot = CALayer()
        var down = false
        init(_ key: Key) { self.key = key }
    }

    var pressed: (Int, Bool) -> Void = { _, _ in }, picked: (Int) -> Void = { _ in }
    private let stage = CALayer(), shade = CALayer(), body = CALayer(), edge = CAGradientLayer(), well = CALayer(), halo = CAGradientLayer()
    private var caps: [Cap] = [], paint = Paint.all[0], letters: [Int: String] = [:], chosen: Int?, special: Set<Int> = [], under: Cap?, held: Int?, lean = CGPoint.zero, isDim = false
    private(set) var tilt = CATransform3DIdentity

    override var isFlipped: Bool { true }
    override var acceptsFirstResponder: Bool { false }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var mouseDownCanMoveWindow: Bool { false }
    override var intrinsicContentSize: NSSize { Self.size }

    init(european: Bool = Keys.isEuropean) {
        super.init(frame: NSRect(origin: .zero, size: Self.size))
        wantsLayer = true
        layer?.masksToBounds = false
        letters = Keys.letters()
        build(Keys.layout(european: european))
        color(animated: false)
        lean(to: .zero, animated: false)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseMoved, .mouseEnteredAndExited, .activeInKeyWindow, .inVisibleRect], owner: self))
        NotificationCenter.default.addObserver(self, selector: #selector(language), name: NSTextInputContext.keyboardSelectionDidChangeNotification, object: nil)
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel("The keyboard")
    }
    required init?(coder: NSCoder) { nil }
    @objc private func language() {
        letters = Keys.letters()
        for cap in caps { cap.words.string = text(cap.key) }
    }

    private func build(_ keys: [Key]) {
        let unit = Self.unit, rim = Self.rim, wide = CGFloat(Keys.wide) * unit + rim * 2, high = CGFloat(Keys.high) * unit + rim * 2, scale = NSScreen.main?.backingScaleFactor ?? 2
        stage.frame = CGRect(x: (Self.size.width - wide) / 2, y: (Self.size.height - high) / 2 + 2, width: wide, height: high)
        layer?.addSublayer(stage)
        halo.type = .radial
        halo.frame = stage.bounds.insetBy(dx: -90, dy: -70)
        (halo.startPoint, halo.endPoint) = (CGPoint(x: 0.5, y: 0.5), CGPoint(x: 1, y: 1))
        halo.opacity = 0.28
        shade.frame = stage.bounds
        shade.backgroundColor = NSColor.black.cgColor
        shade.cornerRadius = 26
        (shade.shadowOpacity, shade.shadowRadius, shade.shadowOffset) = (0.55, 26, CGSize(width: 0, height: 26))
        body.frame = stage.bounds
        body.cornerRadius = 26
        edge.frame = body.bounds
        edge.cornerRadius = 26
        edge.locations = [0, 0.04, 0.93, 1]
        well.frame = body.bounds.insetBy(dx: rim - 6, dy: rim - 6)
        well.cornerRadius = 12
        [halo, shade, body].forEach(stage.addSublayer)
        [edge, well].forEach(body.addSublayer)
        for key in keys {
            let cap = Cap(key), gap: CGFloat = 2.5
            cap.base.frame = CGRect(x: rim + CGFloat(key.x) * unit + gap, y: rim + CGFloat(key.y) * unit + gap, width: CGFloat(key.wide) * unit - gap * 2, height: CGFloat(key.high) * unit - gap * 2)
            let room = cap.base.bounds, small = key.high < 0.6
            cap.glow.frame = room.insetBy(dx: -3, dy: -3)
            cap.glow.cornerRadius = 11
            cap.glow.opacity = 0
            (cap.glow.shadowOpacity, cap.glow.shadowRadius, cap.glow.shadowOffset) = (1, 9, .zero)
            cap.cap.frame = room
            cap.side.frame = room
            cap.side.cornerRadius = small ? 5 : 8
            cap.top.frame = CGRect(x: small ? 3 : 4.5, y: 1.5, width: room.width - (small ? 6 : 9), height: room.height - (small ? 6 : 10))
            cap.top.cornerRadius = small ? 4 : 7
            for layer in [cap.side, cap.top] as [CALayer] { layer.cornerCurve = .continuous }
            let isWord = !key.name.isEmpty && !Keys.arrows.contains(key.code), size: CGFloat = small ? 8 : isWord ? (key.wide < 1.3 ? (key.wide < 1.1 ? 8.5 : 9.3) : 10.5) : key.y == 0 ? 10 : 15
            cap.words.string = text(key)
            cap.words.font = NSFont.systemFont(ofSize: size, weight: .medium)
            cap.words.fontSize = size
            cap.words.contentsScale = scale
            cap.words.alignmentMode = .center
            cap.words.frame = CGRect(x: 0, y: (cap.top.bounds.height - size * 1.2) / 2 - 0.5, width: cap.top.bounds.width, height: size * 1.35)
            cap.dot.frame = CGRect(x: cap.top.bounds.width - 9, y: 4, width: 5, height: 5)
            cap.dot.cornerRadius = 2.5
            cap.dot.isHidden = true
            cap.top.addSublayer(cap.words)
            cap.top.addSublayer(cap.dot)
            [cap.side, cap.top].forEach(cap.cap.addSublayer)
            [cap.glow, cap.cap].forEach(cap.base.addSublayer)
            stage.addSublayer(cap.base)
            caps.append(cap)
        }
    }
    private func text(_ key: Key) -> String { key.name.isEmpty ? letters[key.code] ?? "" : key.name }
    func name(of code: Int) -> String {
        if code == 49 { return "Space" }
        guard let key = caps.first(where: { $0.key.code == code })?.key else { return "Key" }
        let words = text(key)
        return [123: "Left arrow", 124: "Right arrow", 125: "Down arrow", 126: "Up arrow"][code] ?? (key.name.isEmpty ? words : words.prefix(1).uppercased() + words.dropFirst())
    }

    // --- how it looks

    func show(_ paint: Paint, chosen: Int?, special: Set<Int>, dim: Bool) {
        if paint != self.paint { self.paint = paint; color(animated: window != nil) }
        if chosen != self.chosen || special != self.special {
            (self.chosen, self.special) = (chosen, special)
            for cap in caps { mark(cap) }
        }
        if dim != isDim {
            isDim = dim
            CATransaction.begin()
            CATransaction.setAnimationDuration(0.3)
            stage.opacity = dim ? 0.55 : 1
            CATransaction.commit()
        }
    }

    private func color(animated: Bool) {
        let paint = paint, now = CACurrentMediaTime(), calm = Look.calm
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        func turn(_ layer: CALayer, _ path: String, _ value: Any, after: Double) {
            if animated {
                let old = layer.presentation()?.value(forKeyPath: path) ?? layer.value(forKeyPath: path), move = CABasicAnimation(keyPath: path)
                (move.fromValue, move.toValue, move.duration, move.fillMode) = (old, value, 0.28, .backwards)
                move.beginTime = now + (calm ? 0 : after)
                layer.add(move, forKey: path)
            }
            layer.setValue(value, forKeyPath: path)
        }
        turn(body, "backgroundColor", paint.body.color().cgColor, after: 0.1)
        turn(well, "backgroundColor", paint.body.color(-0.55).cgColor, after: 0.1)
        turn(edge, "colors", [NSColor.white.withAlphaComponent(0.34).cgColor, NSColor.white.withAlphaComponent(0.05).cgColor, NSColor.black.withAlphaComponent(0).cgColor, NSColor.black.withAlphaComponent(0.4).cgColor], after: 0)
        turn(halo, "colors", [paint.light.color(0, 0.9).cgColor, paint.light.color(0, 0).cgColor], after: 0.1)
        for cap in caps {
            let key = cap.key, color = key.isAccent ? paint.accent : key.isSide ? paint.sides : paint.keys, after = key.middle.x * 0.022 + key.middle.y * 0.02
            let ink = key.isAccent ? (paint.accent.isLight ? 0x14201C : 0xFFFFFF) : key.isSide ? paint.sideInk : paint.ink
            turn(cap.side, "backgroundColor", color.color(-0.26).cgColor, after: after)
            turn(cap.top, "colors", [color.color(0.1).cgColor, color.color(-0.03).cgColor], after: after)
            turn(cap.words, "foregroundColor", ink.color().cgColor, after: after)
            turn(cap.glow, "backgroundColor", paint.light.color(0, 0.85).cgColor, after: after)
            cap.glow.shadowColor = paint.light.color().cgColor
            cap.dot.backgroundColor = (key.isAccent ? 0xFFFFFF : paint.accent).color().cgColor
            if animated, !calm {                              // the caps hop as the new colour goes over them
                let hop = CAKeyframeAnimation(keyPath: "transform.translation.y")
                (hop.values, hop.keyTimes, hop.duration) = ([0, -9, 1.5, 0], [0, 0.4, 0.8, 1], 0.36)
                hop.beginTime = now + after
                hop.timingFunctions = [.init(name: .easeOut), .init(name: .easeIn), .init(name: .easeOut)]
                cap.base.add(hop, forKey: "hop")
            }
        }
        CATransaction.commit()
    }

    private func mark(_ cap: Cap) {
        let isChosen = cap.key.code == chosen
        cap.dot.isHidden = !special.contains(cap.key.code)
        CATransaction.begin()
        CATransaction.setAnimationDuration(0.18)
        cap.top.borderWidth = isChosen ? 2.5 : 0
        cap.top.borderColor = Look.mint.cgColor
        cap.cap.transform = rest(cap)
        CATransaction.commit()
    }
    private func rest(_ cap: Cap) -> CATransform3D {
        if cap.down { return CATransform3DMakeTranslation(0, cap.key.high < 0.6 ? 2.5 : 5, 0) }
        return CATransform3DMakeTranslation(0, cap.key.code == chosen ? -5 : cap === under ? -1.5 : 0, 0)
    }

    // --- keys

    /// A key goes down or comes up, on the real keyboard or here.
    func press(_ code: Int, _ down: Bool) {
        let hit = caps.filter { $0.key.code == code }
        for cap in hit where cap.down != down {
            cap.down = down
            let to = rest(cap)
            if down || Look.calm {
                CATransaction.begin()
                CATransaction.setAnimationDuration(0.035)
                cap.cap.transform = to
                CATransaction.commit()
            } else {
                let spring = CASpringAnimation(keyPath: "transform")
                (spring.fromValue, spring.toValue, spring.stiffness, spring.damping, spring.mass) = (cap.cap.presentation()?.transform ?? cap.cap.transform, to, 900, 22, 0.7)
                spring.duration = min(0.5, spring.settlingDuration)
                CATransaction.begin()
                CATransaction.setDisableActions(true)
                cap.cap.transform = to
                CATransaction.commit()
                cap.cap.add(spring, forKey: "up")
            }
        }
        if down, !isDim, let from = hit.first { wave(from.key.middle) }
        if down, code == 57 { DispatchQueue.main.asyncAfter(deadline: .now() + 0.09) { [weak self] in self?.press(57, false) } }       // Caps Lock doesn't say when it comes up
    }
    private func wave(_ from: CGPoint) {
        let calm = Look.calm, now = CACurrentMediaTime(), reach: CGFloat = calm ? 0.6 : 5.2
        for cap in caps {
            let far = hypot(cap.key.middle.x - from.x, cap.key.middle.y - from.y)
            guard far < reach else { continue }
            let shine = CAKeyframeAnimation(keyPath: "opacity")
            (shine.values, shine.keyTimes, shine.duration) = ([0, exp(-far / 1.7), 0], [0, 0.25, 1], 0.5)
            shine.beginTime = now + Double(far) * 0.032
            cap.glow.add(shine, forKey: "shine")
        }
    }
    func letGo() { for code in Set(caps.filter(\.down).map(\.key.code)) { press(code, false) } }

    // --- the pointer

    private func lean(to point: CGPoint, animated: Bool = true) {
        lean = point
        var way = CATransform3DIdentity
        way.m34 = -1 / 1500
        way = CATransform3DRotate(way, 0.34 - point.y * 0.035, 1, 0, 0)
        way = CATransform3DRotate(way, point.x * 0.045, 0, 1, 0)
        tilt = way
        CATransaction.begin()
        CATransaction.setAnimationDuration(animated ? 0.25 : 0)
        CATransaction.setAnimationTimingFunction(.init(name: .easeOut))
        stage.transform = way
        CATransaction.commit()
    }
    /// Where a point of the keyboard is seen.
    func seen(_ point: CGPoint) -> CGPoint {
        let middle = CGPoint(x: stage.position.x, y: stage.position.y), x = point.x - stage.bounds.midX, y = point.y - stage.bounds.midY
        let w = tilt.m14 * x + tilt.m24 * y + tilt.m44
        return CGPoint(x: middle.x + (tilt.m11 * x + tilt.m21 * y + tilt.m41) / w, y: middle.y + (tilt.m12 * x + tilt.m22 * y + tilt.m42) / w)
    }
    private func corners(_ cap: Cap) -> [CGPoint] {
        let box = CGRect(x: Self.rim + CGFloat(cap.key.x) * Self.unit, y: Self.rim + CGFloat(cap.key.y) * Self.unit, width: CGFloat(cap.key.wide) * Self.unit, height: CGFloat(cap.key.high) * Self.unit)
        return [CGPoint(x: box.minX, y: box.minY), CGPoint(x: box.maxX, y: box.minY), CGPoint(x: box.maxX, y: box.maxY), CGPoint(x: box.minX, y: box.maxY)].map(seen)
    }
    func code(at point: CGPoint) -> Int? { cap(at: point)?.key.code }
    private func cap(at point: CGPoint) -> Cap? {
        caps.first { cap in
            let all = corners(cap)
            return all.indices.allSatisfy { n in let a = all[n], b = all[(n + 1) % 4]; return (b.x - a.x) * (point.y - a.y) - (b.y - a.y) * (point.x - a.x) >= 0 }
        }
    }
    /// The middle of a key as it is seen, for the checks.
    func spot(_ code: Int) -> CGPoint? {
        caps.first { $0.key.code == code }.map { cap in let all = corners(cap); return CGPoint(x: all.map(\.x).reduce(0, +) / 4, y: all.map(\.y).reduce(0, +) / 4) }
    }

    override func mouseMoved(with event: NSEvent) {
        let at = convert(event.locationInWindow, from: nil), cap = cap(at: at)
        if !Look.calm { lean(to: CGPoint(x: (at.x / bounds.width - 0.5) * 2, y: (at.y / bounds.height - 0.5) * 2)) }
        guard cap !== under else { return }
        let before = under
        under = cap
        [before, cap].compactMap { $0 }.forEach(mark)
        (cap == nil ? NSCursor.arrow : NSCursor.pointingHand).set()
    }
    override func mouseExited(with event: NSEvent) {
        let before = under
        under = nil
        if let before { mark(before) }
        NSCursor.arrow.set()
        lean(to: .zero)
    }
    override func mouseDown(with event: NSEvent) {
        guard let cap = cap(at: convert(event.locationInWindow, from: nil)) else { window?.performDrag(with: event); return }
        tap(cap.key.code, down: true)
    }
    /// Sliding over the keys plays them one after the other.
    override func mouseDragged(with event: NSEvent) {
        guard held != nil, let cap = cap(at: convert(event.locationInWindow, from: nil)), cap.key.code != held else { return }
        tap(held!, down: false)
        tap(cap.key.code, down: true)
    }
    override func mouseUp(with event: NSEvent) { if let held { tap(held, down: false) } }
    private func tap(_ code: Int, down: Bool) {
        held = down ? code : nil
        press(code, down)
        pressed(code, down)
        if down { picked(code) }
    }

    // --- for VoiceOver: every key is a button

    private final class Spoken: NSAccessibilityElement {
        var act: () -> Void = {}
        override func accessibilityPerformPress() -> Bool { act(); return true }
    }
    override func accessibilityChildren() -> [Any]? {
        caps.map { cap in
            let one = Spoken(), all = corners(cap), code = cap.key.code
            let box = CGRect(x: all.map(\.x).min()!, y: all.map(\.y).min()!, width: all.map(\.x).max()! - all.map(\.x).min()!, height: all.map(\.y).max()! - all.map(\.y).min()!)
            one.setAccessibilityRole(.button)
            one.setAccessibilityParent(self)
            one.setAccessibilityLabel(name(of: code) + (special.contains(code) ? ", has its own sound" : "") + (code == chosen ? ", chosen" : ""))
            one.setAccessibilityFrame(NSAccessibility.screenRect(fromView: self, rect: box))
            one.act = { [weak self] in self?.tap(code, down: true); DispatchQueue.main.asyncAfter(deadline: .now() + 0.08) { self?.tap(code, down: false) } }
            return one
        }
    }
}

extension UInt32 {
    /// Dark letters can be read on it.
    var isLight: Bool { 0.299 * Double(self >> 16 & 0xFF) + 0.587 * Double(self >> 8 & 0xFF) + 0.114 * Double(self & 0xFF) > 150 }
}
