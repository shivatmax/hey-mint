// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The picture of what will come out: a frame, or a few seconds that play. Below it the part of the video that is kept.

import AVFoundation
import AppKit

@MainActor
final class Stage: Flat {
    private let picture = NSImageView(), screen = AVPlayerLayer(), words = label("", size: 12, color: Look.soft)
    private var player: AVPlayer?, loop: NSObjectProtocol?, file: URL?
    private let sign = NSImageView()
    static var silent = false

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 12
        layer?.cornerCurve = .continuous
        layer?.masksToBounds = true
        layer?.backgroundColor = NSColor.black.cgColor
        picture.imageScaling = .scaleProportionallyUpOrDown
        picture.frame = bounds
        picture.autoresizingMask = [.width, .height]
        picture.setAccessibilityLabel("The new video")
        addSubview(picture)
        screen.videoGravity = .resizeAspect
        screen.isHidden = true
        layer?.addSublayer(screen)
        words.alignment = .center
        words.frame = NSRect(x: 20, y: bounds.midY - 9, width: bounds.width - 40, height: 18)
        words.autoresizingMask = [.width, .minYMargin, .maxYMargin]
        addSubview(words)
        sign.image = NSImage(systemSymbolName: "play.circle.fill", accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 38, weight: .regular))
        sign.contentTintColor = NSColor.white.withAlphaComponent(0.85)
        sign.frame = NSRect(x: bounds.midX - 30, y: bounds.midY - 30, width: 60, height: 60)
        sign.isHidden = true
        addSubview(sign)
    }
    required init?(coder: NSCoder) { nil }

    override func layout() {
        super.layout()
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        screen.frame = bounds
        CATransaction.commit()
    }

    var isPlaying: Bool { player != nil }
    var image: NSImage? { get { picture.image } set { picture.image = newValue; if newValue != nil { say("") } } }
    func say(_ text: String) { words.stringValue = text }

    // It plays once. A click stops it and goes on, and at the end starts it again.
    private(set) var rests = false { didSet { sign.isHidden = !rests; sayWhat() } }
    private var ended = false
    func rest() { if player != nil { player?.pause(); rests = true } }
    func toggle() {
        guard let player else { return }
        if !rests { return rest() }
        if ended { player.seek(to: .zero) }
        (ended, rests) = (false, false)
        player.play()
    }
    private func sayWhat() {
        setAccessibilityElement(player != nil)
        setAccessibilityRole(.button)
        setAccessibilityLabel(rests ? "Play the new video" : "Stop the new video")
    }
    override var acceptsFirstResponder: Bool { player != nil && NSApp.currentEvent?.type != .leftMouseDown }
    override var focusRingMaskBounds: NSRect { bounds }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: 12, yRadius: 12).fill() }
    override func keyDown(with event: NSEvent) { event.keyCode == 49 && player != nil ? toggle() : super.keyDown(with: event) }
    override func hitTest(_ point: NSPoint) -> NSView? { super.hitTest(point) == nil ? nil : self }
    override func mouseDown(with event: NSEvent) { player == nil ? super.mouseDown(with: event) : toggle() }
    override var mouseDownCanMoveWindow: Bool { player == nil }
    override func accessibilityPerformPress() -> Bool { toggle(); return player != nil }

    func play(_ url: URL) {
        stop()
        file = url
        let item = AVPlayerItem(url: url), player = AVPlayer(playerItem: item)
        player.isMuted = Stage.silent
        player.preventsDisplaySleepDuringVideoPlayback = false
        self.player = player
        screen.player = player
        screen.isHidden = false
        loop = NotificationCenter.default.addObserver(forName: .AVPlayerItemDidPlayToEndTime, object: item, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.ended = true; self?.rests = true }
        }
        player.play()
        sayWhat()
    }

    func stop() {
        if let loop { NotificationCenter.default.removeObserver(loop) }
        loop = nil
        player?.pause()
        player = nil
        (ended, rests) = (false, false)
        screen.player = nil
        screen.isHidden = true
        if let file { try? FileManager.default.removeItem(at: file) }
        file = nil
    }
}

/// The whole video as a line: the part that is kept between two handles, and where the picture is from.
@MainActor
final class Track: Flat {
    var long = 1.0, from = 0.0, to = 0.0
    var spot = 0.0 { didSet { needsDisplay = true } }
    override var mouseDownCanMoveWindow: Bool { false }
    /// While it moves, and with true when it is let go.
    var onCut: ((Double, Double, Bool) -> Void)?, onSpot: ((Double, Bool) -> Void)?
    private enum Held { case from, to, spot }
    private var held: Held?
    private static let edge: CGFloat = 9

    private func x(_ time: Double) -> CGFloat { Track.edge + (bounds.width - 2 * Track.edge) * CGFloat(min(1, max(0, time / max(0.001, long)))) }
    private func time(_ x: CGFloat) -> Double { Double(min(1, max(0, (x - Track.edge) / max(1, bounds.width - 2 * Track.edge)))) * long }

    // The dot goes with the arrow keys as well: a second, or ten with Shift. (a click doesn't end what is being typed)
    override var acceptsFirstResponder: Bool { NSApp.currentEvent?.type != .leftMouseDown }
    override var focusRingMaskBounds: NSRect { bounds }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: 8, yRadius: 8).fill() }
    override func keyDown(with event: NSEvent) {
        let far = event.modifierFlags.contains(.shift) ? 10.0 : 1.0
        switch event.keyCode {
        case 123: step(-far)
        case 124: step(far)
        default: super.keyDown(with: event)
        }
    }
    private func step(_ far: Double) {
        spot = min(long, max(0, spot + far))
        onSpot?(spot, true)
    }
    override func isAccessibilityElement() -> Bool { true }
    override func accessibilityRole() -> NSAccessibility.Role? { .slider }
    override func accessibilityValue() -> Any? { "Picture from \(Film.clock(spot.rounded())), kept from \(Film.clock(from)) to \(Film.clock(to))" }
    override func accessibilityPerformIncrement() -> Bool { step(1); return true }
    override func accessibilityPerformDecrement() -> Bool { step(-1); return true }

    override func draw(_ dirty: NSRect) {
        let mid = bounds.midY, a = x(from), b = x(to)
        NSColor.white.withAlphaComponent(0.13).setFill()
        NSBezierPath(roundedRect: NSRect(x: Track.edge, y: mid - 3, width: bounds.width - 2 * Track.edge, height: 6), xRadius: 3, yRadius: 3).fill()
        Look.green.withAlphaComponent(0.75).setFill()
        NSBezierPath(rect: NSRect(x: a, y: mid - 3, width: max(0, b - a), height: 6)).fill()
        for at in [a, b] {
            Look.green.setFill()
            NSBezierPath(roundedRect: NSRect(x: at - 4, y: mid - 9, width: 8, height: 18), xRadius: 4, yRadius: 4).fill()
        }
        NSColor.white.setFill()
        NSBezierPath(ovalIn: NSRect(x: x(spot) - 6, y: mid - 6, width: 12, height: 12)).fill()
    }

    override func mouseDown(with event: NSEvent) {
        let at = convert(event.locationInWindow, from: nil).x, a = abs(at - x(from)), b = abs(at - x(to)), c = abs(at - x(spot))
        held = c <= min(a, b) && c < 9 ? .spot : a < 9 && a <= b ? .from : b < 9 ? .to : .spot
        if held == .from, from == to || (a == b && at > x(to)) { held = .to }
        move(at, false)
    }
    override func mouseDragged(with event: NSEvent) { move(convert(event.locationInWindow, from: nil).x, false) }
    override func mouseUp(with event: NSEvent) { move(convert(event.locationInWindow, from: nil).x, true); held = nil }

    private func move(_ at: CGFloat, _ last: Bool) {
        let time = (time(at) * 10).rounded() / 10, least = min(0.5, long)
        switch held {
        case .from: from = min(time, to - least) < 0 ? 0 : min(time, to - least); needsDisplay = true; onCut?(from, to, last)
        case .to: to = min(long, max(time, from + least)); if time >= (long * 10).rounded(.down) / 10 { to = long }; needsDisplay = true; onCut?(from, to, last)
        case .spot: spot = min(time, long); onSpot?(spot, last)
        case nil: break
        }
    }
}
