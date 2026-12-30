// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What a keyboard is made of, in plain values: what the window changes, what is written to disk, and what the synth builds sounds from.

import Foundation

/// The parts of a mechanical keyboard. Each changes the sound the way the real one does.
struct Parts: Codable, Equatable {
    enum Switch: String, Codable, CaseIterable { case linear, tactile, clicky, silent, spring, dome }
    enum Caps: String, Codable, CaseIterable { case thick, thin, ceramic, soft }
    enum Plate: String, Codable, CaseIterable { case plastic, glass, aluminium, brass }
    enum Case: String, Codable, CaseIterable { case plastic, aluminium, wood, acrylic }

    var key = Switch.linear, caps = Caps.thick, plate = Plate.plastic, body = Case.plastic
    /// 0 to 1: how much foam lies in the case, and how well the switches are oiled.
    var foam = 0.6, oil = 0.8

    init(_ key: Switch = .linear, _ caps: Caps = .thick, _ plate: Plate = .plastic, _ body: Case = .plastic, foam: Double = 0.6, oil: Double = 0.8) {
        (self.key, self.caps, self.plate, self.body, self.foam, self.oil) = (key, caps, plate, body, foam, oil)
    }
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: CodingKeys.self)
        key = (try? box.decode(Switch.self, forKey: .key)) ?? .linear
        caps = (try? box.decode(Caps.self, forKey: .caps)) ?? .thick
        plate = (try? box.decode(Plate.self, forKey: .plate)) ?? .plastic
        body = (try? box.decode(Case.self, forKey: .body)) ?? .plastic
        foam = Self.share(try? box.decode(Double.self, forKey: .foam), 0.6)
        oil = Self.share(try? box.decode(Double.self, forKey: .oil), 0.8)
    }
    static func share(_ value: Double?, _ usual: Double, from low: Double = 0) -> Double {
        guard let value, value.isFinite else { return usual }
        return min(1, max(low, value))
    }
    static func any() -> Parts {
        Parts(Switch.allCases.randomElement()!, Caps.allCases.randomElement()!, Plate.allCases.randomElement()!, Case.allCases.randomElement()!,
              foam: Double(Int.random(in: 0...10)) / 10, oil: Double(Int.random(in: 0...10)) / 10)
    }
}

/// One keyboard on the shelf: built of parts, or something that never was a keyboard (`tune`), or a sound pack from a file (`pack`: its folder).
struct Board: Codable, Equatable, Identifiable {
    var id: String, name: String, about: String, look: String
    var parts: Parts?, tune: String?, pack: String?
    /// -1 deep to 1 bright; and how much of the room is heard, 0 to 1.
    var tone = 0.0, room = 0.25

    init(_ id: String, _ name: String, _ about: String, _ look: String, _ parts: Parts? = nil, tune: String? = nil, pack: String? = nil, tone: Double = 0, room: Double = 0.25) {
        (self.id, self.name, self.about, self.look, self.parts, self.tune, self.pack, self.tone, self.room) = (id, name, about, look, parts, tune, pack, tone, room)
    }
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: CodingKeys.self)
        id = try box.decode(String.self, forKey: .id)
        name = try box.decode(String.self, forKey: .name)
        about = (try? box.decode(String.self, forKey: .about)) ?? ""
        look = (try? box.decode(String.self, forKey: .look)) ?? "mint"
        parts = try? box.decode(Parts.self, forKey: .parts)
        tune = try? box.decode(String.self, forKey: .tune)
        pack = try? box.decode(String.self, forKey: .pack)
        tone = Parts.share(try? box.decode(Double.self, forKey: .tone), 0, from: -1)
        room = Parts.share(try? box.decode(Double.self, forKey: .room), 0.25)
    }
    var isOwn: Bool { id.hasPrefix(Self.own) }
    static let own = "own-"
    static func fresh() -> String { own + UUID().uuidString.prefix(8).lowercased() }
}

/// The keyboards that come with the app.
enum Shelf {
    static let first = "thock"
    static let keyboards = [
        Board("thock", "Thock", "Deep and soft", "mint", Parts(.linear, .thick, .plastic, .plastic, foam: 0.75, oil: 0.95), tone: -0.25),
        Board("cream", "Cream", "Smooth and round", "milk", Parts(.linear, .thick, .glass, .plastic, foam: 0.6, oil: 1), tone: -0.05),
        Board("marble", "Marble", "Like small stones", "ocean", Parts(.linear, .ceramic, .glass, .aluminium, foam: 0.7, oil: 0.9), tone: 0.1),
        Board("clack", "Clack", "Bright and crisp", "carbon", Parts(.linear, .thin, .aluminium, .aluminium, foam: 0.35, oil: 0.7), tone: 0.2),
        Board("click", "Click", "A sharp click each time", "sky", Parts(.clicky, .thin, .aluminium, .plastic, foam: 0.3, oil: 0.4)),
        Board("hammer", "Hammer", "A big, heavy click", "night", Parts(.clicky, .thick, .brass, .aluminium, foam: 0.5, oil: 0.6), tone: -0.35),
        Board("bump", "Bump", "A soft bump on the way", "honey", Parts(.tactile, .thick, .aluminium, .plastic, foam: 0.4, oil: 0.6)),
        Board("panda", "Panda", "Round, with a big bump", "panda", Parts(.tactile, .thick, .plastic, .aluminium, foam: 0.65, oil: 0.95), tone: 0.05),
        Board("cabin", "Cabin", "In a wooden case", "moss", Parts(.linear, .thick, .brass, .wood, foam: 0.3, oil: 0.8), tone: -0.15, room: 0.35),
        Board("hollow", "Hollow", "Metal case, nothing inside", "steel", Parts(.linear, .thin, .brass, .aluminium, foam: 0, oil: 0.3), room: 0.4),
        Board("dome", "Cup", "Rubber, a soft plop", "lavender", Parts(.dome, .thick, .plastic, .plastic, foam: 0.5, oil: 0.9)),
        Board("spring", "Terminal", "Springs that snap", "beige", Parts(.spring, .thick, .aluminium, .plastic, foam: 0.1, oil: 0.3), tone: -0.1, room: 0.35),
        Board("hush", "Whisper", "Quiet, hardly there", "sakura", Parts(.silent, .thick, .plastic, .plastic, foam: 0.9, oil: 1), tone: -0.1, room: 0.1),
        Board("office", "Office", "The one at work", "beige", Parts(.dome, .thin, .plastic, .plastic, foam: 0, oil: 0.2), tone: 0.15),
    ]
    static let others = [
        Board("typewriter", "Typewriter", "With a bell on Return", "ink", tune: "typewriter", room: 0.35),
        Board("bubbles", "Bubbles", "Pop, pop, pop", "candy", tune: "bubbles", room: 0.2),
        Board("drops", "Raindrops", "Water, one drop a key", "ocean", tune: "drops", room: 0.6),
        Board("wood", "Woodblocks", "Small and dry", "moss", tune: "wood", room: 0.3),
        Board("marimba", "Marimba", "Every key a note that fits", "honey", tune: "marimba", room: 0.4),
        Board("musicbox", "Music box", "Tiny and bright", "sakura", tune: "musicbox", room: 0.5),
        Board("piano", "Felt piano", "Quiet chords on Return", "milk", tune: "piano", room: 0.5),
        Board("glass", "Glasses", "Clink", "sky", tune: "glass", room: 0.45),
        Board("arcade", "Arcade", "Beeps from 1985", "night", tune: "arcade", room: 0),
        Board("drums", "Drum machine", "Each row a drum", "carbon", tune: "drums", room: 0.2),
    ]
    static let all = keyboards + others
    static func ready(_ id: String) -> Board? { all.first { $0.id == id } }
}

/// The colours of a keyboard: case, letter keys, the other keys, Return and Escape, the letters on them, the light under them.
struct Paint: Equatable {
    let id: String, name: String, body: UInt32, keys: UInt32, sides: UInt32, accent: UInt32, ink: UInt32, sideInk: UInt32, light: UInt32

    static let all = [
        Paint(id: "mint", name: "Mint", body: 0x2A3A37, keys: 0xF3F6F1, sides: 0xA9DCCB, accent: 0x3DDBA8, ink: 0x33524A, sideInk: 0x1F4A3E, light: 0x3DDBA8),
        Paint(id: "milk", name: "Milk", body: 0xD9D3C8, keys: 0xFBF8F2, sides: 0xE9E1D3, accent: 0xC9A27E, ink: 0x6B5D4F, sideInk: 0x6B5D4F, light: 0xFFD9A8),
        Paint(id: "night", name: "Night", body: 0x14171F, keys: 0x2B3142, sides: 0x1F2432, accent: 0x7C6BF2, ink: 0xC9D0E6, sideInk: 0x98A2C2, light: 0x8F7DFF),
        Paint(id: "carbon", name: "Carbon", body: 0x1B1C1E, keys: 0x3A3C40, sides: 0x2A2B2E, accent: 0xF27A3D, ink: 0xE9E4DC, sideInk: 0xF2A273, light: 0xFF8A4A),
        Paint(id: "beige", name: "Beige", body: 0xB9AE97, keys: 0xEDE6D3, sides: 0xCFC4AB, accent: 0xB85B4B, ink: 0x4B453A, sideInk: 0x4B453A, light: 0xFFC27A),
        Paint(id: "ocean", name: "Ocean", body: 0x16323F, keys: 0xE7F1F4, sides: 0x4E8FA8, accent: 0xF2C14E, ink: 0x1F4A5C, sideInk: 0xF1F8FA, light: 0x4FC3E8),
        Paint(id: "sky", name: "Sky", body: 0x5C7FA8, keys: 0xF4F8FD, sides: 0xB9D3F0, accent: 0x3F7FD9, ink: 0x33547D, sideInk: 0x274A75, light: 0x79B4FF),
        Paint(id: "lavender", name: "Lavender", body: 0x4A4063, keys: 0xF3EFFA, sides: 0xC3B4E3, accent: 0x9270D6, ink: 0x55467A, sideInk: 0x45376B, light: 0xB79AFF),
        Paint(id: "sakura", name: "Blossom", body: 0xE3B7C1, keys: 0xFFF6F7, sides: 0xF6CCD5, accent: 0xE07A93, ink: 0x8A4A5B, sideInk: 0x8A4A5B, light: 0xFF9DB5),
        Paint(id: "moss", name: "Moss", body: 0x6B4F37, keys: 0xEFE9D8, sides: 0x7F8F5E, accent: 0xD08B45, ink: 0x4F4A35, sideInk: 0xF6F3E6, light: 0xD9E07A),
        Paint(id: "honey", name: "Honey", body: 0x4B3A24, keys: 0xFFF3D6, sides: 0xF0C260, accent: 0xDE8A2C, ink: 0x6B4B1C, sideInk: 0x5C3E12, light: 0xFFC64A),
        Paint(id: "candy", name: "Candy", body: 0x7A5BD0, keys: 0xFFF4FB, sides: 0x8FE0E8, accent: 0xFF7EB6, ink: 0x6A4C9C, sideInk: 0x2F6A78, light: 0xFF8AD0),
        Paint(id: "panda", name: "Panda", body: 0xE8E8E6, keys: 0xFFFFFF, sides: 0x2B2C2E, accent: 0x2B2C2E, ink: 0x2B2C2E, sideInk: 0xF4F4F2, light: 0xFFFFFF),
        Paint(id: "steel", name: "Steel", body: 0x9AA3AB, keys: 0x4C545C, sides: 0x363C43, accent: 0xC8D64B, ink: 0xEDF1F4, sideInk: 0xC9D2DA, light: 0xD9E860),
        Paint(id: "ink", name: "Ink", body: 0x1D2B26, keys: 0x101312, sides: 0x101312, accent: 0xC23B32, ink: 0xF2EBD9, sideInk: 0xF2EBD9, light: 0xE8C98A),
    ]
    static func named(_ id: String) -> Paint { all.first { $0.id == id } ?? all[0] }
}

/// What one key does instead of what its keyboard does.
struct Own: Codable, Equatable {
    /// "" the keyboard's own sound; an effect's name; "board:<id>"; "file:<name in the folder of sounds>".
    var sound = "", title = ""
    /// Half tones up or down, and 0 to 2 of its loudness.
    var pitch = 0.0, level = 1.0

    init(sound: String = "", title: String = "", pitch: Double = 0, level: Double = 1) { (self.sound, self.title, self.pitch, self.level) = (sound, title, pitch, level) }
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: CodingKeys.self)
        sound = (try? box.decode(String.self, forKey: .sound)) ?? ""
        title = (try? box.decode(String.self, forKey: .title)) ?? ""
        pitch = min(12, max(-12, Parts.share((try? box.decode(Double.self, forKey: .pitch)).map { $0 / 12 }, 0, from: -1) * 12))
        level = Parts.share((try? box.decode(Double.self, forKey: .level)).map { $0 / 2 }, 0.5) * 2
    }
    var isPlain: Bool { sound.isEmpty && pitch == 0 && level == 1 }
    var file: String? { sound.hasPrefix("file:") ? String(sound.dropFirst(5)) : nil }
    var board: String? { sound.hasPrefix("board:") ? String(sound.dropFirst(6)) : nil }
}

/// All that is remembered. The window gets a copy and gives it back changed.
struct State: Codable, Equatable {
    var board = Shelf.first, level = 0.6, silent = false
    var own: [Board] = [], keys: [String: Own] = [:], looks: [String: String] = [:]

    init() {}
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: CodingKeys.self)
        board = (try? box.decode(String.self, forKey: .board)) ?? Shelf.first
        level = Parts.share(try? box.decode(Double.self, forKey: .level), 0.6)
        silent = (try? box.decode(Bool.self, forKey: .silent)) ?? false
        own = ((try? box.decode([Lenient<Board>].self, forKey: .own)) ?? []).compactMap(\.value).filter(\.isOwn)
        keys = ((try? box.decode([String: Lenient<Own>].self, forKey: .keys)) ?? [:]).compactMapValues(\.value).filter { Int($0.key) != nil }
        looks = (try? box.decode([String: String].self, forKey: .looks)) ?? [:]
    }
    /// One that can't be read doesn't take the others with it.
    private struct Lenient<T: Decodable>: Decodable {
        let value: T?
        init(from decoder: Decoder) throws { value = try? T(from: decoder) }
    }

    var all: [Board] { own + Shelf.all }
    var now: Board { find(board) ?? Shelf.all[0] }
    func find(_ id: String) -> Board? { own.first { $0.id == id } ?? Shelf.ready(id) }
    var paint: Paint { paint(of: now) }
    func paint(of board: Board) -> Paint { Paint.named(looks[board.id] ?? board.look) }

    /// The next one on the shelf, round and round.
    mutating func next(by step: Int = 1) {
        let list = all
        guard let here = list.firstIndex(where: { $0.id == board }) else { return board = Shelf.first }
        board = list[((here + step) % list.count + list.count) % list.count].id
    }
    /// Changes the keyboard in use. One that came with the app stays as it is: a copy is changed, and is in use from then on.
    mutating func change(_ how: (inout Board) -> Void) {
        var board = now
        if !board.isOwn {
            how(&board)
            guard board != now else { return }
            let look = looks[board.id] ?? board.look
            board.id = Board.fresh()
            board.name = Self.free("My \(board.name)", own.map(\.name))
            board.look = look
            if board.parts != Shelf.ready(self.board)?.parts { board.about = "Built by you" }
            own.insert(board, at: 0)
            return self.board = board.id
        }
        how(&board)
        if let n = own.firstIndex(where: { $0.id == board.id }) { own[n] = board }
    }
    static func free(_ name: String, _ taken: [String]) -> String {
        let taken = Set((taken + Shelf.all.map(\.name)).map { $0.lowercased() })
        guard taken.contains(name.lowercased()) else { return name }
        return (2...).lazy.map { "\(name.prefix(39 - "\($0)".count)) \($0)" }.first { !taken.contains($0.lowercased()) }!
    }
    mutating func remove(_ id: String) {
        guard let n = own.firstIndex(where: { $0.id == id }) else { return }
        own.remove(at: n)
        looks[id] = nil
        for (key, one) in keys where one.board == id { keys[key]!.sound = ""; keys[key]!.title = ""; if keys[key]!.isPlain { keys[key] = nil } }
        if board == id { board = own.isEmpty ? Shelf.first : own[min(n, own.count - 1)].id }
    }

    /// What lies in the app's folder for it: the packs, and the sounds of single keys.
    var files: Set<String> {
        func plain(_ name: String) -> Bool { !name.isEmpty && !name.contains("/") && !name.hasPrefix(".") }
        return Set(own.compactMap(\.pack).filter(plain).map { "packs/\($0)" } + keys.values.compactMap(\.file).filter(plain).map { "sounds/\($0)" })
    }

    static func read(_ file: URL) -> State { (try? JSONDecoder().decode(State.self, from: Data(contentsOf: file))) ?? State() }
    func write(_ file: URL) throws { try JSONEncoder().encode(self).write(to: file, options: .atomic) }
}
