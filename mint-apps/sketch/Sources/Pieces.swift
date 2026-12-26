// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The small parts of the windows, and what each tool is called.

import AppKit

extension Look {
    static let ground = NSColor(srgbRed: 0.075, green: 0.09, blue: 0.09, alpha: 1), side = NSColor(srgbRed: 0.10, green: 0.118, blue: 0.118, alpha: 1)
    static let green = NSColor(srgbRed: 0.24, green: 0.80, blue: 0.62, alpha: 1)
}

enum Tool: Equatable {
    case pick, crop, draw(Kind)

    static let all: [Tool] = [.pick, .draw(.pen), .draw(.marker), .draw(.arrow), .draw(.line), .draw(.box), .draw(.oval), .draw(.text), .draw(.number), .draw(.stamp),
                              .draw(.hide), .draw(.light), .draw(.lens), .crop]
    var kind: Kind? { if case .draw(let kind) = self { return kind } else { return nil } }

    /// Its name, its key and its picture.
    var about: (name: String, key: String, symbol: String) {
        switch self {
        case .pick: return ("Move and change", "V", "cursorarrow")
        case .crop: return ("Crop", "C", "crop")
        case .draw(let kind):
            switch kind {
            case .pen: return ("Pen", "P", "scribble")
            case .marker: return ("Highlighter", "H", "highlighter")
            case .arrow: return ("Arrow", "A", "arrow.up.right")
            case .line: return ("Line", "L", "line.diagonal")
            case .box: return ("Box", "R", "rectangle")
            case .oval: return ("Circle", "O", "circle")
            case .text: return ("Text", "T", "textformat")
            case .number: return ("Numbers", "N", "1.circle")
            case .stamp: return ("Emoji", "E", "face.smiling")
            case .hide: return ("Hide", "B", "eye.slash")
            case .light: return ("Spotlight", "S", "flashlight.on.fill")
            case .lens: return ("Magnifier", "M", "plus.magnifyingglass")
            }
        }
    }

    /// The looks its marks can have, the first one unless another was chosen.
    static func styles(_ kind: Kind) -> [(style: Style, name: String)] {
        switch kind {
        case .arrow, .line: return [(.plain, "Clean"), (.rough, "Hand-drawn")]
        case .box, .oval: return [(.plain, "Outline"), (.filled, "Filled"), (.rough, "Hand-drawn")]
        case .text: return [(.label, "Label"), (.plain, "Plain"), (.hand, "Handwriting")]
        case .hide: return [(.blur, "Blur"), (.cover, "Black")]
        case .light: return [(.plain, "Box"), (.round, "Circle")]
        default: return []
        }
    }
    static let stamps = ["✅", "❌", "👍", "👎", "❤️", "😂", "🔥", "👀", "⚠️", "❓", "⭐️", "🎉"]
}

/// Every button here: a picture or words, soft, and green when it is the one that is on.
@MainActor
final class Key: NSButton {
    enum Kind { case tool, chip, quiet, main }
    private var job: () -> Void = {}, kind = Kind.quiet
    private var hover = false { didSet { paint() } }
    var on = false { didSet { paint(); setAccessibilityValue(on ? "On" : "Off") } }

    static func make(_ title: String = "", symbol: String? = nil, _ kind: Kind = .quiet, hint: String = "", _ job: @escaping () -> Void) -> Key {
        let key = Key(title: "", target: nil, action: #selector(go))
        (key.target, key.job, key.kind) = (key, job, kind)
        key.isBordered = false
        key.wantsLayer = true
        key.imagePosition = title.isEmpty ? .imageOnly : symbol == nil ? .noImage : .imageLeading
        key.imageHugsTitle = true
        if let symbol {
            let points: CGFloat = kind == .tool ? 15 : 12
            key.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: points, weight: .medium))
        }
        key.name(title)
        key.toolTip = hint.isEmpty ? nil : hint
        key.setAccessibilityLabel(hint.isEmpty ? title : hint)
        key.addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInKeyWindow, .inVisibleRect], owner: key))
        return key
    }

    func name(_ title: String) {
        attributedTitle = NSAttributedString(string: title, attributes: [.font: NSFont.systemFont(ofSize: kind == .chip ? 12 : 13, weight: kind == .main ? .semibold : .medium)])
        let high: CGFloat = kind == .chip ? 24 : 32
        let wide = title.isEmpty ? high : ceil(attributedTitle.size().width) + (image == nil ? 0 : 20) + (kind == .chip ? 20 : 28)
        setFrameSize(NSSize(width: wide, height: high))
        layer?.cornerRadius = kind == .tool ? 9 : high / 2
        layer?.cornerCurve = .continuous
        paint()
    }

    @objc private func go() { job() }
    override var isEnabled: Bool { didSet { paint() } }
    override func mouseEntered(with event: NSEvent) { hover = true }
    override func mouseExited(with event: NSEvent) { hover = false }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    private func paint() {
        let ink: NSColor, back: NSColor
        switch kind {
        case .main: (ink, back) = (NSColor(srgbRed: 0.03, green: 0.14, blue: 0.10, alpha: 1), hover ? Look.mint : Look.green)
        case .tool, .chip:
            ink = on ? NSColor(srgbRed: 0.03, green: 0.14, blue: 0.10, alpha: 1) : Look.ink.withAlphaComponent(hover ? 0.95 : 0.72)
            back = on ? Look.green : NSColor.white.withAlphaComponent(hover ? 0.10 : kind == .chip ? 0.06 : 0)
        case .quiet: (ink, back) = (Look.ink, NSColor.white.withAlphaComponent(hover ? 0.15 : 0.09))
        }
        layer?.backgroundColor = back.cgColor
        contentTintColor = ink
        let words = NSMutableAttributedString(attributedString: attributedTitle)
        words.addAttribute(.foregroundColor, value: ink, range: NSRange(location: 0, length: words.length))
        attributedTitle = words
        alphaValue = isEnabled ? 1 : 0.35
    }
}

/// A colour, or how thick: a dot to click.
@MainActor
final class Dot: NSButton {
    private var job: () -> Void = {}, tint: Tint?, big: CGFloat = 16
    var on = false { didSet { needsDisplay = true; setAccessibilityValue(on ? "On" : "Off") } }

    static func make(_ name: String, tint: Tint?, big: CGFloat, _ job: @escaping () -> Void) -> Dot {
        let dot = Dot(title: "", target: nil, action: #selector(go))
        (dot.target, dot.job, dot.tint, dot.big) = (dot, job, tint, big)
        dot.isBordered = false
        dot.toolTip = name
        dot.setAccessibilityLabel(name)
        dot.setFrameSize(NSSize(width: 26, height: 26))
        return dot
    }
    @objc private func go() { job() }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func draw(_ dirty: NSRect) {
        let middle = NSRect(x: bounds.midX - big / 2, y: bounds.midY - big / 2, width: big, height: big)
        if let tint {
            NSColor(srgbRed: tint.r, green: tint.g, blue: tint.b, alpha: 1).setFill()
            NSBezierPath(ovalIn: middle).fill()
            NSColor.white.withAlphaComponent(0.28).setStroke()
            NSBezierPath(ovalIn: middle.insetBy(dx: 0.5, dy: 0.5)).stroke()
            guard on else { return }
            let ring = NSBezierPath(ovalIn: middle.insetBy(dx: -3.5, dy: -3.5))
            ring.lineWidth = 2
            Look.ink.setStroke()
            ring.stroke()
        } else {
            (on ? Look.green : Look.ink.withAlphaComponent(0.5)).setFill()
            NSBezierPath(ovalIn: middle).fill()
        }
    }
}

/// A plain area, from its top down.
class Flat: NSView {
    override var isFlipped: Bool { true }
    var onLayout: (() -> Void)?
    /// Its buttons can't be used now.
    var isOff = false { didSet { alphaValue = isOff ? 0.4 : 1; for view in subviews { (view as? NSControl)?.isEnabled = !isOff } } }
    override func hitTest(_ point: NSPoint) -> NSView? { isOff ? nil : super.hitTest(point) }
    override func layout() { super.layout(); onLayout?() }
    /// One beside the other, from `x` on. -> where the next would be.
    @discardableResult func row(_ views: [NSView], x: CGFloat, gap: CGFloat, high: CGFloat? = nil) -> CGFloat {
        var x = x
        for view in views {
            view.setFrameOrigin(NSPoint(x: x, y: (((high ?? bounds.height) - view.frame.height) / 2).rounded()))
            if view.superview !== self { addSubview(view) }
            x += view.frame.width + gap
        }
        return x - gap
    }
}

/// How far something is.
@MainActor
final class Bar: NSView {
    var part = 0.0 { didSet { needsDisplay = true; setAccessibilityValue("\(Int(part * 100)) percent") } }
    override func draw(_ dirty: NSRect) {
        let half = bounds.height / 2
        NSColor.white.withAlphaComponent(0.12).setFill()
        NSBezierPath(roundedRect: bounds, xRadius: half, yRadius: half).fill()
        Look.green.setFill()
        NSBezierPath(roundedRect: NSRect(x: 0, y: 0, width: max(bounds.height, bounds.width * min(1, part)), height: bounds.height), xRadius: half, yRadius: half).fill()
    }
}

/// A window that takes files and pictures dropped on it, and knows the usual keys: these apps have no menu bar.
@MainActor
final class Pane: NSWindow, NSDraggingDestination {
    var onKey: ((NSEvent) -> Bool)?, onDrop: (([Found]) -> Void)?

    static func make(_ size: NSSize, title: String) -> Pane {
        let made = Pane(contentRect: NSRect(origin: .zero, size: size), styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered, defer: true)
        made.title = title
        made.titleVisibility = .hidden
        made.titlebarAppearsTransparent = true
        made.appearance = NSAppearance(named: .darkAqua)
        made.backgroundColor = Look.ground
        made.isReleasedWhenClosed = false
        made.collectionBehavior = [.moveToActiveSpace, .fullScreenAuxiliary]
        made.registerForDraggedTypes([.fileURL] + Found.kinds)
        made.center()
        return made
    }

    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        let held = event.modifierFlags.intersection([.command, .shift, .option, .control]), key = event.charactersIgnoringModifiers?.lowercased() ?? ""
        if attachedSheet == nil {
            if held == .command, key == "w" { performClose(nil); return true }
            if held == .command, key == "m" { miniaturize(nil); return true }
            if firstResponder is NSText {
                let edits: [String: Selector] = ["x": #selector(NSText.cut(_:)), "c": #selector(NSText.copy(_:)), "v": #selector(NSText.paste(_:)), "a": #selector(NSText.selectAll(_:))]
                if key == "z", held.subtracting(.shift) == .command, let steps = (firstResponder as? NSTextView)?.undoManager {
                    if held.contains(.shift) { if steps.canRedo { steps.redo() } } else if steps.canUndo { steps.undo() }
                    return true
                }
                if held == .command, let edit = edits[key], NSApp.sendAction(edit, to: firstResponder, from: self) { return true }
            }
            if held.contains(.command), onKey?(event) == true { return true }
        }
        return super.performKeyEquivalent(with: event)
    }
    /// What nothing else in the window wanted.
    override func keyDown(with event: NSEvent) { if attachedSheet != nil || onKey?(event) != true { super.keyDown(with: event) } }

    func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation { sender.draggingSource == nil ? .copy : [] }
    func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let board = sender.draggingPasteboard, files = board.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
        let found = files.isEmpty ? [Found.copied(board)].compactMap { $0 } : files.compactMap { Found($0) }
        onDrop?(found)
        return !found.isEmpty
    }
}

/// A few words near the bottom of the screen, for a moment, when the window is gone.
@MainActor
final class Note {
    private let panel = GlassPanel()
    func show(_ text: String, on screen: NSScreen?, seconds: Double = 1.6, then done: @escaping @MainActor () -> Void) {
        let words = label(text, size: 14, weight: .medium), room = (screen ?? NSScreen.main)?.visibleFrame ?? .zero
        words.sizeToFit()
        words.setFrameOrigin(NSPoint(x: 20, y: 12))
        panel.glass.addSubview(words)
        panel.show(NSRect(x: room.midX - words.frame.width / 2 - 20, y: room.minY + 90, width: words.frame.width + 40, height: words.frame.height + 24))
        NSAccessibility.post(element: NSApp as Any, notification: .announcementRequested, userInfo: [.announcement: text, .priority: NSAccessibilityPriorityLevel.high.rawValue])
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { MainActor.assumeIsolated { self.panel.hide(); done() } }
    }
}
