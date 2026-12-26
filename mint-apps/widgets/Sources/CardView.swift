// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// One widget on the desktop: a window that lies on the wallpaper, over the desktop's icons and under every other window.

import AppKit

@MainActor
final class CardView: Drawn {
    let card: Card
    /// nil in the window where widgets are chosen: there it is only looked at.
    weak var board: Board?
    private var inside = false { didSet { needsDisplay = true } }
    private var pressed: NSPoint?, start = NSPoint.zero, dragging = false
    private var link: CADisplayLink?, moves: [(began: CFTimeInterval, long: Double, step: (Double) -> Void)] = []
    var look: Tone { didSet { if look != oldValue { settle() } } }

    /// What decides the colours: the app's options and the card's own.
    struct Tone: Equatable {
        var hue: Hue, dark: Bool, glass: Bool
        /// Another hue for what stands out; all cards on a quiet ground; all in one tone.
        var accent: Hue?, quiet = false, one = false
        var corner: CGFloat = 30, letters = NSFontDescriptor.SystemDesign.rounded
    }

    init(_ card: Card, look: Tone, board: Board?) {
        self.card = card
        self.look = look
        self.board = board
        super.init(frame: NSRect(origin: .zero, size: card.size.points))
        wantsLayer = true
        layerContentsRedrawPolicy = .onSetNeedsDisplay
        card.view = self
        card.redraw = { [weak self] in self?.needsDisplay = true }
        card.save = { [weak self] in self?.board?.save() }
        card.animate = { [weak self] long, step in self?.animate(long, step) }
        card.replan = { [weak self] in if let self { self.board?.replan(self.card) } }
        card.ring = { [weak self] in if self?.board != nil { NSSound(named: "Glass")?.play() } }
        card.attach(to: self)
        settle()
    }

    required init?(coder: NSCoder) { fatalError("not used") }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var acceptsFirstResponder: Bool { card.typed }
    override var mouseDownCanMoveWindow: Bool { false }

    override var palette: Palette {
        let own = Hue.of(card.item.color), hue = own ?? look.hue
        let tint = own != nil || look.one ? 0.0 : card.kind.tint == .second ? 55 : card.kind.tint == .third ? -50 : 0
        return Palette(hue.turned(tint), dark: look.dark, plain: look.quiet || (own == nil && card.kind.tint == .plain), accent: own == nil ? look.accent : nil)
    }

    private func settle() {
        (window as? CardWindow)?.fit()
        appearance = NSAppearance(named: look.dark ? .darkAqua : .aqua)
        arrange()
        needsDisplay = true
    }
    /// The places to write on it, in its colours and letters.
    func arrange() { Canvas.letters = look.letters; card.arrange(palette) }

    // --- drawing

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        let scale = window?.backingScaleFactor ?? 2
        guard let shot = shot(bounds, scale: scale) else { return }
        layer?.contentsScale = scale
        layer?.contents = shot
        if let window = window as? CardWindow, !window.fits { DispatchQueue.main.async { MainActor.assumeIsolated { window.fit() } } }
    }

    override func viewDidChangeBackingProperties() { super.viewDidChangeBackingProperties(); needsDisplay = true }

    override func paint(_ canvas: Canvas) {
        Canvas.letters = look.letters
        canvas.corner = look.corner
        if !card.bare { canvas.pill(bounds, canvas.palette.card.withAlphaComponent(look.glass ? 0.62 : 1), corner: look.corner) }
        NSGraphicsContext.saveGraphicsState()
        if !card.bare { NSBezierPath(roundedRect: bounds, xRadius: look.corner, yRadius: look.corner).addClip() }
        card.draw(canvas)
        NSGraphicsContext.restoreGraphicsState()
        if inside, board != nil {                       // the handle: where its menu is
            let color = canvas.palette.ink.withAlphaComponent(hover == "handle" ? 0.85 : 0.35)
            for n in -1...1 { canvas.pill(CGRect(x: handle.midX + CGFloat(n) * 7 - 1.75, y: handle.midY - 1.75, width: 3.5, height: 3.5), color) }
        }
    }

    private var handle: CGRect { CGRect(x: bounds.midX - 18, y: 1, width: 36, height: 13) }

    private func animate(_ long: Double, _ step: @escaping (Double) -> Void) {
        if Look.calm || window == nil { step(1); needsDisplay = true; return }
        moves.append((CACurrentMediaTime(), long, step))
        if link == nil {
            link = displayLink(target: self, selector: #selector(frame(_:)))
            link?.add(to: .main, forMode: .common)
        }
    }

    @objc private func frame(_ link: CADisplayLink) {
        let now = CACurrentMediaTime()
        for move in moves {
            let part = min(1, (now - move.began) / move.long)
            move.step(part >= 1 ? 1 : 1 - pow(1 - part, 3) * cos(part * 7))         // a soft spring
        }
        moves.removeAll { now - $0.began >= $0.long }
        needsDisplay = true
        if moves.isEmpty { self.link?.invalidate(); self.link = nil }
    }

    // --- the pointer

    override func find(_ point: NSPoint) -> String? { handle.insetBy(dx: -4, dy: -2).contains(point) ? "handle" : super.find(point) }
    override func mouseEntered(with event: NSEvent) { inside = true }
    override func mouseExited(with event: NSEvent) { inside = false; super.mouseExited(with: event) }

    override func mouseDown(with event: NSEvent) {
        guard board != nil else { return }
        if event.modifierFlags.contains(.control) { return menu(event) }
        down = find(event)
        pressed = NSEvent.mouseLocation
        start = window?.frame.origin ?? .zero
        dragging = false
        if card.typed { window?.makeKey(); window?.makeFirstResponder(self) }
    }

    override func mouseDragged(with event: NSEvent) {
        guard let pressed, let window, let board, !board.locked else { return }
        let now = NSEvent.mouseLocation, by = NSPoint(x: now.x - pressed.x, y: now.y - pressed.y)
        if !dragging, hypot(by.x, by.y) < 5 { return }
        if !dragging { dragging = true; down = nil }
        window.setFrameOrigin(NSPoint(x: start.x + by.x, y: start.y + by.y))
    }

    override func mouseUp(with event: NSEvent) {
        let key = down, was = dragging
        down = nil
        pressed = nil
        dragging = false
        if was { board?.dropped(self); return }
        guard let key, key == find(event) else { return }
        if key == "handle" { menu(event) } else { press(key) }
    }

    override func rightMouseDown(with event: NSEvent) { menu(event) }
    private func menu(_ event: NSEvent) {
        guard let board else { return }
        NSMenu.popUpContextMenu(board.menu(for: self), with: event, for: self)
    }

    private var rolled: CGFloat = 0
    override func scrollWheel(with event: NSEvent) {
        rolled += event.scrollingDeltaY * (event.hasPreciseScrollingDeltas ? 1 : 20)
        let rows = Int(rolled / 20)
        if rows != 0 { rolled -= CGFloat(rows) * 20; card.scroll(-rows) }
    }

    override func keyDown(with event: NSEvent) { if !card.key(event) { super.keyDown(with: event) } }

    // --- VoiceOver

    override func accessibilityLabel() -> String? { ([card.kind.name] + words).joined(separator: ", ") }
    override func accessibilityPerformShowMenu() -> Bool {
        guard let board, let window else { return false }
        return board.menu(for: self).popUp(positioning: nil, at: NSPoint(x: bounds.midX, y: 14), in: window.contentView)
    }
}

@MainActor
final class CardWindow: NSPanel {
    let view: CardView

    init(_ view: CardView) {
        self.view = view
        super.init(contentRect: view.frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        level = CardWindow.lying
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        hidesOnDeactivate = false
        isReleasedWhenClosed = false
        becomesKeyOnlyIfNeeded = true
        animationBehavior = .none
        collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle, .fullScreenNone]
        dress()
    }

    /// Just over the desktop's icons.
    static let lying = NSWindow.Level(rawValue: Int(CGWindowLevelForKey(.desktopIconWindow)) + 1)

    override var canBecomeKey: Bool { view.card.typed }
    override var canBecomeMain: Bool { false }
    override func performKeyEquivalent(with event: NSEvent) -> Bool { editKeys(event, in: self) || super.performKeyEquivalent(with: event) }

    /// It has blur behind it, or none, as its card wants it now.
    var fits: Bool {
        let blurs = view.look.glass && !view.card.bare
        return (contentView is NSVisualEffectView) == blurs && (!blurs || corner == view.look.corner)
    }
    private var corner: CGFloat = 0
    func fit() { if !fits { dress() } }

    /// The blurred wallpaper under a see-through card.
    func dress() {
        view.removeFromSuperview()
        view.frame = NSRect(origin: .zero, size: view.card.size.points)
        guard view.look.glass, !view.card.bare else { contentView = view; return }
        let blur = NSVisualEffectView(frame: view.frame), corner = view.look.corner
        self.corner = corner
        blur.material = .hudWindow
        blur.blendingMode = .behindWindow
        blur.state = .active
        let mask = NSImage(size: NSSize(width: corner * 2 + 1, height: corner * 2 + 1), flipped: false) { rect in
            NSBezierPath(roundedRect: rect, xRadius: corner, yRadius: corner).fill()
            return true
        }
        mask.capInsets = NSEdgeInsets(top: corner, left: corner, bottom: corner, right: corner)
        mask.resizingMode = .stretch
        blur.maskImage = mask
        contentView = blur
        blur.addSubview(view)
    }
}
