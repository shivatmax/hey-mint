// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// A window as a card: its picture, its app's icon and its name. And a grid of them.

import AppKit

@MainActor
final class Card: NSView {
    static let gap: CGFloat = 8, text: CGFloat = 26, inset: CGFloat = 6
    let shows: Window
    var picked = false { didSet { paint() } }
    var onClick: (() -> Void)?, onEnter: (() -> Void)?
    var onClose: (() -> Void)?, onAway: (() -> Void)?
    private let picture = CALayer()
    private let stand = NSImageView()
    private var buttons: [NSButton] = []
    private var over = false { didSet { paint(); buttons.forEach { $0.isHidden = !over } } }

    init(_ window: Window, _ size: NSSize, image: CGImage?) {
        self.shows = window
        super.init(frame: NSRect(origin: .zero, size: size))
        wantsLayer = true
        layer?.cornerRadius = 12
        layer?.cornerCurve = .continuous
        let area = NSRect(x: Card.inset, y: Card.text, width: size.width - 2 * Card.inset, height: size.height - Card.text - Card.inset)
        picture.frame = area
        picture.contentsGravity = .resizeAspect
        picture.shadowOpacity = 0.35
        picture.shadowRadius = 4
        picture.shadowOffset = CGSize(width: 0, height: -1)
        layer?.addSublayer(picture)
        stand.imageScaling = .scaleProportionallyUpOrDown
        stand.frame = area.insetBy(dx: max(0, area.width / 2 - 24), dy: max(0, area.height / 2 - 24))
        stand.image = window.app.icon
        stand.alphaValue = 0.85
        addSubview(stand)
        let icon = NSImageView(frame: NSRect(x: Card.inset + 2, y: 5, width: 16, height: 16))
        icon.image = window.app.icon
        addSubview(icon)
        let words = label(window.name, size: 11.5, weight: .medium)
        words.frame = NSRect(x: Card.inset + 23, y: 5, width: size.width - 2 * Card.inset - 25, height: 16)
        addSubview(words)
        if window.minimized {
            let mark = NSImageView(frame: NSRect(x: area.maxX - 20, y: area.minY + 4, width: 16, height: 16))
            mark.image = NSImage(systemSymbolName: "arrow.down.right.and.arrow.up.left.circle.fill", accessibilityDescription: "Minimised")
            mark.contentTintColor = Look.ink
            addSubview(mark)
        }
        if window.element != nil {
            button("xmark", "Close", NSColor(srgbRed: 1, green: 0.37, blue: 0.34, alpha: 1), 0) { [weak self] in self?.onClose?() }
            button(window.minimized ? "arrow.up.left.and.arrow.down.right" : "minus", window.minimized ? "Bring back" : "Minimise",
                   NSColor(srgbRed: 1, green: 0.74, blue: 0.2, alpha: 1), 1) { [weak self] in self?.onAway?() }
        }
        if let image { show(image) }
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel("\(window.name), \(window.app.localizedName ?? "")")
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self))
        paint()
    }

    required init?(coder: NSCoder) { nil }

    func show(_ image: CGImage) {
        stand.isHidden = true
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        picture.contentsScale = scale
        picture.contents = image
        CATransaction.commit()
    }

    private var scale: CGFloat { NSScreen.main?.backingScaleFactor ?? 2 }

    private func button(_ symbol: String, _ words: String, _ color: NSColor, _ n: Int, _ action: @escaping () -> Void) {
        let one = RoundButton(frame: NSRect(x: Card.inset + 5 + CGFloat(n) * 25, y: bounds.height - Card.inset - 25, width: 20, height: 20))
        one.setUp(symbol, words, color, action)
        one.isHidden = true
        addSubview(one)
        buttons.append(one)
    }

    private func paint() {
        CATransaction.begin()
        CATransaction.setAnimationDuration(0.1)
        layer?.backgroundColor = NSColor.white.withAlphaComponent(picked ? 0.17 : over ? 0.11 : 0).cgColor
        layer?.borderWidth = picked ? 2 : 0
        layer?.borderColor = Look.mint.cgColor
        CATransaction.commit()
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseEntered(with event: NSEvent) { over = true; onEnter?() }
    override func mouseExited(with event: NSEvent) { over = false }
    override func mouseDown(with event: NSEvent) {}
    override func mouseUp(with event: NSEvent) {
        if bounds.contains(convert(event.locationInWindow, from: nil)) { onClick?() }
    }
    override func accessibilityPerformPress() -> Bool { onClick?(); return true }
}

@MainActor
private final class RoundButton: NSButton {
    private var act: (() -> Void)?

    func setUp(_ symbol: String, _ words: String, _ color: NSColor, _ action: @escaping () -> Void) {
        act = action
        isBordered = false
        title = ""
        image = NSImage(systemSymbolName: symbol, accessibilityDescription: words)?
            .withSymbolConfiguration(.init(pointSize: 9, weight: .bold))
        contentTintColor = NSColor.black.withAlphaComponent(0.7)
        toolTip = words
        wantsLayer = true
        layer?.cornerRadius = 10
        layer?.backgroundColor = color.cgColor
        target = self
        self.action = #selector(pressed)
    }

    @objc private func pressed() { act?() }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

/// The cards in rows, no wider and no taller than the room there is.
@MainActor
final class Grid: NSView {
    private(set) var cards: [Card] = []
    override var isFlipped: Bool { true }

    static func height(_ size: String) -> CGFloat { size == "small" ? 96 : size == "large" ? 190 : 136 }

    /// `tall`: how high a picture is. Rows wrap at `room.width`; when they don't fit `room.height` everything gets smaller, and
    /// what still doesn't fit is left out (the ones used longest ago).
    func fill(_ windows: [Window], tall: CGFloat, room: NSSize, image: (CGWindowID) -> CGImage?) {
        cards.forEach { $0.removeFromSuperview() }
        cards = []
        var tall = tall, rows: [[(Window, NSSize)]] = []
        while true {
            rows = [[]]
            var x: CGFloat = 0
            for window in windows {
                let aspect = window.frame.width / max(1, window.frame.height)
                let size = NSSize(width: (min(max(aspect * tall, tall * 0.8), tall * 1.9) + 2 * Card.inset).rounded(),
                                  height: tall + Card.text + Card.inset)
                if x > 0, x + size.width > room.width { rows.append([]); x = 0 }
                rows[rows.count - 1].append((window, size))
                x += size.width + Card.gap
            }
            if CGFloat(rows.count) * (tall + Card.text + Card.inset + Card.gap) <= room.height || tall <= 72 { break }
            tall = max(72, tall * 0.85)
        }
        let line = tall + Card.text + Card.inset + Card.gap
        rows = Array(rows.prefix(max(1, Int((room.height + Card.gap) / line))))
        let widths = rows.map { $0.reduce(-Card.gap) { $0 + $1.1.width + Card.gap } }
        let wide = max(widths.max() ?? 0, 60)
        for (n, row) in rows.enumerated() {
            var x = ((wide - widths[n]) / 2).rounded()
            for (window, size) in row {
                let card = Card(window, size, image: image(window.id))
                card.setFrameOrigin(NSPoint(x: x, y: CGFloat(n) * line))
                addSubview(card)
                cards.append(card)
                x += size.width + Card.gap
            }
        }
        setFrameSize(NSSize(width: wide, height: CGFloat(rows.count) * line - Card.gap))
    }

    /// The card above or below another: the nearest in the next row that way, round the ends.
    func beside(_ n: Int, down: Bool) -> Int {
        guard cards.indices.contains(n) else { return 0 }
        let tops = Array(Set(cards.map(\.frame.minY))).sorted()
        guard tops.count > 1, let row = tops.firstIndex(of: cards[n].frame.minY) else { return n }
        let top = tops[(row + (down ? 1 : tops.count - 1)) % tops.count]
        return cards.indices.filter { cards[$0].frame.minY == top }
            .min { abs(cards[$0].frame.midX - cards[n].frame.midX) < abs(cards[$1].frame.midX - cards[n].frame.midX) } ?? n
    }
}
