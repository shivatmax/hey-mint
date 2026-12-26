// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// One video in the list on the left.

import AppKit

@MainActor
final class Row: Flat {
    static let high: CGFloat = 66
    let item: Item
    var onClick: () -> Void = {}, onRemove: () -> Void = {}
    var picked = false { didSet { paint() } }
    private let picture = NSImageView(), name = label("", size: 12.5, weight: .medium), line = label("", size: 11, color: Look.soft)
    private let bar = Bar(frame: NSRect(x: 0, y: 0, width: 100, height: 4))
    private lazy var cross = Soft.make("", .plain, symbol: "xmark", hint: "Take it off the list") { [weak self] in self?.onRemove() }
    private var over = false { didSet { paint() } }

    init(_ item: Item, wide: CGFloat) {
        self.item = item
        super.init(frame: NSRect(x: 0, y: 0, width: wide, height: Row.high))
        wantsLayer = true
        layer?.cornerRadius = 12
        layer?.cornerCurve = .continuous
        picture.frame = NSRect(x: 10, y: 13, width: 71, height: 40)
        picture.wantsLayer = true
        picture.layer?.cornerRadius = 6
        picture.layer?.masksToBounds = true
        picture.layer?.backgroundColor = NSColor.black.withAlphaComponent(0.5).cgColor
        picture.imageScaling = .scaleProportionallyUpOrDown
        name.lineBreakMode = .byTruncatingMiddle
        bar.frame = NSRect(x: 91, y: 51, width: wide - 91 - 14, height: 4)
        cross.setFrameOrigin(NSPoint(x: wide - 34, y: 6))
        [picture, name, line, bar, cross].forEach(addSubview)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInKeyWindow, .inVisibleRect], owner: self))
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        refresh()
        paint()
    }
    required init?(coder: NSCoder) { nil }

    /// What the list says about it.
    static func words(_ item: Item) -> String {
        switch item.state {
        case .looking: return "Looking into it…"
        case .ready: return item.film.map { "\($0.facts) · \(Videos.bytes(item.bytes))" } ?? ""
        case .waiting: return "Waiting"
        case .working:
            let part = "\(Int(item.far.part * 100)) %"
            return item.isPaused ? "Paused at \(part)" : item.far.left.map { "\(part) · \(Film.time(Double($0))) left" } ?? part
        case .done: return "\(Videos.bytes(item.size)), " + saved(item.bytes, item.size)
        case .failed: return item.wrong
        }
    }
    static func saved(_ before: Int64, _ after: Int64) -> String {
        guard before > 0 else { return "done" }
        let less = Int(((1 - Double(after) / Double(before)) * 100).rounded())
        return less > 0 ? "\(less) % smaller" : less < 0 ? "bigger than before" : "as big as before"
    }

    func refresh() {
        let shows = item.state == .working || item.state == .waiting
        name.stringValue = item.title
        name.toolTip = item.title
        line.stringValue = Row.words(item)
        line.toolTip = item.state == .failed ? item.wrong : nil
        line.textColor = item.state == .failed ? Look.warm : item.state == .done && item.size < item.bytes ? Look.mint : Look.soft
        bar.isHidden = !shows
        bar.part = item.far.part
        bar.waits = item.isPaused
        let right: CGFloat = over ? 40 : 12
        name.frame = NSRect(x: 91, y: shows ? 11 : 16, width: bounds.width - 91 - right, height: 17)
        line.frame = NSRect(x: 91, y: shows ? 29 : 35, width: bounds.width - 91 - 12, height: 15)
        if item.picture == nil, item.state != .looking {
            picture.image = NSImage(systemSymbolName: item.state == .failed ? "exclamationmark.triangle" : "film", accessibilityDescription: nil)
            picture.contentTintColor = Look.soft
        } else { picture.image = item.picture }
        setAccessibilityLabel("\(item.title), \(line.stringValue)")
    }

    private func paint() {
        layer?.backgroundColor = NSColor.white.withAlphaComponent(picked ? 0.12 : over ? 0.06 : 0).cgColor
        cross.isHidden = !over
        let right: CGFloat = over ? 40 : 12
        name.setFrameSize(NSSize(width: bounds.width - 91 - right, height: 17))
        setAccessibilitySelected(picked)
    }
    override func mouseEntered(with event: NSEvent) { over = true }
    override func mouseExited(with event: NSEvent) { over = false }
    override func mouseDown(with event: NSEvent) {
        onClick()
        if event.clickCount == 2, let made = item.made { NSWorkspace.shared.open(URL(fileURLWithPath: made)) }
    }
    override var mouseDownCanMoveWindow: Bool { false }
    override func accessibilityPerformPress() -> Bool { onClick(); return true }
}
