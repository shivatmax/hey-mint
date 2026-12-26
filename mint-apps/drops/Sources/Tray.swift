// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The tray under the drop: the things as cards, side by side.

import AppKit

@MainActor
final class Tray {
    /// The user chose these, in this order.
    var onChoose: (([Thing]) -> Void)?, onForget: (() -> Void)?, onClose: (() -> Void)?
    private var panel: GlassPanel?
    private let row = NSView(), scroll = NSScrollView()
    private let title = label("Just copied", size: 13, weight: .semibold), about = label("", size: 11.5, color: Look.soft)
    private lazy var forget = Pill("Forget all") { [weak self] in self?.onForget?() }
    private lazy var paste = Pill("Paste", main: true) { [weak self] in self?.choose() }
    private(set) var cards: [Card] = []
    private(set) var picked: [Int] = []
    private var at = 0, keys: Any?, outside: Any?, leaving = 0, hasKeys = false
    private var verb = "Paste"
    private static let edge: CGFloat = 14, gap: CGFloat = 10, head: CGFloat = 28, most = 5

    var isVisible: Bool { panel?.isVisible == true }

    private func make() -> GlassPanel {
        let panel = GlassPanel(keys: true)
        panel.becomesKeyOnlyIfNeeded = true                    // a click on a card leaves the keyboard with the app in front
        NotificationCenter.default.addObserver(forName: NSWindow.didResignKeyNotification, object: panel, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { if self?.hasKeys == true { self?.close() } }                 // the user went elsewhere
        }
        panel.sharingType = .none
        panel.setAccessibilityTitle("Mint Drops")
        scroll.drawsBackground = false
        scroll.hasHorizontalScroller = true
        scroll.scrollerStyle = .overlay
        scroll.horizontalScrollElasticity = .allowed
        scroll.verticalScrollElasticity = .none
        scroll.documentView = row
        for view in [title, about, forget, paste, scroll] as [NSView] { panel.glass.addSubview(view) }
        return panel
    }

    /// `anchor`: the drop. `keyboard`: opened by the shortcut, so the keys are for it; opened by a click, the app in front keeps them.
    func show(_ things: [Thing], minutes: Int, verb: String, anchor: NSRect, in room: NSRect, keyboard: Bool) {
        let panel = self.panel ?? make()
        self.panel = panel
        hasKeys = keyboard || (hasKeys && panel.isVisible)
        self.verb = verb
        let size = fill(things, minutes)
        let below = anchor.midY > room.midY
        let x = min(max(anchor.midX - size.width / 2, room.minX + 8), room.maxX - size.width - 8)
        let y = below ? anchor.minY - size.height + 2 : anchor.maxY + 6
        let coming = !panel.isVisible
        panel.show(NSRect(x: x.rounded(), y: min(max(y, room.minY + 8), room.maxY - size.height - 8).rounded(), width: size.width, height: size.height))
        if coming { row.scroll(.zero); drip() }
        if hasKeys { panel.makeKey() }
        listen()
        leaving += 1
        if things.isEmpty { leave(after: 2.5) }
    }

    /// Its content. -> How big it is.
    func fill(_ things: [Thing], _ minutes: Int) -> NSSize {
        picked = picked.filter { id in things.contains { $0.id == id } }
        let now = at < cards.count ? cards[at].thing.id : nil
        cards.forEach { $0.removeFromSuperview() }
        cards = things.enumerated().map { n, thing in
            let card = Card(thing, key: hasKeys && n < 9 ? n + 1 : nil)
            card.setFrameOrigin(NSPoint(x: CGFloat(n) * (Card.size.width + Tray.gap), y: 0))
            card.onClick = { [weak self, id = thing.id] in self?.click(id) }
            card.onPick = { [weak self, id = thing.id] in self?.pick(id) }
            row.addSubview(card)
            return card
        }
        at = max(0, cards.firstIndex { $0.thing.id == now } ?? 0)
        let shown = CGFloat(min(max(things.count, 2), Tray.most)), all = CGFloat(things.count)
        let wide = max(300, shown * Card.size.width + (shown - 1) * Tray.gap + (things.count > Tray.most ? 40 : 0))      // (a part of the next one: there are more)
        row.frame = NSRect(x: 0, y: 0, width: max(0, all * Card.size.width + (all - 1) * Tray.gap), height: Card.size.height)
        scroll.frame = NSRect(x: Tray.edge, y: Tray.edge, width: wide, height: things.isEmpty ? 0 : Card.size.height)
        let size = NSSize(width: wide + 2 * Tray.edge, height: (things.isEmpty ? 0 : Card.size.height + 10) + Tray.head + 2 * Tray.edge - 4)
        let top = size.height - Tray.edge - Tray.head + 4
        title.stringValue = things.isEmpty ? "Nothing copied just now" : "Just copied"
        title.sizeToFit()
        title.setFrameOrigin(NSPoint(x: Tray.edge + 2, y: top + (Tray.head - title.frame.height) / 2))
        about.stringValue = things.count < 2 ? "" : "click one, or pick several with their circles"
        forget.toolTip = "They go by themselves " + (minutes == 1 ? "a minute" : "\(minutes) minutes") + " after you copied them"
        about.sizeToFit()
        about.setFrameOrigin(NSPoint(x: title.frame.maxX + 7, y: top + (Tray.head - about.frame.height) / 2))
        paste.setFrameOrigin(NSPoint(x: 0, y: top))
        forget.setFrameOrigin(NSPoint(x: 0, y: top))
        edge = size.width - Tray.edge
        paint()
        return size
    }
    private var edge: CGFloat = 0

    private func paint() {
        for (n, card) in cards.enumerated() {
            card.picked = picked.firstIndex(of: card.thing.id).map { $0 + 1 }
            card.chosen = hasKeys && n == at
        }
        paste.isHidden = picked.isEmpty
        paste.name = "\(verb) \(picked.count)"
        forget.isHidden = cards.isEmpty
        paste.setFrameOrigin(NSPoint(x: edge - paste.frame.width, y: paste.frame.minY))
        forget.setFrameOrigin(NSPoint(x: (paste.isHidden ? edge : paste.frame.minX - 8) - forget.frame.width, y: forget.frame.minY))
        about.isHidden = about.frame.maxX > forget.frame.minX - 6
    }

    /// The cards come down one after the other.
    private func drip() {
        guard !Look.calm else { return }
        for (n, card) in cards.prefix(Tray.most + 1).enumerated() {
            let fall = CASpringAnimation(keyPath: "transform.translation.y")
            (fall.fromValue, fall.toValue, fall.mass, fall.stiffness, fall.damping) = (22, 0, 1, 300, 20)
            fall.duration = fall.settlingDuration
            let come = CABasicAnimation(keyPath: "opacity")
            (come.fromValue, come.toValue, come.duration) = (0, 1, 0.14)
            for move in [fall, come] {
                move.beginTime = CACurrentMediaTime() + 0.035 * Double(n)
                move.fillMode = .backwards
                card.layer?.add(move, forKey: move.keyPath)
            }
        }
    }

    // --- choosing

    private func click(_ id: Int) {
        guard picked.isEmpty else { pick(id); return }                 // some are picked: one more, or one less
        if let card = cards.first(where: { $0.thing.id == id }) { onChoose?([card.thing]) }
    }

    func pick(_ id: Int) {
        if let there = picked.firstIndex(of: id) { picked.remove(at: there) } else { picked.append(id) }
        if let n = cards.firstIndex(where: { $0.thing.id == id }) { at = n }
        paint()
    }

    private func choose() {
        let chosen = picked.isEmpty ? (at < cards.count ? [cards[at].thing] : []) : picked.compactMap { id in cards.first { $0.thing.id == id }?.thing }
        if !chosen.isEmpty { onChoose?(chosen) }
    }

    /// -> True: the key was for the tray.
    func key(_ code: UInt16, _ letters: String, command: Bool = false) -> Bool {
        stir = Date()
        if command {
            if letters == "a" { picked = picked.count == cards.count ? [] : picked + cards.map(\.thing.id).filter { !picked.contains($0) }; paint() }
            return letters == "a"
        }
        switch code {
        case 53: picked.isEmpty ? close() : { picked = []; paint() }()
        case 36, 76: choose()
        case 49: if at < cards.count { pick(cards[at].thing.id) }
        case 123, 124:
            guard !cards.isEmpty else { return true }
            at = (at + (code == 124 ? 1 : -1) + cards.count) % cards.count
            row.scrollToVisible(cards[at].frame.insetBy(dx: -Tray.gap, dy: 0))
            paint()
        default:
            guard let n = Tray.digits.firstIndex(of: code).map({ $0 + 1 }) ?? Int(letters), n >= 1, n <= min(9, cards.count) else { return true }      // (another key does nothing)
            click(cards[n - 1].thing.id)
        }
        return true
    }

    /// The keys 1 to 9 over the letters, whatever they type on this keyboard (on a French one, 1 is &).
    private static let digits: [UInt16] = [18, 19, 20, 21, 23, 22, 26, 28, 25]
    /// When a key was last pressed in it.
    private var stir = Date.distantPast
    /// Somebody is at it.
    var isUsed: Bool { isVisible && (panel?.frame.contains(NSEvent.mouseLocation) == true || Date().timeIntervalSince(stir) < 10) }

    private func listen() {
        if keys == nil {
            keys = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
                guard let self, event.window === self.panel else { return event }
                let held = event.modifierFlags.intersection([.command, .option, .control])
                guard held.isEmpty || held == .command else { return event }
                return self.key(event.keyCode, (held == .command ? event.characters : event.charactersIgnoringModifiers) ?? "", command: held == .command) ? nil : event
            }
        }
        if outside == nil {
            outside = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] _ in MainActor.assumeIsolated { self?.close() } }
        }
    }

    private func leave(after seconds: Double) {
        let now = leaving
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { [weak self] in MainActor.assumeIsolated { if self?.leaving == now { self?.close() } } }
    }

    func close() {
        guard isVisible else { return }
        leaving += 1
        for monitor in [keys, outside].compactMap({ $0 }) { NSEvent.removeMonitor(monitor) }
        (keys, outside, hasKeys, picked, at) = (nil, nil, false, [], 0)
        panel?.hide()
        cards.forEach { $0.removeFromSuperview() }                     // (their pictures don't stay in memory)
        cards = []
        onClose?()
    }

    // --- for the pictures of the tests
    func view(_ things: [Thing], minutes: Int, keyboard: Bool = false) -> NSView {
        let panel = self.panel ?? make()
        self.panel = panel
        hasKeys = keyboard
        panel.setContentSize(fill(things, minutes))
        return panel.glass
    }
}

/// A round button.
@MainActor
final class Pill: NSButton {
    private let act: () -> Void, main: Bool
    var name: String { didSet { if name != oldValue { paint() } } }

    init(_ name: String, main: Bool = false, act: @escaping () -> Void) {
        (self.name, self.main, self.act) = (name, main, act)
        super.init(frame: .zero)
        isBordered = false
        wantsLayer = true
        layer?.cornerRadius = 13
        layer?.backgroundColor = (main ? Look.mint : NSColor.white.withAlphaComponent(0.12)).cgColor
        target = self
        action = #selector(press)
        paint()
    }
    required init?(coder: NSCoder) { nil }

    private func paint() {
        attributedTitle = NSAttributedString(string: name, attributes: [.font: NSFont.systemFont(ofSize: 12, weight: .semibold),
                                                                        .foregroundColor: main ? NSColor.black.withAlphaComponent(0.85) : Look.ink])
        setFrameSize(NSSize(width: ceil(attributedTitle.size().width) + 24, height: 26))
    }

    @objc private func press() { act() }
    override var needsPanelToBecomeKey: Bool { false }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}
