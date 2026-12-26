// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The drawing of a MacBook in the window. Every place is a button; fingers show as they touch, and what was felt lights up.

import AppKit

@MainActor
final class Drawing: NSView {
    static let size = NSSize(width: 460, height: 424)
    private static let lid = NSRect(x: 30, y: 0, width: 400, height: 232), base = NSRect(x: 0, y: 236, width: 460, height: 186)
    private var spots: [Place: Spot] = [:]
    private let glass = NSView(), dots = CALayer()
    private var pad = NSRect.zero
    override var isFlipped: Bool { true }

    init(_ sheet: Pad.Sheet, _ chosen: @escaping (Place) -> Void) {
        super.init(frame: NSRect(origin: .zero, size: Self.size))
        wantsLayer = true
        box(Self.lid, 0.10, 16)
        let inner = Self.lid.insetBy(dx: 24, dy: 24), screen = CAGradientLayer()
        screen.frame = inner
        screen.cornerRadius = 7
        screen.colors = [NSColor(srgbRed: 0.10, green: 0.24, blue: 0.22, alpha: 1).cgColor, NSColor(srgbRed: 0.07, green: 0.13, blue: 0.16, alpha: 1).cgColor]
        layer?.addSublayer(screen)
        box(Self.base, 0.07, 14)
        let high = Self.base.height - 24, wide = min(high * sheet.width / sheet.height, Self.base.width - 60)
        pad = NSRect(x: Self.base.midX - wide / 2, y: Self.base.minY + 12, width: wide, height: high)
        box(pad, 0.09, 10)
        dots.frame = pad
        for (place, frame) in places() {
            let spot = Spot(place, frame) { chosen(place) }
            spots[place] = spot
            addSubview(spot)
        }
        layer?.addSublayer(dots)
        dots.zPosition = 10
    }
    required init?(coder: NSCoder) { nil }

    private func box(_ frame: NSRect, _ light: CGFloat, _ round: CGFloat) {
        let made = CALayer()
        made.frame = frame
        made.cornerRadius = round
        made.cornerCurve = .continuous
        made.backgroundColor = NSColor.white.withAlphaComponent(light).cgColor
        layer?.addSublayer(made)
    }

    private func places() -> [(Place, NSRect)] {
        let l = Self.lid, p = pad, c: CGFloat = 30, t: CGFloat = 18
        return [
            (.frameLeft, NSRect(x: l.minX + 3, y: l.minY + 40, width: t, height: l.height - 60)),
            (.frameTop, NSRect(x: l.minX + 60, y: l.minY + 3, width: l.width - 120, height: t)),
            (.frameRight, NSRect(x: l.maxX - t - 3, y: l.minY + 40, width: t, height: l.height - 60)),
            (.topLeft, NSRect(x: p.minX, y: p.minY, width: c, height: c)),
            (.top, NSRect(x: p.minX + c + 4, y: p.minY, width: p.width - 2 * c - 8, height: t)),
            (.topRight, NSRect(x: p.maxX - c, y: p.minY, width: c, height: c)),
            (.left, NSRect(x: p.minX, y: p.minY + c + 4, width: t, height: p.height - 2 * c - 8)),
            (.right, NSRect(x: p.maxX - t, y: p.minY + c + 4, width: t, height: p.height - 2 * c - 8)),
            (.bottomLeft, NSRect(x: p.minX, y: p.maxY - c, width: c, height: c)),
            (.bottom, NSRect(x: p.minX + c + 4, y: p.maxY - t, width: p.width - 2 * c - 8, height: t)),
            (.bottomRight, NSRect(x: p.maxX - c, y: p.maxY - c, width: c, height: c)),
        ]
    }

    func show(_ plan: Plan, chosen: Place, asleep: Set<Place>) {
        for (place, spot) in spots { spot.show(chosen: place == chosen, does: plan.does(place), asleep: asleep.contains(place), words: Self.words(plan, place), sign: Self.sign(plan, place)) }
    }
    static func sign(_ plan: Plan, _ place: Place) -> String? {
        if place.isEdge { return plan.glide(place) == .nothing ? nil : plan.glide(place).symbol }
        return [Way.twice, .once].map { plan.deed(place, $0) }.first { $0.isReady }?.kind.symbol
    }
    static func words(_ plan: Plan, _ place: Place) -> String {
        if place.isEdge { return plan.glide(place).title(upright: place.upright) }
        let all = place.ways.filter { plan.deed(place, $0).isReady }.map { "\($0.name.lowercased()): \(plan.deed(place, $0).words)" }
        return all.isEmpty ? "Nothing" : all.joined(separator: ", ")
    }
    func focus(_ place: Place) { if let spot = spots[place] { window?.makeFirstResponder(spot) } }
    func light(_ place: Place) { spots[place]?.light() }

    func fingers(_ all: [Finger], _ sheet: Pad.Sheet) {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        dots.sublayers = all.isEmpty ? nil : all.prefix(11).map { finger in
            let dot = CALayer(), size: CGFloat = 16
            dot.frame = NSRect(x: finger.x / sheet.width * pad.width - size / 2, y: (1 - finger.y / sheet.height) * pad.height - size / 2, width: size, height: size)
            dot.cornerRadius = size / 2
            dot.backgroundColor = Look.mint.withAlphaComponent(0.85).cgColor
            return dot
        }
        CATransaction.commit()
    }
}

/// One place: dim when it does nothing, green when it does.
private final class Spot: NSButton {
    private let place: Place, job: () -> Void
    private var chosen = false, does = false, asleep = false
    private var over = false { didSet { paint() } }
    private let face = CALayer(), sign = NSImageView()

    init(_ place: Place, _ frame: NSRect, _ job: @escaping () -> Void) {
        (self.place, self.job) = (place, job)
        super.init(frame: frame)
        title = ""
        isBordered = false
        wantsLayer = true
        face.frame = bounds.insetBy(dx: 2, dy: 2)
        face.cornerRadius = min(face.frame.width, face.frame.height) / (place.isCorner ? 3.2 : 2)
        face.cornerCurve = .continuous
        layer?.addSublayer(face)
        sign.frame = NSRect(x: bounds.midX - 9, y: bounds.midY - 7, width: 18, height: 14)
        sign.contentTintColor = .white
        sign.setAccessibilityElement(false)
        addSubview(sign)
        (target, action) = (self, #selector(go))
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInKeyWindow, .inVisibleRect], owner: self))
    }
    required init?(coder: NSCoder) { nil }

    func show(chosen: Bool, does: Bool, asleep: Bool, words: String, sign: String?) {
        self.sign.image = sign.flatMap { NSImage(systemSymbolName: $0, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: place.isCorner ? 12 : place.upright || place == .frameLeft || place == .frameRight ? 7.5 : 9.5, weight: .bold)) }
        self.sign.alphaValue = asleep ? 0.45 : 1
        (self.chosen, self.does, self.asleep) = (chosen, does, asleep)
        toolTip = "\(place.name): \(words)"
        setAccessibilityLabel(place.name)
        setAccessibilityValue(asleep ? "\(words), not working yet" : words)
        paint()
    }
    private func paint() {
        let on = does && !asleep
        face.backgroundColor = (on ? Look.mint.withAlphaComponent(over || chosen ? 0.75 : 0.42) : NSColor.white.withAlphaComponent(over || chosen ? 0.32 : 0.14)).cgColor
        face.borderWidth = chosen ? 2 : 0
        face.borderColor = NSColor.white.cgColor
    }
    func light() {
        let flash = CABasicAnimation(keyPath: "backgroundColor")
        (flash.fromValue, flash.duration) = (NSColor.white.cgColor, Look.calm ? 0.2 : 0.7)
        face.add(flash, forKey: "light")
    }
    override func mouseEntered(with event: NSEvent) { over = true }
    override func mouseExited(with event: NSEvent) { over = false }
    override var focusRingMaskBounds: NSRect { bounds }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: face.cornerRadius, yRadius: face.cornerRadius).fill() }
    @objc private func go() { job() }
}
