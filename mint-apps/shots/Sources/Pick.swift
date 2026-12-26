// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The screen stands still, and one movement says what is wanted: drag for an area, click for a window, click the desktop for everything.
// A bar at the bottom says what is done with it. (Freezing first, and panels that don't take the place of the app in front, so that an
// open menu stays: as in screvia, https://github.com/satotek/screvia. The code is our own.)

import AppKit
import Carbon.HIToolbox

enum Want: Int, CaseIterable {
    case picture, text, long, film
    var title: String { ["Picture", "Copy text", "Long page", "Record"][rawValue] }
    var symbol: String { ["camera.viewfinder", "text.viewfinder", "arrow.up.and.down.text.horizontal", "record.circle"][rawValue] }
    var hint: String {
        ["Drag an area, or click a window. Click the desktop for the whole screen.", "Drag over words, or click a window, and its text is copied.",
         "Choose the part that scrolls: drag it, or click its window.", "Drag an area to record, or click a window."][rawValue]
    }
}

struct Picked {
    let want: Want, still: Still
    let area: CGRect                 // in the screen's points, from its top left corner
    let window: Seen?
}

final class Veil: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

@MainActor
final class Pick {
    private var veils: [Veil] = [], views: [PickView] = [], keys: Held?, done: ((Picked?) -> Void)?
    private(set) var want = Want.picture
    var isOpen: Bool { !veils.isEmpty }

    func open(_ stills: [Still], windows: [Seen], want: Want, loupe: Bool, show: Bool = true, _ done: @escaping (Picked?) -> Void) {
        close(nil)
        (self.done, self.want) = (done, want)
        let first = NSScreen.under
        for still in stills {
            let origin = CGDisplayBounds(still.display).origin, size = still.screen.frame.size
            let view = PickView(still, windows.map { Seen(id: $0.id, frame: $0.frame.offsetBy(dx: -origin.x, dy: -origin.y), layer: $0.layer) }, loupe: loupe, bar: still.screen == first || stills.count == 1)
            view.pick = self
            view.wanted()
            let veil = Veil(contentRect: still.screen.frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
            (veil.level, veil.isOpaque, veil.backgroundColor, veil.hasShadow) = (.screenSaver, true, .black, false)
            (veil.hidesOnDeactivate, veil.isReleasedWhenClosed, veil.animationBehavior, veil.acceptsMouseMovedEvents) = (false, false, .none, true)
            veil.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
            let back = NSView(frame: NSRect(origin: .zero, size: size))
            back.wantsLayer = true
            back.layer?.contents = still.image
            back.layer?.contentsGravity = .resize
            back.addSubview(view)
            veil.contentView = back
            veil.initialFirstResponder = view
            veil.makeFirstResponder(view)
            veils.append(veil)
            views.append(view)
        }
        guard show else { return }
        keys = Held([kVK_Escape: { [weak self] in self?.close(nil) }])
        for (veil, view) in zip(veils, views) { veil.orderFrontRegardless(); view.look() }
        if let at = stills.firstIndex(where: { $0.screen == first }) ?? stills.indices.first { veils[at].makeKey(); veils[at].makeFirstResponder(views[at]) }
        NSCursor.crosshair.set()
    }

    func turn(_ want: Want) {
        self.want = want
        views.forEach { $0.wanted() }
    }

    func close(_ picked: Picked?) {
        keys?.end()
        keys = nil
        for veil in veils { veil.orderOut(nil); veil.contentView = nil }
        (veils, views) = ([], [])
        let job = done
        done = nil
        if job != nil { NSCursor.arrow.set() }
        job?(picked)
    }

    var shown: [PickView] { views }          // (for the checks)
}

@MainActor
final class PickView: Flat {
    weak var pick: Pick?
    private let still: Still, windows: [Seen], hasLoupe: Bool
    private let shade = CAShapeLayer(), line = CAShapeLayer(), size = CATextLayer(), tagBack = CALayer(), glass = CALayer(), glassImage = CALayer(), cross = CAShapeLayer()
    private var from: CGPoint?, now = CGPoint.zero, grip: CGPoint?, drags = false
    private(set) var area: CGRect?, over: Seen?
    private var bar: NSView?, hint: NSTextField?, tools: [Soft] = []
    private static let round: CGFloat = 112, zoom: CGFloat = 8

    init(_ still: Still, _ windows: [Seen], loupe: Bool, bar: Bool) {
        (self.still, self.windows, hasLoupe) = (still, windows, loupe)
        super.init(frame: NSRect(origin: .zero, size: still.screen.frame.size))
        wantsLayer = true
        shade.fillColor = CGColor(gray: 0, alpha: 0.34)
        shade.fillRule = .evenOdd
        (line.fillColor, line.strokeColor, line.lineWidth) = (nil, Look.mint.cgColor, 2)
        (line.shadowColor, line.shadowOpacity, line.shadowRadius, line.shadowOffset) = (CGColor(gray: 0, alpha: 1), 0.5, 2, .zero)
        tagBack.backgroundColor = CGColor(gray: 0.08, alpha: 0.88)
        tagBack.cornerRadius = 7
        (size.fontSize, size.alignmentMode, size.foregroundColor, size.contentsScale) = (12, .center, CGColor(gray: 1, alpha: 1), still.screen.backingScaleFactor)
        size.font = NSFont.monospacedDigitSystemFont(ofSize: 12, weight: .medium)
        tagBack.addSublayer(size)
        (glass.bounds, glass.cornerRadius, glass.borderWidth, glass.borderColor, glass.masksToBounds, glass.backgroundColor) =
            (CGRect(x: 0, y: 0, width: Self.round, height: Self.round), Self.round / 2, 2, CGColor(gray: 1, alpha: 0.9), true, CGColor(gray: 0, alpha: 1))
        glassImage.magnificationFilter = .nearest
        glassImage.contents = still.image
        glass.addSublayer(glassImage)
        let middle = CGMutablePath()
        middle.addRect(CGRect(x: Self.round / 2 - Self.zoom / 2, y: Self.round / 2 - Self.zoom / 2, width: Self.zoom, height: Self.zoom))
        (cross.path, cross.fillColor, cross.strokeColor, cross.lineWidth) = (middle, nil, Look.mint.cgColor, 1.5)
        glass.addSublayer(cross)
        for one in [shade, line, tagBack, glass] as [CALayer] { layer?.addSublayer(one) }
        (tagBack.isHidden, glass.isHidden) = (true, true)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.activeAlways, .mouseMoved, .mouseEnteredAndExited, .cursorUpdate, .inVisibleRect], owner: self))
        if bar { makeBar() }
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel("Choose what to take a picture of. Return takes the whole screen, Escape cancels.")
        paint()
    }
    required init?(coder: NSCoder) { nil }

    override var acceptsFirstResponder: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func cursorUpdate(with event: NSEvent) { NSCursor.crosshair.set() }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .crosshair) }

    // --- the bar

    private func makeBar() {
        let bar = Flat(frame: .zero), hint = label("", size: 12, weight: .medium, color: NSColor.white.withAlphaComponent(0.85))
        bar.wantsLayer = true
        bar.layer?.backgroundColor = CGColor(srgbRed: 0.07, green: 0.08, blue: 0.09, alpha: 0.92)
        bar.layer?.cornerRadius = 18
        bar.layer?.cornerCurve = .continuous
        bar.layer?.borderWidth = 1
        bar.layer?.borderColor = CGColor(gray: 1, alpha: 0.13)
        var x: CGFloat = 8
        for want in Want.allCases {
            let tool = Soft.make(want.title, .tool, symbol: want.symbol, hint: "\(want.title) (\(want.rawValue + 1))", high: 46) { [weak self] in self?.pick?.turn(want) }
            tool.setFrameSize(NSSize(width: 74, height: 46))
            tool.setFrameOrigin(NSPoint(x: x, y: 8))
            x += 78
            tools.append(tool)
            bar.addSubview(tool)
        }
        let stop = Soft.make("", .plain, symbol: "xmark", hint: "Cancel (Esc)") { [weak self] in self?.pick?.close(nil) }
        stop.setFrameOrigin(NSPoint(x: x + 2, y: 17))
        bar.addSubview(stop)
        hint.alignment = .center
        bar.addSubview(hint)
        bar.setFrameSize(NSSize(width: stop.frame.maxX + 10, height: 84))
        hint.frame = NSRect(x: 10, y: 59, width: bar.frame.width - 20, height: 16)
        hint.lineBreakMode = .byTruncatingTail
        (self.bar, self.hint) = (bar, hint)
        addSubview(bar)
    }

    func wanted() {
        guard let pick, let hint, let bar else { return }
        for (n, tool) in tools.enumerated() { tool.isOn = n == pick.want.rawValue }
        hint.stringValue = pick.want.hint
        let wide = max(ceil(hint.attributedStringValue.size().width) + 36, (tools.last?.frame.maxX ?? 0) + 46), old = tools.first?.frame.minX ?? 0
        let start = ((wide - 4 * 78 - 34) / 2).rounded()
        bar.subviews.filter { $0 !== hint }.forEach { $0.setFrameOrigin(NSPoint(x: $0.frame.minX + start - old, y: $0.frame.minY)) }
        hint.frame = NSRect(x: 10, y: 59, width: wide - 20, height: 16)
        bar.frame = NSRect(x: ((bounds.width - wide) / 2).rounded(), y: bounds.height - 84 - 96, width: wide, height: 84)
        line.strokeColor = (pick.want == .film ? Look.red : Look.mint).cgColor
    }
    var barPlace: CGRect? { bar?.frame }          // (for the checks)
    private func onBar(_ p: CGPoint) -> Bool { bar.map { !$0.isHidden && $0.frame.insetBy(dx: -6, dy: -6).contains(p) } ?? false }

    // --- the hand

    /// What is under the pointer right now, before it moves.
    func look() {
        guard let window else { return }
        let mouse = NSEvent.mouseLocation
        guard window.frame.contains(mouse) else { return }
        point(convert(window.convertPoint(fromScreen: mouse), from: nil))
    }
    func point(_ p: CGPoint) {
        now = p
        over = onBar(p) ? nil : windows.first { $0.frame.contains(p) }
        paint()
    }
    private func place(_ event: NSEvent) -> CGPoint {
        let p = convert(event.locationInWindow, from: nil)
        return CGPoint(x: min(max(p.x, 0), bounds.width), y: min(max(p.y, 0), bounds.height))
    }

    override func mouseMoved(with event: NSEvent) {
        if let window, !window.isKeyWindow || window.firstResponder !== self {      // (the pointer came from another screen: the keys come too)
            window.makeKey()
            window.makeFirstResponder(self)
        }
        let p = place(event)
        onBar(p) ? NSCursor.arrow.set() : NSCursor.crosshair.set()
        point(p)
    }
    override func mouseExited(with event: NSEvent) { if from == nil { over = nil; now = CGPoint(x: -1, y: -1); paint() } }
    override func mouseDown(with event: NSEvent) { press(place(event)) }
    override func mouseDragged(with event: NSEvent) { drag(place(event), square: event.modifierFlags.contains(.shift)) }
    override func mouseUp(with event: NSEvent) { release(place(event)) }
    override func rightMouseDown(with event: NSEvent) { pick?.close(nil) }

    func press(_ p: CGPoint) {
        guard !onBar(p) else { return }
        (from, now, drags) = (p, p, false)
        point(p)
    }

    func drag(_ p: CGPoint, square: Bool = false) {
        guard var start = from else { return }
        if let grip, let area {                                                       // Space is held: the area goes along
            let x = min(max(area.minX + p.x - grip.x, 0), bounds.width - area.width), y = min(max(area.minY + p.y - grip.y, 0), bounds.height - area.height)
            start = CGPoint(x: start.x + x - area.minX, y: start.y + y - area.minY)
            (from, self.grip, now, self.area) = (start, p, p, CGRect(x: x, y: y, width: area.width, height: area.height))
            corner = CGPoint(x: corner.x + x - area.minX, y: corner.y + y - area.minY)
            return paint()
        }
        now = p
        if !drags, hypot(p.x - start.x, p.y - start.y) < 4 { return }
        if !drags { bar?.isHidden = true }
        drags = true
        corner = p
        if square {
            let side = min(max(abs(p.x - start.x), abs(p.y - start.y)), p.x < start.x ? start.x : bounds.width - start.x, p.y < start.y ? start.y : bounds.height - start.y)
            corner = CGPoint(x: start.x + (p.x < start.x ? -side : side), y: start.y + (p.y < start.y ? -side : side))
        }
        area = CGRect(x: min(start.x, corner.x), y: min(start.y, corner.y), width: abs(corner.x - start.x), height: abs(corner.y - start.y)).integral
        paint()
    }
    private var corner = CGPoint.zero

    func release(_ p: CGPoint) {
        guard from != nil else { return }
        from = nil
        grip = nil
        guard drags else { return take(over) }
        drags = false
        guard let area, area.width >= 5, area.height >= 5 else { self.area = nil; bar?.isHidden = false; return point(p) }
        pick?.close(Picked(want: pick?.want ?? .picture, still: still, area: area, window: nil))
    }

    /// A window, or the whole screen when there is none.
    private func take(_ window: Seen?) {
        guard let pick else { return }
        let area = window.map { $0.frame.intersection(bounds) } ?? bounds
        pick.close(Picked(want: pick.want, still: still, area: area.isEmpty ? bounds : area, window: window))
    }

    override func keyDown(with event: NSEvent) {
        switch Int(event.keyCode) {
        case kVK_Escape: pick?.close(nil)
        case kVK_Return, kVK_ANSI_KeypadEnter: take(nil)
        case kVK_Space: if drags, grip == nil { grip = now }
        case kVK_Tab: if from == nil, let pick { pick.turn(Want(rawValue: (pick.want.rawValue + (event.modifierFlags.contains(.shift) ? 3 : 1)) % 4)!) }
        default: if from == nil, let n = Int(event.charactersIgnoringModifiers ?? ""), let want = Want(rawValue: n - 1) { pick?.turn(want) }
        }
    }
    override func keyUp(with event: NSEvent) { if Int(event.keyCode) == kVK_Space { grip = nil } }

    // --- what it shows

    private func paint() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        let hole = drags ? area : over.map { $0.frame.intersection(bounds) }, path = CGMutablePath()
        path.addRect(bounds)
        if let hole { path.addPath(CGPath(roundedRect: hole, cornerWidth: drags ? 0 : min(9, hole.width / 2), cornerHeight: drags ? 0 : min(9, hole.height / 2), transform: nil)) }
        shade.path = path
        line.path = hole.map { CGPath(roundedRect: $0.insetBy(dx: -1, dy: -1), cornerWidth: drags ? 1 : min(10, $0.width / 2), cornerHeight: drags ? 1 : min(10, $0.height / 2), transform: nil) }
        tagBack.isHidden = !drags || area == nil
        if drags, let area {
            size.string = "\(Int(area.width)) × \(Int(area.height))"
            let wide: CGFloat = 96
            let x = min(max(area.midX - wide / 2, 6), bounds.width - wide - 6), y = area.maxY + 32 < bounds.height ? area.maxY + 8 : area.minY > 34 ? area.minY - 32 : area.maxY - 32
            tagBack.frame = CGRect(x: x.rounded(), y: y.rounded(), width: wide, height: 24)
            size.frame = CGRect(x: 0, y: 4, width: wide, height: 18)
        }
        glass.isHidden = !(hasLoupe && drags)
        if !glass.isHidden {
            let scale = CGFloat(still.image.width) / bounds.width, many = Self.round / Self.zoom, corner = grip == nil ? self.corner : now
            // As many of the picture's points as fit, each `zoom` wide, the one at the pointer in the middle.
            let whole = CGSize(width: CGFloat(still.image.width) * Self.zoom, height: CGFloat(still.image.height) * Self.zoom)
            glassImage.frame = CGRect(x: -(floor(corner.x * scale) - (many - 1) / 2) * Self.zoom, y: -(floor(corner.y * scale) - (many - 1) / 2) * Self.zoom, width: whole.width, height: whole.height)
            let x = corner.x + Self.round + 26 < bounds.width ? corner.x + 20 + Self.round / 2 : corner.x - 20 - Self.round / 2
            let y = corner.y + Self.round + 26 < bounds.height ? corner.y + 20 + Self.round / 2 : corner.y - 20 - Self.round / 2
            glass.position = CGPoint(x: x, y: y)
        }
        CATransaction.commit()
    }
}
