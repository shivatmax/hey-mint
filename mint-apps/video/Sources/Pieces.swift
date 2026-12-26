// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The pieces of the window: soft buttons, menus, sliders and switches that know what to do.

import AppKit

class Flat: NSView {
    override var isFlipped: Bool { true }
    /// A soft card.
    static func card(_ frame: NSRect, _ alpha: CGFloat = 0.05, corner: CGFloat = 14) -> Flat {
        let view = Flat(frame: frame)
        view.wantsLayer = true
        view.layer?.cornerRadius = corner
        view.layer?.cornerCurve = .continuous
        view.layer?.backgroundColor = NSColor.white.withAlphaComponent(alpha).cgColor
        return view
    }
}

@MainActor
extension Look {
    static let ground = NSColor(srgbRed: 0.075, green: 0.09, blue: 0.09, alpha: 1), side = NSColor(srgbRed: 0.10, green: 0.118, blue: 0.118, alpha: 1)
    static let green = NSColor(srgbRed: 0.24, green: 0.80, blue: 0.62, alpha: 1), warm = NSColor(srgbRed: 1.0, green: 0.72, blue: 0.42, alpha: 1)
}

extension NSView {
    /// What is being typed counts, before something else is clicked.
    func takeTyped() { if let window, window.firstResponder is NSText { window.makeFirstResponder(nil) } }
}

/// A soft button, as wide as its words.
@MainActor
final class Soft: NSButton {
    enum Kind { case main, quiet, plain }
    static let high: CGFloat = 28
    private var job: () -> Void = {}, kind = Kind.quiet
    private var over = false { didSet { paint() } }

    static func make(_ title: String, _ kind: Kind = .quiet, symbol: String? = nil, hint: String? = nil, _ job: @escaping () -> Void) -> Soft {
        let button = Soft(title: "", target: nil, action: #selector(go))
        (button.target, button.job, button.kind) = (button, job, kind)
        button.isBordered = false
        button.wantsLayer = true
        button.layer?.cornerRadius = high / 2
        button.toolTip = hint
        button.setAccessibilityLabel(hint ?? title)
        let color: NSColor = kind == .main ? NSColor(srgbRed: 0.02, green: 0.13, blue: 0.09, alpha: 1) : kind == .plain ? Look.soft : Look.ink
        if let symbol {
            button.image = NSImage(systemSymbolName: symbol, accessibilityDescription: hint)?.withSymbolConfiguration(.init(pointSize: 11.5, weight: .semibold))
            button.contentTintColor = color
            button.imagePosition = title.isEmpty ? .imageOnly : .imageLeading
            button.imageHugsTitle = true
        }
        var wide: CGFloat = title.isEmpty ? high : kind == .plain ? 16 : 28
        if !title.isEmpty {
            button.attributedTitle = NSAttributedString(string: symbol == nil ? title : "\u{2009}\u{2009}" + title, attributes: [.font: NSFont.systemFont(ofSize: 12.5, weight: .medium), .foregroundColor: color])
            wide += ceil(button.attributedTitle.size().width) + (symbol == nil ? 0 : 20)
        }
        button.setFrameSize(NSSize(width: wide, height: high))
        button.addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInKeyWindow, .inVisibleRect], owner: button))
        button.paint()
        return button
    }

    override var isEnabled: Bool { didSet { alphaValue = isEnabled ? 1 : 0.4 } }
    private func paint() {
        let color: NSColor
        switch kind {
        case .main: color = over ? Look.green.blended(withFraction: 0.18, of: .white) ?? Look.green : Look.green
        case .quiet: color = NSColor.white.withAlphaComponent(over ? 0.17 : 0.10)
        case .plain: color = NSColor.white.withAlphaComponent(over ? 0.08 : 0)
        }
        layer?.backgroundColor = color.cgColor
    }
    override func mouseEntered(with event: NSEvent) { over = true }
    override func mouseExited(with event: NSEvent) { over = false }
    override var focusRingMaskBounds: NSRect { bounds }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: Self.high / 2, yRadius: Self.high / 2).fill() }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    @objc private func go() { takeTyped(); job() }
}

/// A menu to pick one of.
@MainActor
final class Pop: NSPopUpButton {
    private var ids: [String] = [], job: (String) -> Void = { _ in }

    static func make(_ items: [(String, String)], _ picked: String, label: String, wide: CGFloat = 230, _ job: @escaping (String) -> Void) -> Pop {
        let pop = Pop(frame: NSRect(x: 0, y: 0, width: wide, height: 26), pullsDown: false)
        (pop.ids, pop.job) = (items.map(\.0), job)
        for item in items { pop.menu?.addItem(NSMenuItem(title: item.1, action: nil, keyEquivalent: "")) }      // (two may have the same words)
        if let at = pop.ids.firstIndex(of: picked) { pop.selectItem(at: at) } else {                           // (a value from a preset that isn't offered)
            pop.ids.append(picked)
            pop.menu?.addItem(NSMenuItem(title: picked.isEmpty ? "Own" : picked, action: nil, keyEquivalent: ""))
            pop.selectItem(at: pop.ids.count - 1)
        }
        (pop.target, pop.action) = (pop, #selector(go))
        pop.setAccessibilityLabel(label)
        return pop
    }
    @objc private func go() { takeTyped(); if ids.indices.contains(indexOfSelectedItem) { job(ids[indexOfSelectedItem]) } }
}

@MainActor
final class Tick: NSButton {
    private var job: (Bool) -> Void = { _ in }
    static func make(_ title: String, _ on: Bool, hint: String? = nil, _ job: @escaping (Bool) -> Void) -> Tick {
        let tick = Tick(checkboxWithTitle: title, target: nil, action: #selector(go))
        (tick.target, tick.job, tick.state, tick.toolTip) = (tick, job, on ? .on : .off, hint)
        tick.attributedTitle = NSAttributedString(string: title, attributes: [.font: NSFont.systemFont(ofSize: 12.5), .foregroundColor: Look.ink])
        tick.sizeToFit()
        return tick
    }
    @objc private func go() { takeTyped(); job(state == .on) }
}

/// A slider. `job` is told while it moves, and once more with true when it is let go.
@MainActor
final class Knob: NSSlider {
    private var job: (Double, Bool) -> Void = { _, _ in }
    static func make(_ from: Double, _ to: Double, _ value: Double, steps: Int = 0, label: String, wide: CGFloat, _ job: @escaping (Double, Bool) -> Void) -> Knob {
        let knob = Knob(value: value, minValue: from, maxValue: to, target: nil, action: #selector(go))
        (knob.target, knob.job, knob.isContinuous) = (knob, job, true)
        if steps > 1 { (knob.numberOfTickMarks, knob.allowsTickMarkValuesOnly) = (steps, true) }
        knob.setFrameSize(NSSize(width: wide, height: 24))
        knob.setAccessibilityLabel(label)
        return knob
    }
    @objc private func go() {
        let type = NSApp.currentEvent?.type
        let last = type != .leftMouseDragged && type != .leftMouseDown
        if last { takeTyped() }
        job(doubleValue, last)
    }
}

@MainActor
final class Tabs: NSSegmentedControl {
    private var job: (Int) -> Void = { _ in }
    static func make(_ titles: [String], _ picked: Int, label: String, wide: CGFloat? = nil, _ job: @escaping (Int) -> Void) -> Tabs {
        let tabs = Tabs(labels: titles, trackingMode: .selectOne, target: nil, action: #selector(go))
        (tabs.target, tabs.job) = (tabs, job)
        if titles.indices.contains(picked) { tabs.selectedSegment = picked }
        tabs.setAccessibilityLabel(label)
        tabs.sizeToFit()
        if let wide {
            tabs.segmentDistribution = .fillProportionally
            tabs.setFrameSize(NSSize(width: wide, height: tabs.frame.height))
        }
        return tabs
    }
    @objc private func go() { let n = selectedSegment; takeTyped(); job(n) }
}

/// Words to type. `job` hears them when it is done: Return, or a click elsewhere.
@MainActor
final class Typed: NSTextField, NSTextFieldDelegate {
    private var job: (String) -> Void = { _ in }, was = ""
    static func make(_ text: String, label: String, wide: CGFloat, hint: String = "", _ job: @escaping (String) -> Void) -> Typed {
        let field = Typed(string: text)
        (field.job, field.was, field.delegate) = (job, text, field)
        field.font = .systemFont(ofSize: 12.5)
        field.placeholderString = hint
        field.bezelStyle = .roundedBezel
        field.cell?.isScrollable = true
        field.lineBreakMode = .byTruncatingTail
        field.setFrameSize(NSSize(width: wide, height: 24))
        field.setAccessibilityLabel(label)
        return field
    }
    func controlTextDidEndEditing(_ note: Notification) {
        guard stringValue != was else { return }
        was = stringValue
        job(stringValue)
    }
}

/// How far it is.
@MainActor
final class Bar: NSView {
    private let fill = CALayer()
    var part = 0.0 { didSet { needsLayout = true; setAccessibilityValue("\(Int(part * 100)) %") } }
    var waits = false { didSet { fill.backgroundColor = (waits ? Look.warm : Look.green).cgColor } }

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = frame.height / 2
        layer?.masksToBounds = true
        layer?.backgroundColor = NSColor.white.withAlphaComponent(0.12).cgColor
        fill.backgroundColor = Look.green.cgColor
        layer?.addSublayer(fill)
        setAccessibilityElement(true)
        setAccessibilityRole(.progressIndicator)
    }
    required init?(coder: NSCoder) { nil }
    override func layout() {
        super.layout()
        fill.frame = CGRect(x: 0, y: 0, width: bounds.width * part, height: bounds.height)
    }
}

/// One of the four choices.
@MainActor
final class Card: Flat {
    var onClick: () -> Void = {}
    private let picked: Bool

    init(_ frame: NSRect, _ title: String, _ words: String, picked: Bool) {
        self.picked = picked
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 12
        layer?.cornerCurve = .continuous
        layer?.backgroundColor = (picked ? Look.mint.withAlphaComponent(0.16) : NSColor.white.withAlphaComponent(0.06)).cgColor
        layer?.borderWidth = picked ? 1.5 : 1
        layer?.borderColor = (picked ? Look.mint : NSColor.white.withAlphaComponent(0.1)).cgColor
        for (text, y, high) in [(label(title, size: words.isEmpty ? 12.5 : 13.5, weight: .semibold), words.isEmpty ? 9.0 : 11.0, words.isEmpty ? 16.0 : 18.0), (label(words, size: 11, color: Look.soft), 31.0, 15.0)] {
            text.alignment = .center
            text.frame = NSRect(x: 4, y: y, width: frame.width - 8, height: high)
            addSubview(text)
        }
        setAccessibilityElement(true)
        setAccessibilityRole(.radioButton)
        setAccessibilityLabel(words.isEmpty ? title : "\(title). \(words)")
        setAccessibilityValue(picked)
    }
    required init?(coder: NSCoder) { nil }
    override var acceptsFirstResponder: Bool { true }
    override var focusRingMaskBounds: NSRect { bounds }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: 12, yRadius: 12).fill() }
    override func keyDown(with event: NSEvent) { event.keyCode == 49 ? click() : super.keyDown(with: event) }
    override func hitTest(_ point: NSPoint) -> NSView? { super.hitTest(point) == nil ? nil : self }
    private func click() { takeTyped(); onClick() }
    override func mouseDown(with event: NSEvent) { click() }
    override func accessibilityPerformPress() -> Bool { click(); return true }
}

/// Takes files that are dropped anywhere on the window.
@MainActor
final class Catcher: Flat {
    var onFiles: (([String]) -> Void)?
    private let edge = CALayer()

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        registerForDraggedTypes([.fileURL])
        edge.borderColor = Look.mint.cgColor
        edge.cornerRadius = 10
        edge.zPosition = 100
        layer?.addSublayer(edge)
    }
    required init?(coder: NSCoder) { nil }
    override func layout() { super.layout(); edge.frame = bounds.insetBy(dx: 3, dy: 3) }

    private func files(_ info: NSDraggingInfo) -> [String] {
        (info.draggingPasteboard.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []).map(\.path)
    }
    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        guard onFiles != nil, !files(sender).isEmpty else { return [] }
        edge.borderWidth = 2
        return .copy
    }
    override func draggingExited(_ sender: NSDraggingInfo?) { edge.borderWidth = 0 }
    override func draggingEnded(_ sender: NSDraggingInfo) { edge.borderWidth = 0 }
    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let files = files(sender)
        guard let onFiles, !files.isEmpty else { return false }
        DispatchQueue.main.async { MainActor.assumeIsolated { onFiles(files) } }
        return true
    }
}
