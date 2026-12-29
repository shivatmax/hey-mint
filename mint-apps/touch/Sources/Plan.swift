// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What each place does. A place is an edge or a corner of the trackpad, or a side of the screen's frame.

import Foundation

enum Place: String, CaseIterable, Codable {
    case left, right, top, bottom                           // the trackpad's edges
    case topLeft, topRight, bottomLeft, bottomRight         // its corners
    case frameLeft, frameTop, frameRight                    // the frame around the screen

    static let edges: [Place] = [.left, .right, .top, .bottom]
    static let corners: [Place] = [.topLeft, .topRight, .bottomLeft, .bottomRight]
    static let frame: [Place] = [.frameLeft, .frameTop, .frameRight]

    var isEdge: Bool { Self.edges.contains(self) }
    var isCorner: Bool { Self.corners.contains(self) }
    var isFrame: Bool { Self.frame.contains(self) }
    /// Up and down, or left and right.
    var upright: Bool { self == .left || self == .right }

    var name: String {
        switch self {
        case .left: return "Left edge"
        case .right: return "Right edge"
        case .top: return "Top edge"
        case .bottom: return "Bottom edge"
        case .topLeft: return "Top left corner"
        case .topRight: return "Top right corner"
        case .bottomLeft: return "Bottom left corner"
        case .bottomRight: return "Bottom right corner"
        case .frameLeft: return "Left of the screen"
        case .frameTop: return "Top of the screen"
        case .frameRight: return "Right of the screen"
        }
    }

    var ways: [Way] { isEdge ? [.slide] : isCorner ? [.twice] : [.once, .twice] }
}

enum Way: String, Codable {
    case slide, once, twice
    var name: String { self == .slide ? "Slide a finger along it" : self == .once ? "One tap" : "Two taps" }
}

/// One thing a slide can do.
enum Glide: String, CaseIterable {
    case nothing, volume, brightness, keys, tracks, desktops

    func title(upright: Bool) -> String {
        switch self {
        case .nothing: return "Nothing"
        case .volume: return "Volume"
        case .brightness: return "Screen brightness"
        case .keys: return "Keyboard light"
        case .tracks: return "Next or previous track"
        case .desktops: return "Next or previous desktop"
        }
    }
    var symbol: String {
        switch self {
        case .nothing: return "minus"
        case .volume: return "speaker.wave.2.fill"
        case .brightness: return "sun.max.fill"
        case .keys: return "light.max"
        case .tracks: return "forward.fill"
        case .desktops: return "rectangle.split.3x1.fill"
        }
    }
    /// It follows the finger; the others go one step at a time.
    var isLevel: Bool { self == .volume || self == .brightness || self == .keys }
}

/// One thing taps can do.
struct Deed: Codable, Equatable {
    enum Kind: String, CaseIterable, Codable {
        case nothing, app, page, file, keys, shortcut
        case play, next, previous, mute
        case windows, desktop, before, after, shot, lock

        static let plain: [Kind] = [.play, .next, .previous, .mute, .windows, .desktop, .before, .after, .shot, .lock]
        static let asks: [Kind] = [.app, .page, .file, .keys, .shortcut]        // these need to know which one

        var title: String {
            switch self {
            case .nothing: return "Nothing"
            case .app: return "Open an app"
            case .page: return "Open a web page"
            case .file: return "Open a file or folder"
            case .keys: return "Press keys"
            case .shortcut: return "Run a shortcut from Shortcuts"
            case .play: return "Play or pause"
            case .next: return "Next track"
            case .previous: return "Previous track"
            case .mute: return "Sound off or on"
            case .windows: return "Mission Control"
            case .desktop: return "Show the desktop"
            case .before: return "Previous desktop"
            case .after: return "Next desktop"
            case .shot: return "Take a screenshot"
            case .lock: return "Lock the Mac"
            }
        }
        var symbol: String {
            switch self {
            case .nothing: return "minus"
            case .app: return "app.fill"
            case .page: return "globe"
            case .file: return "folder.fill"
            case .keys: return "command"
            case .shortcut: return "square.2.layers.3d.fill"
            case .play: return "playpause.fill"
            case .next: return "forward.fill"
            case .previous: return "backward.fill"
            case .mute: return "speaker.slash.fill"
            case .windows: return "rectangle.3.group.fill"
            case .desktop: return "menubar.dock.rectangle"
            case .before: return "arrow.left.square.fill"
            case .after: return "arrow.right.square.fill"
            case .shot: return "camera.viewfinder"
            case .lock: return "lock.fill"
            }
        }
        /// macOS lets only programs with Accessibility press keys.
        var pressesKeys: Bool { [.keys, .play, .next, .previous, .before, .after].contains(self) }
    }

    var kind = Kind.nothing
    private var newer: String?      // the word for a kind that only a newer version knows: it is kept
    var value = ""                  // a path, an address, a shortcut's name, or keys (`Keys`)
    var name = ""                   // the words for it
    var browser: Browser?           // a page: only in this one; nil: the browser macOS uses

    struct Browser: Codable, Equatable {
        var id: String, name: String
        init(id: String, name: String) { (self.id, self.name) = (id, name) }
        /// One that can't be read is none that is here: the page stays, and doesn't open in another one.
        init(from decoder: Decoder) throws {
            let box = try? decoder.container(keyedBy: CodingKeys.self)
            let id = (try? box?.decode(String.self, forKey: .id)).flatMap { $0.isEmpty ? nil : $0 }
            self.init(id: id ?? "?", name: (try? box?.decode(String.self, forKey: .name)) ?? id ?? "The browser")
        }
    }

    static let nothing = Deed()

    /// It knows enough to be done.
    var isReady: Bool { kind == .page ? Self.address(value) != nil : kind != .nothing && (!Kind.asks.contains(kind) || !value.isEmpty) }

    /// "Chrome", "⌘⇧4", "Mission Control", "example.com in Safari".
    var words: String {
        guard Kind.asks.contains(kind), !name.isEmpty else { return kind.title }
        return name + (kind == .page ? browser.map { " in \($0.name)" } ?? "" : "")
    }

    init(_ kind: Kind = .nothing, _ value: String = "", name: String = "", browser: Browser? = nil) {
        (self.kind, self.value, self.name, self.browser) = (kind, value, name, browser)
    }

    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: CodingKeys.self)
        let word = try box.decodeIfPresent(String.self, forKey: .kind) ?? ""
        kind = Kind(rawValue: word) ?? .nothing
        newer = Kind(rawValue: word) == nil && !word.isEmpty ? word : nil
        value = try box.decodeIfPresent(String.self, forKey: .value) ?? ""
        name = try box.decodeIfPresent(String.self, forKey: .name) ?? ""
        browser = try box.decodeIfPresent(Browser.self, forKey: .browser)
    }
    func encode(to encoder: Encoder) throws {
        var box = encoder.container(keyedBy: CodingKeys.self)
        try box.encode(newer ?? kind.rawValue, forKey: .kind)
        try box.encode(value, forKey: .value)
        try box.encode(name, forKey: .name)
        try box.encodeIfPresent(browser, forKey: .browser)
    }
    private enum CodingKeys: String, CodingKey { case kind, value, name, browser }

    /// A web address as people type it -> one to open. Only the web: a page must not start something else.
    static func address(_ typed: String) -> URL? {
        let words = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty, !words.contains(where: \.isWhitespace) else { return nil }
        let whole = words.contains("://") ? words : "https://" + words
        guard let url = URL(string: whole), let scheme = url.scheme?.lowercased(), ["http", "https"].contains(scheme),
              let host = url.host, host.contains(".") || host == "localhost" else { return nil }
        return url
    }
}

struct Plan: Codable, Equatable {
    private(set) var glides: [String: String] = [Place.right.rawValue: Glide.volume.rawValue, Place.bottom.rawValue: Glide.brightness.rawValue]
    private(set) var deeds: [String: Deed] = [
        Self.key(.topRight, .twice): Deed(.mute),
        Self.key(.frameLeft, .twice): Deed(.play),
        Self.key(.frameTop, .twice): Deed(.windows),
        Self.key(.frameRight, .twice): Deed(.desktop),
    ]

    init() {}
    /// One thing in the file that makes no sense must not take the others with it.
    init(from decoder: Decoder) throws {
        struct Maybe<T: Decodable>: Decodable { var it: T?; init(from decoder: Decoder) throws { it = try? T(from: decoder) } }
        let box = try decoder.container(keyedBy: CodingKeys.self)
        if let all = try? box.decode([String: Maybe<String>].self, forKey: .glides) { glides = all.compactMapValues(\.it) }
        if let all = try? box.decode([String: Maybe<Deed>].self, forKey: .deeds) { deeds = all.compactMapValues(\.it) }
    }
    private enum CodingKeys: String, CodingKey { case glides, deeds }

    private static func key(_ place: Place, _ way: Way) -> String { "\(place.rawValue).\(way.rawValue)" }

    func glide(_ place: Place) -> Glide { glides[place.rawValue].flatMap(Glide.init) ?? .nothing }
    mutating func set(_ place: Place, _ glide: Glide) { glides[place.rawValue] = glide.rawValue }
    func deed(_ place: Place, _ way: Way) -> Deed { deeds[Self.key(place, way)] ?? .nothing }
    mutating func set(_ place: Place, _ way: Way, _ deed: Deed) { deeds[Self.key(place, way)] = deed }

    var slides: Set<Place> { Set(Place.edges.filter { glide($0) != .nothing }) }
    var corners: Set<Place> { Set(Place.corners.filter { deed($0, .twice).isReady }) }
    func taps(_ way: Way) -> Set<Place> { Set(Place.frame.filter { deed($0, way).isReady }) }
    /// The motion sensor is only read when a tap on the frame does something.
    var wantsKnocks: Bool { !taps(.once).isEmpty || !taps(.twice).isEmpty }
    func does(_ place: Place) -> Bool { place.isEdge ? glide(place) != .nothing : place.ways.contains { deed(place, $0).isReady } }

    static func read(_ file: URL) -> Plan {
        guard let data = try? Data(contentsOf: file) else { return Plan() }
        if let plan = try? JSONDecoder().decode(Plan.self, from: data) { return plan }
        try? data.write(to: file.appendingPathExtension("broken"), options: .atomic)             // the next change writes over it
        return Plan()
    }
    func write(_ file: URL) throws {
        let how = JSONEncoder()
        how.outputFormatting = [.sortedKeys, .prettyPrinted]
        try how.encode(self).write(to: file, options: .atomic)
    }
}
