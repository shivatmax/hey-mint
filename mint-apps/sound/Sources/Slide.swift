// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The slider: a thick bar as in Control Center, easy to catch. An app's has a mark at 100 %, where it holds on a little.

import AppKit

extension Look {
    /// Louder than something can be by itself.
    static let over = NSColor(srgbRed: 1, green: 0.72, blue: 0.36, alpha: 1)
}

@MainActor
final class Slide: NSView {
    static let high: CGFloat = 20
    private static let inset: CGFloat = 2, hold = 0.035       // hold: how near 100 % is 100 %

    let most: Double, main: Bool
    var onMove: ((Double) -> Void)?, onMute: (() -> Void)?, onBack: (() -> Void)?
    private(set) var level = 0.0
    var muted = false { didSet { if muted != oldValue { place() } } }
    var isEnabled = true { didSet { if isEnabled != oldValue { place() } } }
    private(set) var isHeld = false
    private let track = CALayer(), fill = CALayer(), over = CALayer(), mark = CALayer(), knob = CALayer()

    /// `main`: the Mac's own volume. It ends at 100 % and has no mark.
    init(main: Bool) {
        (self.main, most) = (main, main ? 1 : Loudness.most)
        super.init(frame: NSRect(x: 0, y: 0, width: 200, height: Slide.high))
        wantsLayer = true
        layer?.masksToBounds = false
        for part in [track, over, fill, mark, knob] { layer?.addSublayer(part) }
        track.cornerRadius = Slide.high / 2
        track.backgroundColor = NSColor.white.withAlphaComponent(0.13).cgColor
        fill.cornerRadius = Slide.high / 2
        over.cornerRadius = Slide.high / 2
        over.backgroundColor = Look.over.cgColor
        mark.backgroundColor = NSColor.white.withAlphaComponent(0.35).cgColor
        mark.cornerRadius = 1
        mark.isHidden = main
        knob.backgroundColor = NSColor.white.cgColor
        knob.cornerRadius = Slide.high / 2 - Slide.inset
        knob.shadowOpacity = 0.25
        knob.shadowRadius = 1.5
        knob.shadowOffset = .zero
        setAccessibilityRole(.slider)
        setAccessibilityElement(true)
        place()
    }
    required init?(coder: NSCoder) { nil }

    func set(_ level: Double) {
        guard level != self.level else { return }
        self.level = min(max(level, 0), most)
        place()
    }

    // --- where things are

    private var room: (from: CGFloat, width: CGFloat) { let r = Slide.high / 2; return (r, max(1, bounds.width - 2 * r)) }
    private func x(_ level: Double) -> CGFloat { room.from + room.width * CGFloat(level / most) }
    func level(at x: CGFloat) -> Double {
        let free = min(max(Double((x - room.from) / room.width), 0), 1) * most
        return !main && abs(free - 1) < Slide.hold ? 1 : (free * 100).rounded() / 100
    }

    override func setFrameSize(_ size: NSSize) { super.setFrameSize(size); place() }
    private func place() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        let middle = x(level), r = Slide.high / 2, off = muted || !isEnabled
        track.frame = bounds
        let calm = min(middle, x(1)), loud = level > 1 && !off
        fill.frame = NSRect(x: 0, y: 0, width: loud ? calm : middle + r, height: Slide.high)
        let color = off ? NSColor.white.withAlphaComponent(0.22) : main ? NSColor.white.withAlphaComponent(0.72) : Look.mint
        fill.backgroundColor = color.cgColor
        over.isHidden = !loud
        fill.isHidden = !isEnabled
        over.frame = NSRect(x: calm - 2 * r, y: 0, width: max(0, middle + 3 * r - calm), height: Slide.high)      // (it begins behind the green)
        let there = level == 1 || abs(x(1) - middle) < r + 2
        mark.isHidden = main || there || !isEnabled
        mark.frame = NSRect(x: x(1) - 1, y: Slide.high / 2 - 4, width: 2, height: 8)
        mark.backgroundColor = (level > 1 ? NSColor.black : NSColor.white).withAlphaComponent(0.35).cgColor
        let side = Slide.high - 2 * Slide.inset
        knob.frame = NSRect(x: middle - side / 2, y: Slide.inset, width: side, height: side)
        knob.opacity = isEnabled ? (muted ? 0.6 : 1) : 0
        CATransaction.commit()
    }

    // --- the pointer

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var mouseDownCanMoveWindow: Bool { false }

    override func mouseDown(with event: NSEvent) {
        guard isEnabled else { return }
        if event.clickCount == 2, !main { onBack?(); return }
        isHeld = true
        move(to: convert(event.locationInWindow, from: nil).x)
    }
    override func mouseDragged(with event: NSEvent) { if isHeld { move(to: convert(event.locationInWindow, from: nil).x) } }
    override func mouseUp(with event: NSEvent) { isHeld = false }
    /// The window closes in the middle of a drag.
    func letGo() { isHeld = false }
    private func move(to x: CGFloat) {
        let new = level(at: x)
        if new == 1, level != 1, !main { NSHapticFeedbackManager.defaultPerformer.perform(.alignment, performanceTime: .now) }
        change(to: new)
    }
    private func change(to new: Double) {
        guard isEnabled, new != level || muted else { return }
        muted = false
        set(new)
        onMove?(level)
    }

    /// Two fingers sideways, or a mouse's wheel when there is nothing to scroll.
    override func scrollWheel(with event: NSEvent) {
        let scrolls = enclosingScrollView.map { ($0.documentView?.frame.height ?? 0) > $0.contentSize.height + 1 } ?? false
        let sideways = abs(event.scrollingDeltaX) > abs(event.scrollingDeltaY)
        guard isEnabled, sideways || !scrolls else { return super.scrollWheel(with: event) }
        let natural: CGFloat = event.isDirectionInvertedFromDevice ? 1 : -1      // (fingers to the right or up: louder, however the Mac scrolls)
        let way = sideways ? event.scrollingDeltaX * natural : -event.scrollingDeltaY * natural
        guard way != 0, event.momentumPhase.isEmpty else { return }
        gathered += Double(way) * (event.hasPreciseScrollingDeltas ? 0.0035 : 0.03)
        let steps = (gathered * 100).rounded(.towardZero) / 100
        guard steps != 0 else { return }
        gathered -= steps
        change(to: min(max(((level + steps) * 100).rounded() / 100, 0), most))
    }
    private var gathered = 0.0

    // --- the keyboard and VoiceOver

    override var acceptsFirstResponder: Bool { isEnabled }
    override func becomeFirstResponder() -> Bool {
        if let row = superview, row.enclosingScrollView != nil { row.scrollToVisible(row.bounds) }
        return super.becomeFirstResponder()
    }
    override var focusRingMaskBounds: NSRect { bounds }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: Slide.high / 2, yRadius: Slide.high / 2).fill() }
    override func keyDown(with event: NSEvent) {
        switch event.keyCode {
        case 123: nudge(-0.05)
        case 124: nudge(0.05)
        case 125: window?.selectNextKeyView(nil)
        case 126: window?.selectPreviousKeyView(nil)
        case 49, 46: onMute?()                               // space, M
        default: super.keyDown(with: event)
        }
    }
    private func nudge(_ by: Double) { change(to: min(max(((level + by) * 20).rounded() / 20, 0), most)) }

    override func isAccessibilityEnabled() -> Bool { isEnabled }
    override func accessibilityValue() -> Any? { NSNumber(value: Int((level * 100).rounded())) }
    override func accessibilityValueDescription() -> String? { muted ? "silent" : "\(Int((level * 100).rounded())) percent" }
    override func accessibilityMinValue() -> Any? { NSNumber(value: 0) }
    override func accessibilityMaxValue() -> Any? { NSNumber(value: Int(most * 100)) }
    override func accessibilityPerformIncrement() -> Bool { nudge(0.05); return isEnabled }
    override func accessibilityPerformDecrement() -> Bool { nudge(-0.05); return isEnabled }
    override func setAccessibilityValue(_ value: Any?) { if let number = value as? NSNumber { change(to: min(max(number.doubleValue / 100, 0), most)) } }
}

/// A small round button with a symbol.
@MainActor
final class Sign: NSButton {
    private var job: (() -> Void)?, now = "", strong = false
    init(_ symbol: String, _ words: String, size: CGFloat = 24, _ job: @escaping () -> Void) {
        super.init(frame: NSRect(x: 0, y: 0, width: size, height: size))
        self.job = job
        isBordered = false
        imagePosition = .imageOnly
        wantsLayer = true
        layer?.cornerRadius = size / 2
        (target, action) = (self, #selector(go))
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self))
        put(symbol, words)
    }
    required init?(coder: NSCoder) { nil }
    func put(_ symbol: String, _ words: String, strong: Bool = false) {
        if now != symbol || strong != self.strong {
            (now, self.strong) = (symbol, strong)
            image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 12, weight: .semibold))
            contentTintColor = strong ? NSColor(srgbRed: 1, green: 0.55, blue: 0.5, alpha: 1) : Look.soft
        }
        setAccessibilityLabel(words)
        toolTip = words
    }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseEntered(with event: NSEvent) { layer?.backgroundColor = NSColor.white.withAlphaComponent(0.12).cgColor }
    override func mouseExited(with event: NSEvent) { layer?.backgroundColor = nil }
    override var focusRingMaskBounds: NSRect { bounds }
    override func drawFocusRingMask() { NSBezierPath(ovalIn: bounds).fill() }
    @objc private func go() { job?() }
}

/// Three little bars beside an app that plays. The Mac's own animation moves them: nothing here runs.
@MainActor
final class Bars: NSView {
    private var on = false
    init() {
        super.init(frame: NSRect(x: 0, y: 0, width: 13, height: 11))
        wantsLayer = true
        for n in 0..<3 {
            let bar = CALayer()
            bar.frame = NSRect(x: CGFloat(n) * 4.5, y: 0, width: 3, height: 11)
            bar.anchorPoint = NSPoint(x: 0.5, y: 0)
            bar.position = NSPoint(x: CGFloat(n) * 4.5 + 1.5, y: 0)
            bar.cornerRadius = 1.5
            bar.backgroundColor = Look.mint.cgColor
            bar.transform = CATransform3DMakeScale(1, Bars.rest[n], 1)
            layer?.addSublayer(bar)
        }
        isHidden = true
        setAccessibilityElement(false)
    }
    required init?(coder: NSCoder) { nil }
    private static let rest: [CGFloat] = [0.55, 0.95, 0.7]
    func set(_ on: Bool) {
        guard on != self.on else { return }
        self.on = on
        isHidden = !on
        for (n, bar) in (layer?.sublayers ?? []).enumerated() {
            bar.removeAllAnimations()
            guard on, !Look.calm else { continue }
            let move = CABasicAnimation(keyPath: "transform.scale.y")
            (move.fromValue, move.toValue, move.duration) = (0.3, 1.0, [0.42, 0.56, 0.36][n])
            (move.autoreverses, move.repeatCount) = (true, .infinity)
            move.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            move.timeOffset = [0, 0.3, 0.15][n]
            bar.add(move, forKey: "play")
        }
    }
}
