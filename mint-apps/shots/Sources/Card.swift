// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The small card after a shot: what was done with it, and what else can be done. It goes by itself, but never from under the pointer.

import AppKit

@MainActor
final class Cards {
    enum Act { case open, copy, hide, pin, show, trash, gif, close }
    var onAct: ((Act, Card) -> Void)?, onGone: ((Shot) -> Void)?
    private(set) var all: [Card] = []
    private var isQuiet = false
    var seconds = 10.0, left = false
    static let most = 3

    /// `quiet`: nothing on the screen, for the checks.
    func show(_ shot: Shot, words: String, warm: Bool = false, quiet: Bool = false) -> Card {
        isQuiet = quiet
        if let card = all.first(where: { $0.shot === shot }) { card.say(words, warm: warm); card.dress(); arrange(); card.wait(seconds); return card }
        while all.count >= Cards.most, let old = all.first(where: { !$0.isBusy }) { close(old) }          // (one that is at work still has something to say)
        let card = Card(shot, words, warm: warm)
        card.onAct = { [weak self, weak card] act in if let self, let card { self.onAct?(act, card) } }
        card.onLate = { [weak self, weak card] in if let self, let card { self.close(card) } }
        all.append(card)
        arrange()
        card.wait(seconds)
        return card
    }

    func close(_ card: Card, forget: Bool = true) {
        guard let at = all.firstIndex(where: { $0 === card }) else { return }
        all.remove(at: at)
        card.end()
        if forget { onGone?(card.shot) }
        arrange()
    }

    /// The newest at the bottom, in the corner of the screen it was taken on.
    private func arrange() {
        guard !isQuiet else { return }
        var y: [NSScreen: CGFloat] = [:]
        for card in all.reversed() {
            guard let screen = card.shot.screen.flatMap({ s in NSScreen.screens.first { $0 == s } }) ?? NSScreen.main ?? NSScreen.screens.first else { continue }
            let room = screen.visibleFrame, up = y[screen] ?? room.minY + 18, size = card.size
            card.panel.show(NSRect(x: left ? room.minX + 18 : room.maxX - size.width - 18, y: up, width: size.width, height: size.height))
            y[screen] = up + size.height + 12
        }
    }
}

@MainActor
final class Card {
    static let wide: CGFloat = 248
    let shot: Shot, panel = GlassPanel()
    var onAct: ((Cards.Act) -> Void)?, onLate: (() -> Void)?
    private(set) var size = NSSize.zero
    private var words: String, warm: Bool, line: NSTextField?, timer: Timer?, buttons: [Cards.Act: Soft] = [:], thumb: Thumb?, busy = false

    init(_ shot: Shot, _ words: String, warm: Bool) {
        (self.shot, self.words, self.warm) = (shot, words, warm)
        dress()
    }

    func dress() {
        let glass = panel.glass, wide = Card.wide, inner = wide - 20
        glass.subviews.forEach { $0.removeFromSuperview() }
        buttons = [:]
        let shape = shot.size.width > 0 && shot.size.height > 0 ? shot.size.height / shot.size.width : 0.6
        let high = min(150, max(54, inner * shape)).rounded()
        size = NSSize(width: wide, height: high + 78)
        let thumb = Thumb(shot, frame: NSRect(x: 10, y: 68, width: inner, height: high))
        thumb.onClick = { [weak self] in self?.onAct?(.open) }
        glass.addSubview(thumb)
        self.thumb = thumb
        let line = label(words, size: 11.5, weight: .medium, color: warm ? Look.warm : Look.soft)
        line.frame = NSRect(x: 12, y: 46, width: inner - 4, height: 15)
        line.toolTip = words
        glass.addSubview(line)
        self.line = line
        let acts: [(Cards.Act, String, String)] = shot.isFilm
            ? [(.open, "play.fill", "Play it"), (.copy, "doc.on.doc", "Copy the file"), (.gif, "GIF", "Make a GIF of it"), (.show, "folder", "Show it in Finder"), (.trash, "trash", "Move it to the Trash")]
            : [(.open, "pencil.tip.crop.circle", "Mark it up"), (.hide, "eye.slash", "Hide private things in it"), (.copy, "doc.on.doc", "Copy it"), (.pin, "pin", "Keep it on top of other windows"),
               (.show, "folder", "Show it in Finder"), (.trash, "trash", "Throw it away")]
        var x: CGFloat = 10
        let step = (inner - 30) / CGFloat(max(1, acts.count - 1))
        for (act, sign, hint) in acts where act != .show || shot.file != nil {
            let button = sign == "GIF" ? Soft.make("GIF", hint: hint, high: 30) { [weak self] in self?.onAct?(act) } : Soft.make(symbol: sign, hint: hint, high: 30) { [weak self] in self?.onAct?(act) }
            if sign == "GIF" { button.setFrameSize(NSSize(width: 40, height: 30)) }
            button.setFrameOrigin(NSPoint(x: min(x, wide - 10 - button.frame.width).rounded(), y: 10))
            x += step
            glass.addSubview(button)
            buttons[act] = button
        }
        let close = Soft.make(symbol: "xmark", hint: "Close", high: 22) { [weak self] in self?.onAct?(.close) }
        close.setFrameOrigin(NSPoint(x: wide - 36, y: 68 + high - 26))
        close.layer?.backgroundColor = CGColor(gray: 0, alpha: 0.5)
        glass.addSubview(close)
        panel.setAccessibilityLabel(shot.isFilm ? "Recording" : "Screenshot")
        work(busy)
    }

    func say(_ words: String, warm: Bool = false) {
        (self.words, self.warm) = (words, warm)
        guard let line else { return }
        (line.stringValue, line.toolTip, line.textColor) = (words, words, warm ? Look.warm : Look.soft)
    }
    /// Something is being done with it: it stays, and nothing else can be started, or a picture whose private things are being looked for would get away as it is.
    func work(_ on: Bool, _ words: String? = nil) {
        busy = on
        if let words { say(words) }
        buttons.values.forEach { $0.isEnabled = !on }
        thumb?.rests = on
    }
    var isBusy: Bool { busy }

    func wait(_ seconds: Double) {
        timer?.invalidate()
        timer = nil
        guard seconds > 0 else { return }
        let timer = Timer(timeInterval: seconds, repeats: false) { [weak self] _ in MainActor.assumeIsolated {
            guard let self else { return }
            if self.busy || self.panel.frame.insetBy(dx: -8, dy: -8).contains(NSEvent.mouseLocation) || self.panel.glass.subviews.contains(where: { ($0 as? Thumb)?.drags == true }) { self.wait(2) } else { self.onLate?() }
        } }
        timer.tolerance = 0.3
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }
    func end() {
        timer?.invalidate()
        timer = nil
        panel.hide()
        panel.contentView = nil
    }
}

/// The small picture. A click opens it, and it can be dragged into any app as a file.
@MainActor
final class Thumb: NSView, NSDraggingSource {
    private let shot: Shot
    var onClick: (() -> Void)?
    private(set) var drags = false
    var rests = false
    private var down: NSPoint?

    init(_ shot: Shot, frame: NSRect) {
        self.shot = shot
        super.init(frame: frame)
        wantsLayer = true
        layer?.backgroundColor = CGColor(gray: 1, alpha: 0.06)
        (layer!.cornerRadius, layer!.cornerCurve, layer!.masksToBounds) = (10, .continuous, true)
        layer?.contents = shot.small
        layer?.contentsGravity = shot.size.height > shot.size.width * 1.6 ? .resizeAspectFill : .resizeAspect
        if shot.isFilm {
            let time = label(Thumb.time(shot.seconds), size: 11, weight: .semibold), back = NSView(frame: NSRect(x: 8, y: 8, width: 46, height: 20))
            back.wantsLayer = true
            back.layer?.backgroundColor = CGColor(gray: 0, alpha: 0.6)
            back.layer?.cornerRadius = 10
            time.alignment = .center
            time.frame = NSRect(x: 0, y: 3, width: 46, height: 14)
            back.addSubview(time)
            addSubview(back)
        }
        toolTip = shot.isFilm ? "Click to play it, or drag it into another app" : "Click to mark it up, or drag it into another app"
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel(shot.isFilm ? "Recording, \(Thumb.time(shot.seconds)). Play it" : "Screenshot. Mark it up")
    }
    required init?(coder: NSCoder) { nil }
    static func time(_ seconds: Double) -> String { String(format: "%d:%02d", Int(seconds) / 60, Int(seconds) % 60) }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func hitTest(_ point: NSPoint) -> NSView? { super.hitTest(point) == nil ? nil : self }
    override func mouseDown(with event: NSEvent) { down = event.locationInWindow }
    override func mouseUp(with event: NSEvent) { if down != nil, !drags, !rests { onClick?() }; down = nil }
    override func accessibilityPerformPress() -> Bool { if !rests { onClick?() }; return !rests }
    override func mouseDragged(with event: NSEvent) {
        guard let down, !drags, !rests, hypot(event.locationInWindow.x - down.x, event.locationInWindow.y - down.y) > 4, let url = shot.now, FileManager.default.fileExists(atPath: url.path) else { return }
        let item = NSDraggingItem(pasteboardWriter: url as NSURL)
        item.setDraggingFrame(bounds, contents: shot.small.map { NSImage(cgImage: $0, size: fitted) })
        drags = true
        beginDraggingSession(with: [item], event: event, source: self)
    }
    private var fitted: NSSize {
        guard let small = shot.small else { return bounds.size }
        let part = min(bounds.width / CGFloat(small.width), bounds.height / CGFloat(small.height))
        return NSSize(width: CGFloat(small.width) * part, height: CGFloat(small.height) * part)
    }
    func draggingSession(_ session: NSDraggingSession, sourceOperationMaskFor context: NSDraggingContext) -> NSDragOperation { .copy }
    func draggingSession(_ session: NSDraggingSession, endedAt screenPoint: NSPoint, operation: NSDragOperation) { (drags, down) = (false, nil) }
}

/// A picture that stays on top of the other windows. Drag it, scroll or pinch to make it bigger or smaller, double-click to close it.
@MainActor
final class Pin: NSPanel {
    private static var all: [Pin] = []
    private let image: CGImage, unit: CGFloat, shape: CGFloat
    private let cross = Soft.make(symbol: "xmark", hint: "Close", high: 24) {}

    static func add(_ image: CGImage, unit: CGFloat, on screen: NSScreen?) {
        guard let room = (screen ?? NSScreen.main)?.visibleFrame else { return }
        let pin = Pin(image, unit, room)
        all.append(pin)
        pin.orderFrontRegardless()
    }
    static func closeAll() { all.forEach { $0.orderOut(nil) }; all = [] }
    static var count: Int { all.count }

    /// As it was on the screen, or as much smaller as it must be. Big enough to take hold of, but never higher than the screen.
    static func size(_ wide: CGFloat, _ high: CGFloat, _ room: NSSize) -> NSSize {
        let part = min(1, room.width * 0.5 / wide, room.height * 0.6 / high), width = min(max(80, wide * part), room.height * 0.9 * wide / high)
        return NSSize(width: width, height: width * high / wide)
    }

    private init(_ image: CGImage, _ unit: CGFloat, _ room: NSRect) {
        let wide = CGFloat(image.width) / unit, high = CGFloat(image.height) / unit, size = Pin.size(wide, high, room.size)
        (self.image, self.unit, shape) = (image, unit, high / wide)
        let step = CGFloat(Pin.all.count % 6) * 24
        super.init(contentRect: NSRect(x: (room.midX - size.width / 2 + step).rounded(), y: (room.midY - size.height / 2 - step).rounded(), width: size.width, height: size.height),
                   styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        (level, isOpaque, backgroundColor, hasShadow) = (.floating, false, .clear, true)
        (hidesOnDeactivate, isReleasedWhenClosed, isMovableByWindowBackground, animationBehavior) = (false, false, true, .none)
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        let view = PinView(frame: NSRect(origin: .zero, size: size))
        view.wantsLayer = true
        (view.layer!.contents, view.layer!.contentsGravity, view.layer!.cornerRadius, view.layer!.masksToBounds) = (image, .resize, 8, true)
        (view.layer!.borderWidth, view.layer!.borderColor) = (1, CGColor(gray: 0.5, alpha: 0.5))
        view.pin = self
        contentView = view
        (cross.target, cross.action) = (self, #selector(shut))
        cross.layer?.backgroundColor = CGColor(gray: 0, alpha: 0.55)
        cross.isHidden = true
        view.addSubview(cross)
        corner()
        view.addTrackingArea(NSTrackingArea(rect: .zero, options: [.activeAlways, .mouseEnteredAndExited, .inVisibleRect], owner: view))
        let menu = NSMenu()
        for (title, act) in [("Copy", #selector(copyIt)), ("Close", #selector(shut)), ("Close all", #selector(shutAll))] { menu.addItem(withTitle: title, action: act, keyEquivalent: "").target = self }
        view.menu = menu
        view.setAccessibilityElement(true)
        view.setAccessibilityRole(.image)
        view.setAccessibilityLabel("Pinned picture")
    }
    override var canBecomeKey: Bool { true }
    override func cancelOperation(_ sender: Any?) { shut() }
    override func keyDown(with event: NSEvent) { event.keyCode == 53 ? shut() : super.keyDown(with: event) }
    fileprivate func hover(_ on: Bool) { cross.isHidden = !on }
    private func corner() { cross.setFrameOrigin(NSPoint(x: max(2, frame.width - 30), y: frame.height - 30)) }
    @objc func shut() { orderOut(nil); Pin.all.removeAll { $0 === self } }
    @objc private func shutAll() { Pin.closeAll() }
    @objc private func copyIt() { if let png = Keep.png(image, unit: unit) { Keep.copy(png); Say.words("Copied") } }

    /// Bigger or smaller, round its middle.
    fileprivate func grow(_ by: CGFloat) {
        let most = (screen?.frame.width ?? 2000) * 1.5, wide = min(max(frame.width * by, min(80, frame.width)), max(most, 80))
        setFrame(NSRect(x: frame.midX - wide / 2, y: frame.midY - wide * shape / 2, width: wide, height: wide * shape), display: true)
        corner()
    }
}
private final class PinView: NSView {
    weak var pin: Pin?
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func scrollWheel(with event: NSEvent) { pin?.grow(1 + max(-0.2, min(0.2, event.scrollingDeltaY * (event.hasPreciseScrollingDeltas ? 0.004 : 0.04)))) }
    override func magnify(with event: NSEvent) { pin?.grow(1 + event.magnification) }
    override func mouseDown(with event: NSEvent) { if event.clickCount == 2 { pin?.shut() } else { super.mouseDown(with: event) } }
    override func mouseEntered(with event: NSEvent) { pin?.hover(true) }
    override func mouseExited(with event: NSEvent) { pin?.hover(false) }
}
