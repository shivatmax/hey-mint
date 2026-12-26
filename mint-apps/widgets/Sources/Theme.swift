// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// How all widgets look together: a few ready themes, and each of their parts to choose.

import AppKit

struct Theme: Equatable {
    /// Only what differs from the usual look.
    private(set) var set: [String: String] = [:]
    init(_ set: [String: String] = [:]) { for (key, value) in set { self[key] = value } }

    struct Part { let key: String, title: String, choices: [(key: String, name: String)] }
    /// The first choice is the usual one.
    static let parts = [
        Part(key: "colors", title: "Colour", choices: [("wallpaper", "From the wallpaper")] + Hue.named.map { ($0.key, $0.name) }),
        Part(key: "accent", title: "Highlights", choices: [("same", "Like the cards")] + Hue.named.map { ($0.key, $0.name) }),
        Part(key: "look", title: "Light or dark", choices: [("auto", "Like the Mac"), ("light", "Light"), ("dark", "Dark")]),
        Part(key: "cards", title: "Cards", choices: [("full", "Colourful"), ("quiet", "Quiet")]),
        Part(key: "tones", title: "Variety", choices: [("many", "Three tones"), ("one", "One tone")]),
        Part(key: "style", title: "Background", choices: [("solid", "Solid"), ("glass", "See-through")]),
        Part(key: "corners", title: "Corners", choices: [("round", "Round"), ("soft", "Soft"), ("small", "Small")]),
        Part(key: "letters", title: "Letters", choices: [("rounded", "Rounded"), ("plain", "Plain"), ("serif", "Serif"), ("mono", "Typewriter")])]

    static let ready: [(name: String, theme: Theme)] = [
        ("Wallpaper", Theme()),
        ("Midnight", Theme(["colors": "grey", "accent": "red", "look": "dark", "cards": "quiet", "letters": "plain", "corners": "soft"])),
        ("Paper", Theme(["colors": "yellow", "accent": "orange", "look": "light", "cards": "quiet", "letters": "serif", "corners": "soft"])),
        ("Glass", Theme(["cards": "quiet", "style": "glass"])),
        ("Candy", Theme(["colors": "rose", "look": "light"])),
        ("Ocean", Theme(["colors": "blue", "look": "dark", "tones": "one"])),
        ("Forest", Theme(["colors": "green", "accent": "yellow", "look": "dark", "tones": "one"])),
        ("Ink", Theme(["colors": "grey", "cards": "quiet", "letters": "mono", "corners": "small"]))]

    static func knows(_ key: String, _ value: Any) -> Bool { parts.contains { $0.key == key && $0.choices.contains { $0.key == value as? String } } }

    subscript(key: String) -> String {
        get { set[key] ?? Theme.parts.first { $0.key == key }?.choices[0].key ?? "" }
        set {
            guard let part = Theme.parts.first(where: { $0.key == key }), part.choices.contains(where: { $0.key == newValue }) else { return }
            set[key] = newValue == part.choices[0].key ? nil : newValue
        }
    }

    var corner: CGFloat { ["soft": 20, "small": 9][self["corners"]] ?? 30 }
    var letters: NSFontDescriptor.SystemDesign { ["plain": .default, "serif": .serif, "mono": .monospaced][self["letters"]] ?? .rounded }

    /// `paper`: the hue of the wallpaper. `mac`: the Mac is dark now.
    @MainActor func tone(paper: Hue, mac: Bool) -> CardView.Tone {
        CardView.Tone(hue: Hue.of(self["colors"]) ?? paper, dark: self["look"] == "auto" ? mac : self["look"] == "dark", glass: self["style"] == "glass",
                      accent: Hue.of(self["accent"]), quiet: self["cards"] == "quiet", one: self["tones"] == "one", corner: corner, letters: letters)
    }
}

/// The page of the window where the theme is chosen. A click changes all widgets at once.
final class ThemePage: Page {
    private weak var board: Board?
    private let turn: @MainActor (Gallery.Tab) -> Void
    private static let edge: CGFloat = 28, gap: CGFloat = 14, tile = CGSize(width: 175.5, height: 138)
    private var tiles: [[Sample]] = []

    init(_ board: Board, turn: @escaping @MainActor (Gallery.Tab) -> Void) {
        (self.board, self.turn) = (board, turn)
        super.init(frame: NSRect(x: 0, y: 0, width: GalleryPage.wide, height: 836))
        lay()
    }
    required init?(coder: NSCoder) { fatalError("not used") }

    private var tone: CardView.Tone { board?.look ?? Theme().tone(paper: Hue.of("mint")!, mac: false) }
    override var palette: Palette { Palette(tone.hue, dark: tone.dark, plain: true, accent: tone.accent) }

    func lay() {
        guard let board else { return }
        tiles = Theme.ready.map { _, theme in
            let tone = theme.tone(paper: board.paperHue, mac: board.macDark)
            return ["clock", "weather"].compactMap { Kind.of($0) }.map { Sample($0, .small, tone, scale: 0.44) }
        }
        needsDisplay = true
    }

    override func paint(_ c: Canvas) {
        Canvas.letters = tone.letters
        let edge = ThemePage.edge, gap = ThemePage.gap, tile = ThemePage.tile
        Gallery.head(c, .theme, "Theme", "One click and all your widgets change. A single widget can still have its own look, in its settings.", turn)
        guard let board else { return }
        for (n, (name, theme)) in Theme.ready.enumerated() {
            let box = CGRect(x: edge + CGFloat(n % 4) * (tile.width + gap), y: 116 + CGFloat(n / 4) * (tile.height + gap), width: tile.width, height: tile.height)
            let on = board.theme == theme, key = "theme-\(name)", tone = theme.tone(paper: board.paperHue, mac: board.macDark)
            c.pill(box, c.shade(key, c.palette.soft), corner: 22)
            // A piece of desktop with two widgets on it.
            let desk = CGRect(x: box.minX + 8, y: box.minY + 8, width: box.width - 16, height: 92)
            c.pill(desk, tone.dark ? oklch(0.18, 0.02 * tone.hue.strength, tone.hue.degrees) : oklch(0.80, 0.05 * tone.hue.strength, tone.hue.degrees), corner: 16)
            for (m, image) in (n < tiles.count && sees(box) ? tiles[n] : []).enumerated() {
                image.draw(in: CGRect(x: desk.midX - 75 + CGFloat(m) * 78, y: desk.minY + 10, width: 72, height: 72))
            }
            Canvas.letters = self.tone.letters
            c.text(name, 13, .heavy, on ? c.palette.accent : nil, in: CGRect(x: box.minX + 14, y: box.minY + 107, width: box.width - 44, height: 20))
            if on {
                c.line(NSBezierPath(roundedRect: box.insetBy(dx: 1.25, dy: 1.25), xRadius: 21, yRadius: 21), c.palette.accent, 2.5)
                let dot = CGRect(x: box.maxX - 29, y: box.minY + 108, width: 18, height: 18)
                c.pill(dot, c.palette.accent)
                c.symbol("checkmark", 9, c.palette.onAccent, center: NSPoint(x: dot.midX, y: dot.midY), weight: .heavy)
            }
            c.hit(key, box, "Theme \(name)", on: on) { [weak self] in self?.board?.wear(theme) }
        }
        var y = 116 + (tile.height + gap) * 2 + 12
        c.text("Your own mix", 16, .heavy, in: CGRect(x: edge, y: y, width: 400, height: 24))
        y += 36
        for part in Theme.parts {
            c.text(part.title, 13, .bold, in: CGRect(x: edge, y: y, width: 130, height: 30), middle: true)
            var x: CGFloat = 170
            for (key, name) in part.choices {
                let on = board.theme[part.key] == key, id = "\(part.key)-\(key)"
                if let hue = Hue.of(key) {
                    let box = CGRect(x: x, y: y + 1, width: 28, height: 28), shown = Palette(hue, dark: tone.dark)
                    c.fill((on ? Shape.cookie9 : .circle).path(in: box.insetBy(dx: 2, dy: 2)), c.shade(id, shown.accent))
                    if on { c.symbol("checkmark", 10, shown.onAccent, center: NSPoint(x: box.midX, y: box.midY), weight: .heavy) }
                    c.hit(id, box, "\(part.title): \(name)", on: on) { [weak self] in self?.board?.mix(part.key, key) }
                    x = box.maxX + 8
                } else {
                    let wide = ceil(NSAttributedString(string: name, attributes: [.font: Canvas.font(12, .bold)]).size().width) + 26, box = CGRect(x: x, y: y + 1, width: wide, height: 28)
                    c.pill(box, c.shade(id, on ? c.palette.accent : c.palette.track))
                    c.text(name, 12, .bold, on ? c.palette.onAccent : c.palette.ink, in: box, align: .center, middle: true, silent: true)
                    c.hit(id, box, "\(part.title): \(name)", on: on) { [weak self] in self?.board?.mix(part.key, key) }
                    x = box.maxX + 8
                }
            }
            y += 40
        }
    }

    override func accessibilityLabel() -> String? { "Theme" }
}
