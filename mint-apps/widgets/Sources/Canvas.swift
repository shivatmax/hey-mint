// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Drawing a card: words, symbols, buttons. A button is drawn and made clickable in one go.

import AppKit

/// Something on a card that can be clicked.
struct Hit {
    let key: String, rect: CGRect, label: String
    let on: Bool?                            // a checkbox: ticked or not (VoiceOver says so)
    let unseen: Bool                        // for VoiceOver only: the pointer would find nothing there
    let act: @MainActor () -> Void
}

@MainActor
final class Canvas {
    let size: CGSize, palette: Palette
    let hover: String?, down: String?
    /// The corners of the card.
    var corner: CGFloat = 30
    /// The letters of the card that is being drawn.
    static var letters = NSFontDescriptor.SystemDesign.rounded
    private(set) var hits: [Hit] = []
    /// What VoiceOver reads: the words, in the order they were drawn.
    private(set) var said: [String] = []

    init(size: CGSize, palette: Palette, hover: String?, down: String?) {
        self.size = size
        self.palette = palette
        self.hover = hover
        self.down = down
    }

    var rect: CGRect { CGRect(origin: .zero, size: size) }
    var inside: CGRect { rect.insetBy(dx: 16, dy: 15) }

    static func font(_ size: CGFloat, _ weight: NSFont.Weight, wide: Bool = false) -> NSFont {
        if wide { return NSFont.monospacedDigitSystemFont(ofSize: size, weight: weight).drawn(letters, size) }
        return NSFont.systemFont(ofSize: size, weight: weight).drawn(letters, size)
    }

    /// -> how wide and high it became. `lines` 0: as many as fit.
    @discardableResult
    func text(_ words: String, _ size: CGFloat, _ weight: NSFont.Weight = .medium, _ color: NSColor? = nil, in rect: CGRect,
              align: NSTextAlignment = .left, lines: Int = 1, fit: Bool = false, middle: Bool = false, struck: Bool = false,
              silent: Bool = false) -> CGSize {
        guard !words.isEmpty, rect.width > 1, rect.height > 1 else { return .zero }
        let style = NSMutableParagraphStyle()
        style.alignment = align
        style.lineBreakMode = lines == 1 ? .byTruncatingTail : .byWordWrapping
        style.hyphenationFactor = 0
        var size = size, written = NSAttributedString()
        func write() {
            var look: [NSAttributedString.Key: Any] = [.font: Canvas.font(size, weight, wide: words.contains { $0.isNumber }),
                                                       .foregroundColor: color ?? palette.ink, .paragraphStyle: style]
            if struck { look[.strikethroughStyle] = NSUnderlineStyle.single.rawValue }
            written = NSAttributedString(string: words, attributes: look)
        }
        write()
        if fit {
            while size > 8, written.size().width > rect.width { size -= max(0.5, size * 0.04); write() }
        }
        let high = Canvas.font(size, weight).ascender - Canvas.font(size, weight).descender + 1
        var box = rect
        let options: NSString.DrawingOptions = [.usesLineFragmentOrigin, .truncatesLastVisibleLine]
        let room = lines == 1 ? high : lines == 0 ? rect.height : min(rect.height, high * CGFloat(lines))
        let taken = written.boundingRect(with: CGSize(width: rect.width, height: room), options: options).size
        box.size.height = lines == 1 ? high : min(room, ceil(taken.height) + 1)
        if middle { box.origin.y = rect.midY - box.height / 2 }
        written.draw(with: box, options: options)
        if !silent { said.append(words) }
        return CGSize(width: ceil(taken.width), height: box.height)
    }

    func say(_ words: String) { said.append(words) }

    func symbol(_ name: String, _ size: CGFloat, _ color: NSColor, center: NSPoint, weight: NSFont.Weight = .semibold) {
        let look = NSImage.SymbolConfiguration(pointSize: size, weight: weight).applying(.init(paletteColors: [color]))
        guard let image = NSImage(systemSymbolName: name, accessibilityDescription: nil)?.withSymbolConfiguration(look) else { return }
        let box = image.size
        image.draw(in: CGRect(x: center.x - box.width / 2, y: center.y - box.height / 2, width: box.width, height: box.height),
                   from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
    }

    func fill(_ path: NSBezierPath, _ color: NSColor) { color.setFill(); path.fill() }
    func line(_ path: NSBezierPath, _ color: NSColor, _ width: CGFloat) { path.lineWidth = width; color.setStroke(); path.stroke() }
    func pill(_ rect: CGRect, _ color: NSColor, corner: CGFloat? = nil) {
        let corner = min(corner ?? .infinity, rect.height / 2, rect.width / 2)
        fill(NSBezierPath(roundedRect: rect, xRadius: corner, yRadius: corner), color)
    }

    /// A small shape with a symbol in it, as at the top of many cards.
    func badge(_ name: String, at point: NSPoint, side: CGFloat = 32, shape: Shape = .cookie9) {
        fill(shape.path(in: CGRect(x: point.x, y: point.y, width: side, height: side)), palette.accent)
        symbol(name, side * 0.44, palette.onAccent, center: NSPoint(x: point.x + side / 2, y: point.y + side / 2), weight: .bold)
    }

    /// Badge and title on one line. -> what is left under it.
    @discardableResult
    func head(_ name: String, _ title: String, shape: Shape = .cookie9, note: String = "") -> CGRect {
        let inside = inside
        badge(name, at: inside.origin, side: 28, shape: shape)
        var room = CGRect(x: inside.minX + 36, y: inside.minY, width: inside.width - 36, height: 28)
        if !note.isEmpty, size.width > 200 {
            let taken = text(note, 11.5, .semibold, palette.faint, in: CGRect(x: inside.midX, y: inside.minY, width: inside.width / 2, height: 28),
                             align: .right, middle: true)
            room.size.width -= taken.width + 8
        }
        text(title, 13, .bold, in: room, middle: true)
        return CGRect(x: inside.minX, y: inside.minY + 38, width: inside.width, height: inside.height - 38)
    }

    func hit(_ key: String, _ rect: CGRect, _ label: String, on: Bool? = nil, unseen: Bool = false, _ act: @escaping @MainActor () -> Void) {
        hits.append(Hit(key: key, rect: rect, label: label, on: on, unseen: unseen, act: act))
    }

    /// Its colour under the pointer and while it is pressed.
    func shade(_ key: String, _ color: NSColor) -> NSColor {
        let by: CGFloat = down == key ? 0.18 : hover == key ? 0.09 : 0
        return by == 0 ? color : color.blended(withFraction: by, of: palette.ink) ?? color
    }

    /// A round button: its corners tighten while it is pressed.
    func button(_ key: String, _ name: String, _ label: String, _ rect: CGRect, main: Bool = false, size: CGFloat? = nil,
                _ act: @escaping @MainActor () -> Void) {
        let color = main ? palette.accent : palette.soft
        pill(rect, shade(key, color), corner: down == key ? rect.height * 0.28 : nil)
        symbol(name, size ?? rect.height * 0.4, main ? palette.onAccent : palette.ink, center: NSPoint(x: rect.midX, y: rect.midY), weight: .bold)
        hit(key, rect, label, act)
    }

    /// A button with words, in the middle of `rect`.
    func wordButton(_ key: String, _ words: String, center: NSPoint, main: Bool = true, _ act: @escaping @MainActor () -> Void) {
        let width = min(size.width - 24, NSAttributedString(string: words, attributes: [.font: Canvas.font(12.5, .bold)]).size().width + 28)
        let rect = CGRect(x: center.x - width / 2, y: center.y - 15, width: width, height: 30)
        pill(rect, shade(key, main ? palette.accent : palette.soft), corner: down == key ? 9 : nil)
        text(words, 12.5, .bold, main ? palette.onAccent : palette.ink, in: rect.insetBy(dx: 8, dy: 0), align: .center, middle: true, silent: true)
        hit(key, rect, words, act)
    }

    func bar(_ part: Double, in rect: CGRect, wave: Bool = true) {
        let y = rect.midY, thick: CGFloat = min(6, rect.height), part = min(1, max(0, part))
        let done = max(0, rect.width * part)
        if part < 0.995 {
            let start = part <= 0 ? rect.minX : rect.minX + done + thick + 3
            if start < rect.maxX - thick {
                let rest = NSBezierPath()
                rest.move(to: NSPoint(x: start, y: y)); rest.line(to: NSPoint(x: rect.maxX - thick / 2, y: y))
                rest.lineCapStyle = .round
                line(rest, palette.track, thick)
            }
        }
        if part > 0 {
            line(Wave.bar(from: NSPoint(x: rect.minX + thick / 2, y: y), length: max(1, done - thick / 2), height: wave && done > 30 ? 2.6 : 0),
                 palette.accent, thick)
        }
    }

    func ring(_ part: Double, center: NSPoint, radius: CGFloat, thick: CGFloat = 8, wave: Bool = true, phase: Double = 0) {
        let part = min(1, max(0, part))
        if part < 0.97 {
            let gap = Double((thick + 5) / radius) / (2 * .pi), rest = NSBezierPath()
            let from = part <= 0 ? 0 : part + gap, to = part <= 0 ? 1 : 1 - gap
            if to > from {
                for step in 0...90 {
                    let turn = (from + (to - from) * Double(step) / 90) * 2 * .pi
                    let point = NSPoint(x: Double(center.x) + sin(turn) * Double(radius), y: Double(center.y) - cos(turn) * Double(radius))
                    step == 0 ? rest.move(to: point) : rest.line(to: point)
                }
                rest.lineCapStyle = .round
                line(rest, palette.track, thick)
            }
        }
        if part > 0 {
            line(Wave.ring(center: center, radius: radius, part: part, height: wave ? 2.4 : 0, phase: phase), palette.accent, thick)
        }
    }

    /// For a card that has nothing to show yet: why, and what to do about it.
    func empty(_ name: String, _ words: String, button: String? = nil, _ act: (@MainActor () -> Void)? = nil) {
        let small = size.width < 200, middle = size.height / 2 - (button == nil ? 0 : 20)
        badge(name, at: NSPoint(x: size.width / 2 - 18, y: middle - 42), side: 36)
        text(words, small ? 11.5 : 13, .semibold, palette.ink, in: CGRect(x: 14, y: middle + 2, width: size.width - 28, height: 34),
             align: .center, lines: 2)
        if let button, let act { wordButton("empty", button, center: NSPoint(x: size.width / 2, y: middle + 58), act) }
    }
}

extension NSFont {
    func drawn(_ design: NSFontDescriptor.SystemDesign, _ size: CGFloat) -> NSFont {
        design == .default ? self : fontDescriptor.withDesign(design).flatMap { NSFont(descriptor: $0, size: size) } ?? self
    }
}
