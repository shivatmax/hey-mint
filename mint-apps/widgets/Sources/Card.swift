// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What a widget is: the part that is saved (Item), what there is to choose from (Kind), and the class each one builds on (Card).

import AppKit

enum Size: String, Codable, CaseIterable {
    case small, medium, large
    static let gap: CGFloat = 16
    var points: CGSize {
        switch self {
        case .small: return CGSize(width: 164, height: 164)
        case .medium: return CGSize(width: 344, height: 164)
        case .large: return CGSize(width: 344, height: 344)
        }
    }
    var name: String { rawValue.capitalized }
}

/// A widget as it is kept in widgets.json. x, y: from the top left of its screen.
struct Item: Codable, Equatable {
    var id = UUID().uuidString
    var kind: String
    var size: Size
    var screen = ""
    var x = 0.0, y = 0.0
    var color = ""                                     // "" = like the others
    var set: [String: String] = [:]
}

/// A value of `set` if it is text, as all of this version's are.
private struct Words: Decodable {
    let text: String?
    init(from decoder: Decoder) throws { text = try? decoder.singleValueContainer().decode(String.self) }
}

extension Item {
    /// Forgiving: what another version wrote differently, or left out, must not cost the user a note.
    init(from decoder: Decoder) throws {
        let have = try decoder.container(keyedBy: CodingKeys.self)
        kind = try have.decode(String.self, forKey: .kind)
        func read<T: Decodable>(_ key: CodingKeys, _ usual: T) -> T { (try? have.decode(T.self, forKey: key)) ?? usual }
        (id, size, screen) = (read(.id, UUID().uuidString), read(.size, .small), read(.screen, ""))
        (x, y, color) = (read(.x, 0), read(.y, 0), read(.color, ""))
        set = read(.set, [String: Words]()).compactMapValues(\.text)
    }
}

/// Something the user can change about one widget.
struct Option {
    enum Sort { case text(String), date, choice([(String, String)]), city, cities, picture, amount([Int], String) }
    let key: String, title: String, sort: Sort, usual: String
    /// Without it there is nothing to show: a new widget asks for it at once.
    var must = false
    /// What there is to choose from.
    var choices: [(key: String, name: String)] {
        switch sort {
        case .choice(let list): return list.map { ($0.0, $0.1) }
        case .amount(let list, let unit): return list.map { (String($0), "\($0) \($0 == 1 && unit.hasSuffix("s") ? String(unit.dropLast()) : unit)") }
        default: return []
        }
    }
}

struct Kind {
    let key: String, name: String, about: String, group: String, symbol: String
    let sizes: [Size], tint: Tint, options: [Option]
    /// Its words are the user's own: removing it asks first.
    let holds: Bool
    /// Counts or rings also while nobody can see it.
    let always: Bool
    let card: Card.Type
    var usual: Size { sizes[0] }
    @MainActor func make(_ item: Item) -> Card { card.init(item, self) }

    init(_ key: String, _ name: String, _ about: String, _ group: String, _ symbol: String, _ sizes: [Size], _ tint: Tint, _ card: Card.Type,
         _ options: [Option] = [], holds: Bool = false, always: Bool = false) {
        (self.key, self.name, self.about, self.group, self.symbol, self.sizes) = (key, name, about, group, symbol, sizes)
        (self.tint, self.card, self.options, self.holds, self.always) = (tint, card, options, holds, always)
    }
}

/// Which of the hues round the main one a card has, so that a full desktop isn't one colour.
enum Tint { case first, second, third, plain }

@MainActor
class Card: NSObject {
    var item: Item
    let kind: Kind
    /// Options every widget has: "own.look", "own.style".
    static let own = "own."
    /// Shows made-up things: in the window where widgets are chosen, and in pictures.
    var sample = false
    /// Set by the view that shows it.
    var redraw: () -> Void = {}
    var save: () -> Void = {}
    var animate: (Double, @escaping (Double) -> Void) -> Void = { _, step in step(1) }
    var edit: () -> Void = {}
    /// The next time it is due has changed.
    var replan: () -> Void = {}
    /// Its time is up: the sound.
    var ring: () -> Void = {}
    weak var view: NSView?

    required init(_ item: Item, _ kind: Kind) { self.item = item; self.kind = kind; super.init() }

    var size: Size { item.size }
    subscript(key: String) -> String {
        get { item.set[key] ?? kind.options.first { $0.key == key }?.usual ?? "" }
        set { item.set[key] = newValue }
    }
    func keep() { save(); redraw() }

    /// Its own shape instead of the usual card with round corners.
    var bare: Bool { false }
    func draw(_ c: Canvas) {}
    /// It came to the screen, or it is time: fetch what is old. `next` says when again (nil: only when something happens).
    func look() {}
    func next(_ now: Date) -> Date? { nil }
    /// Views of its own on top of the drawing (a place to write).
    func attach(to view: NSView) {}
    func arrange(_ palette: Palette) {}
    /// The wheel or two fingers: so many rows.
    func scroll(_ by: Int) {}
    /// It can be typed on.
    var typed: Bool { false }
    func key(_ event: NSEvent) -> Bool { false }
    /// The user gave an option another value.
    func chose(_ key: String) {}
    /// This option does something as the card is now.
    func offers(_ option: Option) -> Bool { true }
    /// A menu of its own with lines that are ticked or not.
    var ticks: (title: String, lines: [(name: String, on: Bool, act: @MainActor () -> Void)])? { nil }
    /// More lines for its menu.
    var extras: [(String, @MainActor () -> Void)] { [] }
    /// Something it was told about changed (Battery, Agenda.changed, …).
    func heard() { look(); redraw() }
    /// It is taken off the desktop for good.
    func removed() {}
}
