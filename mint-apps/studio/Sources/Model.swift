// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What a project is. Everything that happens at some moment (a zoom, a word, a mark) is kept in the time of the footage it belongs to,
// never in the time of the timeline: cutting, moving and speeding up clips can't put it in the wrong place.

import Foundation

/// A file beside the main one, recorded at the same time.
struct Side: Codable, Equatable {
    var file = ""
    var late = 0.0                  // s; it began this much after the footage
    var length = 0.0
}

/// Footage: a recording of the screen, a video, a picture or a sound.
struct Source: Codable, Equatable, Identifiable {
    var id = UUID().uuidString
    var kind = "video"              // screen | video | image | sound
    var name = ""
    var file = ""                   // in the project's folder, or a path from /
    var mark: Data?                 // finds a file of the user's again after it was moved
    var length = 0.0
    var wide = 0.0, high = 0.0      // pixels, the right way up
    var turn = [1.0, 0, 0, 1, 0, 0] // how it must be turned for that
    var rate = 60.0
    var sounds = false              // it has sound of its own
    var mic: Side?, system: Side?, camera: Side?
    var pointer: String?            // where the pointer was
    var points = 0.0                // how wide what was recorded is on the screen, in points
    var crop = [0.0, 0, 1, 1]       // x, y, w, h: the part that is used, from the top left, after turning
    var mirror = false
    var turned = 0                  // quarter turns to the right

    var isPicture: Bool { kind == "image" }
    var seen: Bool { kind != "sound" }
}

/// A piece of footage on the timeline.
struct Clip: Codable, Equatable, Identifiable {
    var id = UUID().uuidString
    var source = ""
    var from = 0.0, to = 0.0        // in the footage
    var speed = 1.0
    var loud = 1.0                  // 0: silent
    var long: Double { max(0, to - from) / max(speed, 0.01) }
    var isHurried: Bool { loud == 0 && speed > 1 }
}

struct Zoom: Codable, Equatable, Identifiable {
    var id = UUID().uuidString
    var source = ""
    var from = 0.0, to = 0.0
    var scale = 1.8
    var follow = true               // goes with the pointer
    var x = 0.5, y = 0.5            // where to, if it doesn't
    var auto = false
}

/// Something put on the picture.
struct Mark: Codable, Equatable, Identifiable {
    var id = UUID().uuidString
    var source = ""
    var kind = "text"               // text | arrow | box | light | hide | image
    var from = 0.0, to = 0.0
    var x = 0.5, y = 0.5, w = 0.3, h = 0.2      // parts of the picture (text, image: of the frame); x and y: its middle. An arrow goes from the middle minus half to plus half
    var text = "Your text"
    var color = "#FFFFFF"
    var size = 1.0
    var style = "plain"             // text: plain | card | big.  hide: blur | blocks | fill
    var file = ""
    /// It stays where it is on the picture when that is zoomed.
    var sticks: Bool { kind != "text" && kind != "image" }
}

struct Word: Codable, Equatable {
    var from = 0.0, to = 0.0
    var text = ""
}

/// The frame around the picture.
struct Frame: Codable, Equatable {
    var shape = "auto"              // auto | 16:9 | 9:16 | 1:1 | 4:5 | 4:3 | 21:9
    var fill = false                // the picture covers the frame, and what matters stays in view
    var back = "none"               // none | clear | blur | color:#RRGGBB | wash:<name> | file:<name>
    var space = 0.0                 // around the picture, part of the shorter side
    var corner = 0.0                // 0…1
    var shadow = 0.5
}

struct Hand: Codable, Equatable {
    var show = true
    var size = 1.6
    var smooth = 0.6                // 0: as it was
    var click = "ring"              // ring | press | none
    var rests = true                // goes when it isn't used
    var keys = true                 // shows shortcuts
}

struct Bubble: Codable, Equatable {
    var show = true
    var form = "round"              // round | soft | wide
    var size = 0.24                 // of the shorter side
    var x = 0.88, y = 0.84          // its middle
    var mirror = true
    var cut = false                 // without what is behind the person
    var shy = true                  // smaller during a zoom
}

struct Lines: Codable, Equatable {
    var show = false
    var style = "card"              // card | bold | plain
    var size = 1.0
    var y = 0.88
    var lit = true                  // the word being said
    var color = "#3DDBA8"
    var upper = false
}

struct Sound: Codable, Equatable {
    var clean = false               // without noise
    var even = false                // as loud as other videos
    var voice = 1.0, system = 0.8
    var music = ""                  // a file
    var loud = 0.18
    var duck = true
}

struct Cutout: Codable, Equatable {
    var what = "none"               // none | person | thing | green
    var fine = false
    var key = "#00FF00"             // green: the colour that goes
    var near = 0.3
}

struct Tone: Codable, Equatable {
    var light = 0.0, contrast = 0.0, color = 0.0, warm = 0.0, sharp = 0.0       // -1…1 (sharp 0…1)
    var isPlain: Bool { self == Tone() }
}

struct Project: Codable, Equatable {
    static let newest = 1
    var version = Project.newest
    var name = "Untitled"
    var made = Date(timeIntervalSince1970: 0)
    var sources: [Source] = []
    var clips: [Clip] = []
    var zooms: [Zoom] = []
    var marks: [Mark] = []
    var words: [String: [Word]] = [:]           // by footage
    var frame = Frame(), hand = Hand(), bubble = Bubble(), lines = Lines(), sound = Sound(), cutout = Cutout(), tone = Tone()
    var pace = "calm"                           // how zooms move: slow | calm | quick

    func source(_ id: String) -> Source? { sources.first { $0.id == id } }
    var long: Double { clips.reduce(0) { $0 + $1.long } }
    var isPicture: Bool { !clips.isEmpty && clips.count == 1 && source(clips[0].source)?.isPicture == true }
    var isSound: Bool { !clips.isEmpty && clips.allSatisfy { source($0.source)?.kind == "sound" } }
    var hasPointer: Bool { sources.contains { $0.pointer != nil } }
    var hasCamera: Bool { sources.contains { $0.camera != nil } }
}

enum Paper {
    /// A project from its file. What an older version didn't know yet gets its usual value.
    static func read(_ data: Data) throws -> Project {
        guard let found = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw Trouble("This isn't a project.") }
        if (found["version"] as? Int ?? 1) > Project.newest { throw Trouble("This was made with a newer Mint Studio.") }
        let whole = filled(found, from: plain(Project()), lists: ["sources": plain(Source()), "clips": plain(Clip()), "zooms": plain(Zoom()), "marks": plain(Mark())])
        return try JSONDecoder().decode(Project.self, from: JSONSerialization.data(withJSONObject: whole))
    }

    static func write(_ project: Project) throws -> Data {
        let coder = JSONEncoder()
        coder.outputFormatting = [.sortedKeys]
        return try coder.encode(project)
    }

    private static func plain<T: Encodable>(_ value: T) -> [String: Any] {
        (try? JSONEncoder().encode(value)).flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
    }

    private static func filled(_ found: [String: Any], from usual: [String: Any], lists: [String: [String: Any]] = [:]) -> [String: Any] {
        var out = usual
        for (key, value) in found {
            if let inner = value as? [String: Any], let base = usual[key] as? [String: Any], !base.isEmpty { out[key] = filled(inner, from: base) }
            else if let rows = value as? [[String: Any]], let base = lists[key] { out[key] = rows.map { filled($0, from: base) } }
            else { out[key] = value }
        }
        return out
    }
}

/// Something went wrong, in words for the user.
struct Trouble: Error, LocalizedError {
    let words: String
    init(_ words: String) { self.words = words }
    var errorDescription: String? { words }
}
