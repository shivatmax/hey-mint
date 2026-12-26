// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// A view that draws itself on a Canvas: what is clickable follows the pointer, takes clicks and is there for VoiceOver.

import AppKit

@MainActor
class Drawn: NSView {
    private(set) var hits: [Hit] = []
    private(set) var words: [String] = []
    var hover: String? { didSet { if hover != oldValue { needsDisplay = true } } }
    var down: String? { didSet { if down != oldValue { needsDisplay = true } } }

    var palette: Palette { Palette(Hue.of("mint")!, dark: false) }
    func paint(_ canvas: Canvas) {}

    override var isFlipped: Bool { true }
    override func draw(_ dirtyRect: NSRect) {
        let canvas = Canvas(size: bounds.size, palette: palette, hover: hover, down: down)
        paint(canvas)
        hits = canvas.hits
        words = canvas.said
    }

    /// A part of it as a picture, drawn by the processor: the usual way keeps some 40 MB of graphics memory for a few small cards, and
    /// 200 MB for a long page.
    func shot(_ part: CGRect, scale: CGFloat) -> CGImage? {
        let wide = Int(part.width * scale), high = Int(part.height * scale)
        guard let space = window?.colorSpace?.cgColorSpace ?? CGColorSpace(name: CGColorSpace.sRGB), wide > 0, high > 0,
              let context = CGContext(data: nil, width: wide, height: high, bitsPerComponent: 8, bytesPerRow: 0, space: space,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue) else { return nil }
        context.translateBy(x: 0, y: CGFloat(high))
        context.scaleBy(x: scale, y: -scale)
        context.translateBy(x: -part.minX, y: -part.minY)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: true)
        draw(part)
        NSGraphicsContext.restoreGraphicsState()
        return context.makeImage()
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .mouseMoved, .activeAlways, .inVisibleRect], owner: self))
    }

    func find(_ point: NSPoint) -> String? { hits.last { !$0.unseen && $0.rect.contains(point) }?.key }
    func find(_ event: NSEvent) -> String? { find(convert(event.locationInWindow, from: nil)) }
    func press(_ key: String) { hits.last { $0.key == key }?.act() }

    override func mouseMoved(with event: NSEvent) { hover = find(event) }
    override func mouseExited(with event: NSEvent) { hover = nil }
    override func mouseDown(with event: NSEvent) { down = find(event) }
    override func mouseUp(with event: NSEvent) {
        let key = down
        down = nil
        if let key, key == find(event) { press(key) }
    }

    override func isAccessibilityElement() -> Bool { true }
    override func accessibilityRole() -> NSAccessibility.Role? { .group }
    override func accessibilityChildren() -> [Any]? { hits.map { HitElement($0, in: self) } + (super.accessibilityChildren() ?? []) }
}

/// A long page in a scroll view. Only the part that is seen is a picture, and it is drawn again while it moves.
@MainActor
class Page: Drawn {
    private final class Sheet: NSView {
        override var isFlipped: Bool { true }
        override var wantsUpdateLayer: Bool { true }
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
    }
    private let sheet = Sheet()

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layerContentsRedrawPolicy = .onSetNeedsDisplay
        sheet.wantsLayer = true
        sheet.layerContentsRedrawPolicy = .never
        addSubview(sheet)
    }
    required init?(coder: NSCoder) { fatalError("not used") }

    /// The part to draw: nothing else of the page has to be made.
    private(set) var part = CGRect.infinite
    func sees(_ rect: CGRect) -> Bool { part.intersects(rect) }

    override func draw(_ part: NSRect) {
        self.part = part
        palette.card.setFill()
        part.fill()
        super.draw(part)
    }
    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        let part = visibleRect.integral, scale = window?.backingScaleFactor ?? 2
        guard let shot = shot(part, scale: scale) else { return }
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        sheet.frame = part
        sheet.layer?.contentsScale = scale
        sheet.layer?.contents = shot
        CATransaction.commit()
    }

    override func viewDidChangeBackingProperties() { super.viewDidChangeBackingProperties(); needsDisplay = true }
    override func viewDidMoveToSuperview() {
        super.viewDidMoveToSuperview()
        NotificationCenter.default.removeObserver(self)
        guard let clip = superview as? NSClipView else { return }
        (clip.postsBoundsChangedNotifications, clip.postsFrameChangedNotifications) = (true, true)
        for name in [NSView.boundsDidChangeNotification, NSView.frameDidChangeNotification] {
            NotificationCenter.default.addObserver(self, selector: #selector(slid), name: name, object: clip)
        }
    }
    @objc private func slid() { needsDisplay = true }
}

/// A button on a card, for VoiceOver.
final class HitElement: NSAccessibilityElement {
    private let act: @MainActor () -> Void

    @MainActor init(_ hit: Hit, in view: NSView) {
        act = hit.act
        super.init()
        setAccessibilityParent(view)
        setAccessibilityRole(hit.on == nil ? .button : .checkBox)
        setAccessibilityLabel(hit.label)
        if let on = hit.on { setAccessibilityValue(on ? 1 : 0) }
        setAccessibilityFrameInParentSpace(CGRect(x: hit.rect.minX, y: view.bounds.height - hit.rect.maxY, width: hit.rect.width, height: hit.rect.height))
    }

    override func accessibilityPerformPress() -> Bool {
        MainActor.assumeIsolated { act() }
        return true
    }
}

/// ⌘X ⌘C ⌘V ⌘A ⌘Z, which come from a menu bar that this app doesn't have.
@MainActor
func editKeys(_ event: NSEvent, in window: NSWindow) -> Bool {
    guard event.type == .keyDown, window.firstResponder is NSText else { return false }
    let keys = event.modifierFlags.intersection([.command, .shift, .option, .control]), key = event.charactersIgnoringModifiers?.lowercased()
    if keys == [.command, .shift], key == "z" { return NSApp.sendAction(Selector(("redo:")), to: nil, from: nil) }
    guard keys == .command, let key, let action = ["x": #selector(NSText.cut(_:)), "c": #selector(NSText.copy(_:)), "v": #selector(NSText.paste(_:)),
                                                   "a": #selector(NSText.selectAll(_:)), "z": Selector(("undo:"))][key] else { return false }
    return NSApp.sendAction(action, to: window.firstResponder, from: nil) || NSApp.sendAction(action, to: nil, from: nil)
}
