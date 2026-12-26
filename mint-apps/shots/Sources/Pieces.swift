// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Small pieces: buttons, a line of words that comes and goes, and keys that are held for a moment.

import AppKit
import Carbon.HIToolbox

@MainActor
extension Look {
    static let ground = NSColor(srgbRed: 0.085, green: 0.098, blue: 0.105, alpha: 1), bar = NSColor(srgbRed: 0.115, green: 0.13, blue: 0.14, alpha: 1)
    static let blue = NSColor(srgbRed: 0.36, green: 0.62, blue: 1, alpha: 1), red = NSColor(srgbRed: 1, green: 0.33, blue: 0.3, alpha: 1), warm = NSColor(srgbRed: 1.0, green: 0.74, blue: 0.42, alpha: 1)
}

class Flat: NSView { override var isFlipped: Bool { true } }

/// A soft button: a sign, words, or a sign over a small word.
@MainActor
final class Soft: NSButton {
    enum Kind { case main, quiet, plain, tool }
    private var job: () -> Void = {}, kind = Kind.quiet
    private var over = false { didSet { paint() } }
    var isOn = false { didSet { paint(); setAccessibilityValue(isOn ? "on" : "off") } }

    static func make(_ title: String = "", _ kind: Kind = .quiet, symbol: String? = nil, hint: String? = nil, high: CGFloat = 28, _ job: @escaping () -> Void) -> Soft {
        let button = Soft(title: "", target: nil, action: #selector(go))
        (button.target, button.job, button.kind) = (button, job, kind)
        (button.isBordered, button.wantsLayer, button.toolTip) = (false, true, hint)
        button.setButtonType(.momentaryChange)
        button.layer?.cornerRadius = kind == .tool ? 9 : high / 2
        button.layer?.cornerCurve = .continuous
        button.setAccessibilityLabel(hint ?? title)
        button.dress(title, symbol, high)
        button.addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: button))
        button.paint()
        return button
    }
    /// Other words or another sign on the same button.
    func dress(_ title: String, _ symbol: String?, _ high: CGFloat = 28) {
        let color: NSColor = kind == .main ? NSColor(srgbRed: 0.02, green: 0.13, blue: 0.09, alpha: 1) : kind == .plain ? Look.soft : Look.ink
        image = symbol.flatMap { NSImage(systemSymbolName: $0, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: kind == .tool ? 15 : 12, weight: .medium)) }
        if kind == .tool, !title.isEmpty { image = image.map(Soft.raised) }
        contentTintColor = color
        if !title.isEmpty { setAccessibilityLabel(title) }
        attributedTitle = NSAttributedString(string: title.isEmpty ? "" : kind == .tool || symbol == nil ? title : "\u{2009}\u{2009}" + title, attributes: [.font: NSFont.systemFont(ofSize: kind == .tool ? 10 : 12, weight: .medium), .foregroundColor: color])
        imagePosition = image == nil ? .noImage : title.isEmpty ? .imageOnly : kind == .tool ? .imageAbove : .imageLeading
        imageHugsTitle = true
        let words = ceil(attributedTitle.size().width)
        setFrameSize(NSSize(width: kind == .tool ? max(46, words + 12) : title.isEmpty ? high : words + (image == nil ? 26 : 44), height: high))
    }

    /// Every sign as high as the next, with some air between it and its word.
    private static func raised(_ sign: NSImage) -> NSImage {
        let all = NSImage(size: NSSize(width: max(24, sign.size.width), height: 25), flipped: false) { place in
            sign.draw(in: NSRect(x: (place.width - sign.size.width) / 2, y: 5 + (20 - sign.size.height) / 2, width: sign.size.width, height: sign.size.height))
            return true
        }
        all.isTemplate = true
        return all
    }

    override var isEnabled: Bool { didSet { alphaValue = isEnabled ? 1 : 0.35 } }
    private func paint() {
        let color: NSColor
        switch kind {
        case .main: color = over ? Look.mint.blended(withFraction: 0.2, of: .white) ?? Look.mint : Look.mint
        case .quiet: color = NSColor.white.withAlphaComponent(over ? 0.2 : 0.11)
        case .plain: color = NSColor.white.withAlphaComponent(over ? 0.1 : 0)
        case .tool: color = isOn ? Look.mint.withAlphaComponent(0.26) : NSColor.white.withAlphaComponent(over ? 0.09 : 0)
        }
        layer?.backgroundColor = color.cgColor
    }
    override func mouseEntered(with event: NSEvent) { over = true }
    override func mouseExited(with event: NSEvent) { over = false }
    override var focusRingMaskBounds: NSRect { bounds }
    override func drawFocusRingMask() { let r = layer?.cornerRadius ?? 8; NSBezierPath(roundedRect: bounds, xRadius: r, yRadius: r).fill() }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .arrow) }
    @objc private func go() { job() }
}

/// A few words at the bottom of the screen that go by themselves.
@MainActor
enum Say {
    private static let panel = GlassPanel()
    private static var turn = 0

    static func words(_ text: String, symbol: String = "checkmark.circle.fill", color: NSColor = Look.mint, seconds: Double = 2.2, on screen: NSScreen? = nil) {
        guard let screen = screen ?? NSScreen.under else { return }
        let words = label(text, size: 13, weight: .medium), sign = NSImageView(frame: NSRect(x: 16, y: 11, width: 18, height: 18))
        words.sizeToFit()
        words.setFrameSize(NSSize(width: min(ceil(words.frame.width), screen.frame.width - 140), height: ceil(words.frame.height)))
        sign.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 14, weight: .semibold))
        sign.contentTintColor = color
        words.setFrameOrigin(NSPoint(x: 42, y: (40 - words.frame.height) / 2))
        panel.glass.subviews.forEach { $0.removeFromSuperview() }
        panel.glass.addSubview(sign)
        panel.glass.addSubview(words)
        panel.glass.layer?.cornerRadius = 20
        panel.ignoresMouseEvents = true
        let wide = words.frame.maxX + 20
        panel.hide()
        panel.show(NSRect(x: (screen.frame.midX - wide / 2).rounded(), y: screen.visibleFrame.minY + 64, width: wide, height: 40))
        NSAccessibility.post(element: NSApp as Any, notification: .announcementRequested, userInfo: [.announcement: text, .priority: NSAccessibilityPriorityLevel.high.rawValue])
        turn += 1
        let now = turn
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { MainActor.assumeIsolated { if turn == now { panel.hide() } } }
    }
}

extension NSScreen {
    @MainActor static var under: NSScreen? { screens.first { NSMouseInRect(NSEvent.mouseLocation, $0.frame, false) } ?? main ?? screens.first }
    var display: CGDirectDisplayID { deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? CGDirectDisplayID ?? CGMainDisplayID() }
    /// A place on this screen counted from its top left corner, as macOS counts windows.
    func place(_ area: CGRect) -> NSRect { NSRect(x: frame.minX + area.minX, y: frame.maxY - area.maxY, width: area.width, height: area.height) }
}

/// Keys that only do something for us while we are at it (Esc, Return). It needs no permission, and works whichever app is in front.
@MainActor
final class Held {
    private static var jobs: [UInt32: () -> Void] = [:], next: UInt32 = 1, listens = false
    private var refs: [(UInt32, EventHotKeyRef)] = []

    init(_ keys: [Int: () -> Void]) {
        if !Held.listens {
            var kind = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
            InstallEventHandler(GetApplicationEventTarget(), { _, event, _ in
                var id = EventHotKeyID()
                GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID), nil, MemoryLayout<EventHotKeyID>.size, nil, &id)
                let number = id.id                                                       // (later: a key can't be let go while its own event is on its way)
                DispatchQueue.main.async { MainActor.assumeIsolated { Held.jobs[number]?() } }
                return noErr
            }, 1, &kind, nil, nil)
            Held.listens = true
        }
        for (key, job) in keys {
            var ref: EventHotKeyRef?
            let id = Held.next
            Held.next += 1
            guard RegisterEventHotKey(UInt32(key), 0, EventHotKeyID(signature: 0x4D534854, id: id), GetApplicationEventTarget(), 0, &ref) == noErr, let ref else { continue }
            Held.jobs[id] = job
            refs.append((id, ref))
        }
    }
    func end() {
        for (id, ref) in refs { UnregisterEventHotKey(ref); Held.jobs[id] = nil }
        refs = []
    }
}

/// A line round a place on the screen. Clicks go through it.
@MainActor
final class Outline: NSPanel {
    init(_ place: NSRect, color: NSColor) {
        super.init(contentRect: place.insetBy(dx: -4, dy: -4), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        (level, isOpaque, backgroundColor, hasShadow) = (.popUpMenu, false, .clear, false)
        (ignoresMouseEvents, hidesOnDeactivate, isReleasedWhenClosed, animationBehavior) = (true, false, false, .none)
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        let view = NSView(frame: NSRect(origin: .zero, size: frame.size))
        view.wantsLayer = true
        view.layer?.borderColor = color.cgColor
        view.layer?.borderWidth = 2
        view.layer?.cornerRadius = 5
        contentView = view
        setAccessibilityElement(false)
    }
}
