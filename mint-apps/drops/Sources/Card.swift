// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// One thing on the tray: its preview, the app it is from, how long ago, and a circle to pick it.

import AppKit

@MainActor
final class Card: NSView {
    nonisolated static let size = NSSize(width: 132, height: 124)
    private static let low: CGFloat = 26
    let thing: Thing
    var onClick: (() -> Void)?, onPick: (() -> Void)?
    /// Its place among the picked ones, from 1.
    var picked: Int? { didSet { paint() } }
    /// Where the arrow keys are.
    var chosen = false { didSet { paint() } }
    private var over = false { didSet { paint() } }
    private let circle = NSView(), number = label("", size: 11, weight: .bold, color: .black.withAlphaComponent(0.8)), picture = CALayer()
    private static let circleBox = NSRect(x: size.width - 28, y: size.height - 28, width: 20, height: 20)

    /// `key`: the number that pastes it, when the tray has the keyboard.
    init(_ thing: Thing, key: Int?, now: Date = Date()) {
        self.thing = thing
        super.init(frame: NSRect(origin: .zero, size: Card.size))
        wantsLayer = true
        layer?.cornerRadius = 12
        layer?.cornerCurve = .continuous
        layer?.masksToBounds = true
        let preview = NSView(frame: NSRect(x: 0, y: Card.low, width: Card.size.width, height: Card.size.height - Card.low))
        preview.wantsLayer = true
        addSubview(preview)
        fill(preview)
        let icon = NSImageView(frame: NSRect(x: 9, y: 6, width: 14, height: 14))
        if !thing.from.isEmpty { icon.image = NSWorkspace.shared.icon(forFile: thing.from) }
        else { icon.image = NSImage(systemSymbolName: thing.shot != nil ? "camera.viewfinder" : "doc.on.doc", accessibilityDescription: nil); icon.contentTintColor = Look.soft }
        addSubview(icon)
        let ago = label(Card.ago(thing.at, now), size: 10.5, color: Look.soft)
        ago.frame = NSRect(x: 27, y: 6, width: Card.size.width - 27 - 24, height: 14)
        addSubview(ago)
        if let key {
            let hint = label("\(key)", size: 10.5, weight: .semibold, color: Look.soft)
            hint.alignment = .right
            hint.frame = NSRect(x: Card.size.width - 26, y: 6, width: 16, height: 14)
            addSubview(hint)
        }
        circle.frame = Card.circleBox
        circle.wantsLayer = true
        circle.layer?.cornerRadius = 10
        circle.layer?.borderWidth = 1.5
        number.alignment = .center
        number.frame = NSRect(x: 0, y: 3, width: 20, height: 14)
        circle.addSubview(number)
        addSubview(circle)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self))
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel("\(spoken), \(Card.ago(thing.at, now))")
        setAccessibilityCustomActions([NSAccessibilityCustomAction(name: "Pick for a paste of several") { [weak self] in self?.onPick?(); return true }])
        paint()
    }
    required init?(coder: NSCoder) { nil }

    static func ago(_ at: Date, _ now: Date) -> String {
        let seconds = now.timeIntervalSince(at)
        return seconds < 10 ? "Just now" : seconds < 60 ? "\(Int(seconds / 10) * 10) s ago" : "\(Int(seconds / 60)) min ago"
    }

    private var spoken: String {
        switch thing.kind {
        case .secret: "A password or key"
        case .picture: thing.shot != nil ? "Screenshot" : "Picture"
        case .files: "File: " + thing.files.map { ($0 as NSString).lastPathComponent }.prefix(3).joined(separator: ", ")
        case .link: "Link: " + thing.text.prefix(80)
        case .text, .colour: "Text: " + thing.text.prefix(80)
        }
    }

    // --- the previews

    private func fill(_ view: NSView) {
        let room = view.bounds.insetBy(dx: 10, dy: 8)
        func words(_ text: String, _ size: CGFloat, _ weight: NSFont.Weight = .regular, _ color: NSColor = Look.ink, lines: Int, _ box: NSRect) {
            let words = label(text, size: size, weight: weight, color: color)
            words.maximumNumberOfLines = lines
            words.lineBreakMode = lines == 1 ? .byTruncatingTail : .byWordWrapping
            words.cell?.truncatesLastVisibleLine = true
            words.frame = box
            view.addSubview(words)
        }
        func symbol(_ name: String, _ box: NSRect) {
            let image = NSImageView(frame: box)
            image.image = NSImage(systemSymbolName: name, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 13, weight: .semibold))
            image.contentTintColor = Look.mint
            view.addSubview(image)
        }
        switch thing.kind {
        case .text:
            let text = String(thing.text.prefix(600)).trimmingCharacters(in: .whitespacesAndNewlines)
            let short = text.count <= 24 && !text.contains("\n")
            words(text, short ? 15 : 10.5, short ? .semibold : .regular, lines: short ? 3 : 6, room)
        case .secret:
            symbol("lock.fill", NSRect(x: 10, y: room.maxY - 18, width: 18, height: 18))
            words("••••••••", 15, .bold, lines: 1, NSRect(x: 10, y: 34, width: room.width, height: 20))
            words("Password or key", 10.5, color: Look.soft, box: NSRect(x: 10, y: 14, width: room.width, height: 14))
        case .link:
            let url = URL(string: thing.text.trimmingCharacters(in: .whitespacesAndNewlines))
            symbol("link", NSRect(x: 10, y: room.maxY - 18, width: 18, height: 18))
            let host = url?.host ?? thing.text
            words(host.hasPrefix("www.") ? String(host.dropFirst(4)) : host, 13, .semibold, lines: 1, NSRect(x: 10, y: 48, width: room.width, height: 18))
            let path = (url?.path ?? "").removingPercentEncoding ?? ""
            words(path.count > 1 ? path : "", 10.5, color: Look.soft, box: NSRect(x: 10, y: 16, width: room.width, height: 28), lines: 2)
        case .colour:
            let code = thing.text.trimmingCharacters(in: .whitespacesAndNewlines)
            let colour: NSColor? = Words.colour(code)
            view.layer?.backgroundColor = colour?.cgColor
            let ink: NSColor = Card.isLight(colour) ? NSColor.black.withAlphaComponent(0.75) : NSColor.white
            words(code.uppercased(), 13, .semibold, ink, lines: 1, NSRect(x: 10, y: 10, width: room.width, height: 18))
        case .picture:
            show(view)
        case .files:
            let path = thing.files.first ?? ""
            if thing.files.count == 1, Card.isPicture(path) { show(view); return }
            for n in (0..<min(3, thing.files.count)).reversed() {
                let icon = NSImageView(frame: NSRect(x: 10 + 14 * CGFloat(n), y: 48 - 3 * CGFloat(n), width: 40, height: 40))
                icon.image = NSWorkspace.shared.icon(forFile: thing.files[n])
                view.addSubview(icon)
            }
            words(thing.files.count == 1 ? (path as NSString).lastPathComponent : "\(thing.files.count) files", 11.5, .medium, lines: 2, NSRect(x: 10, y: 8, width: room.width, height: 32))
        }

        func words(_ text: String, _ size: CGFloat, color: NSColor, box: NSRect, lines: Int = 1) { words(text, size, .regular, color, lines: lines, box) }
    }

    private static func isLight(_ colour: NSColor?) -> Bool {
        guard let rgb = colour?.usingColorSpace(.sRGB) else { return false }
        let red: CGFloat = 0.3 * rgb.redComponent, green: CGFloat = 0.59 * rgb.greenComponent, blue: CGFloat = 0.11 * rgb.blueComponent
        return red + green + blue > 0.6
    }

    private static func isPicture(_ path: String) -> Bool { ["png", "jpg", "jpeg", "heic", "gif", "tiff", "webp"].contains((path as NSString).pathExtension.lowercased()) }

    /// The picture is read away from the main thread: a big one takes a moment.
    private func show(_ view: NSView) {
        picture.frame = view.bounds
        picture.masksToBounds = true
        picture.backgroundColor = NSColor.white.withAlphaComponent(0.05).cgColor
        view.layer?.addSublayer(picture)
        let thing = thing
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let small = Picture.small(thing, Int(Card.size.width) * 3)
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.place(small) } }
        }
    }

    func place(_ image: CGImage?) {
        guard let image else { return }
        let shape = Double(image.width) / Double(max(1, image.height)), box = Double(picture.bounds.width / picture.bounds.height)
        let whole = shape > box * 1.8 || shape < box / 1.8 || CGFloat(max(image.width, image.height)) < picture.bounds.width      // a strip, or tiny: all of it
        picture.contentsGravity = whole ? (CGFloat(max(image.width, image.height)) < picture.bounds.height ? .center : .resizeAspect) : .resizeAspectFill
        picture.contents = image
    }

    // --- how it looks now

    private func paint() {
        let on = picked != nil
        layer?.backgroundColor = (on ? Look.mint.withAlphaComponent(0.16) : NSColor.white.withAlphaComponent(over ? 0.13 : 0.07)).cgColor
        layer?.borderWidth = on || chosen ? 1.5 : 1
        layer?.borderColor = (on || chosen ? Look.mint : NSColor.white.withAlphaComponent(0.1)).cgColor
        circle.isHidden = !(on || over || chosen)
        circle.layer?.backgroundColor = (on ? Look.mint : NSColor.black.withAlphaComponent(0.45)).cgColor
        circle.layer?.borderColor = (on ? Look.mint : NSColor.white.withAlphaComponent(0.85)).cgColor
        number.stringValue = picked.map(String.init) ?? ""
        setAccessibilityValue(picked.map { "Picked, number \($0)" })
    }

    override var needsPanelToBecomeKey: Bool { false }
    override var mouseDownCanMoveWindow: Bool { false }
    override func hitTest(_ point: NSPoint) -> NSView? { super.hitTest(point) == nil ? nil : self }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseEntered(with event: NSEvent) { over = true }
    override func mouseExited(with event: NSEvent) { over = false }
    override func mouseUp(with event: NSEvent) {
        let at = convert(event.locationInWindow, from: nil)
        guard bounds.contains(at) else { return }
        let picks = Card.circleBox.insetBy(dx: -8, dy: -8).contains(at) || !event.modifierFlags.intersection([.shift, .command]).isEmpty
        picks ? onPick?() : onClick?()
    }
    override func mouseDown(with event: NSEvent) {}
    override func accessibilityPerformPress() -> Bool { onClick?(); return true }
}
