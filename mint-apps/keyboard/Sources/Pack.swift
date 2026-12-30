// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Sound packs from a file, and single sounds. Packs made for Mechvibes (both of its formats) work as they are: a folder or .zip with a
// config.json, which says where in which file each key's sound is. Only the sounds and a list of our own are kept.

import AVFoundation

struct Trouble: Error { let words: String; init(_ words: String) { self.words = words } }

enum Pack {
    struct Sound { var downs: [Clip], ups: [Clip] }
    /// A piece of a file: from where and how long, in ms (0: to its end).
    struct Piece: Codable, Equatable { var file: String, from = 0.0, long = 0.0 }
    struct Entry: Codable, Equatable { var down: [Piece] = [], up: [Piece] = [] }
    /// Our own list, `pack.json`. "*" is for the keys that aren't named.
    struct List: Codable, Equatable { var name: String, author: String, keys: [String: Entry] }

    static let kinds: Set<String> = ["wav", "mp3", "ogg", "oga", "opus", "m4a", "aac", "aif", "aiff", "caf", "flac"]
    private static let most = 300_000_000                       // bytes of a pack when it is unpacked

    // --- playing them

    /// A piece of a sound file, `most` seconds at most.
    static func clip(_ file: AVAudioFile, _ piece: Piece, most: Double) -> Clip? {
        let rate = file.processingFormat.sampleRate, start = AVAudioFramePosition(min(1e8, max(0, piece.from)) / 1000 * rate)          // (a day at most: a pack can say anything)
        guard rate > 0, file.length > start else { return nil }
        let wanted = piece.long > 0 ? piece.long / 1000 : most, count = min(Double(file.length - start), min(wanted, most) * rate)
        guard count >= 1, let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: AVAudioFrameCount(count)) else { return nil }
        file.framePosition = start
        guard (try? file.read(into: buffer, frameCount: AVAudioFrameCount(count))) != nil, buffer.frameLength > 0, let data = buffer.floatChannelData else { return nil }
        func side(_ n: Int) -> [Float] {
            var wave = Array(UnsafeBufferPointer(start: data[n], count: Int(buffer.frameLength)))
            let fade = min(wave.count, Int(rate * 0.003))                           // (a piece that is cut out ends with a click without this)
            for n in 0..<fade { wave[wave.count - 1 - n] *= Float(n) / Float(fade) }
            return wave
        }
        return Clip(side(0), file.processingFormat.channelCount > 1 ? side(1) : nil, rate: rate)
    }
    static func sound(_ url: URL, most: Double) -> Clip? {
        guard let file = try? AVAudioFile(forReading: url) else { return nil }
        return clip(file, Piece(file: ""), most: most)
    }

    static func read(_ folder: URL) -> [Int: Sound]? {
        guard let list = try? JSONDecoder().decode(List.self, from: Data(contentsOf: folder.appendingPathComponent("pack.json"))) else { return nil }
        var files: [String: AVAudioFile] = [:], made: [String: Clip] = [:]
        func clips(_ pieces: [Piece]) -> [Clip] {
            pieces.prefix(8).compactMap { piece in
                let name = "\(piece.file)|\(piece.from)|\(piece.long)"
                if let clip = made[name] { return clip }
                if files[piece.file] == nil, let url = inside(folder, piece.file) { files[piece.file] = try? AVAudioFile(forReading: url) }
                guard let file = files[piece.file], let clip = clip(file, piece, most: 2.5) else { return nil }
                made[name] = clip
                return clip
            }
        }
        var out: [Int: Sound] = [:]
        for (key, entry) in list.keys {
            let sound = Sound(downs: clips(entry.down), ups: clips(entry.up))
            guard !sound.downs.isEmpty else { continue }
            if let code = Int(key) { out[code] = sound }
        }
        if let rest = list.keys["*"] {
            let sound = Sound(downs: clips(rest.down), ups: clips(rest.up))
            if !sound.downs.isEmpty { for code in 0...126 where out[code] == nil { out[code] = sound } }
        }
        return out.isEmpty ? nil : out
    }

    /// A file of the pack; nil for anything that lies outside of it.
    static func inside(_ folder: URL, _ name: String) -> URL? {
        guard !name.isEmpty, !name.hasPrefix("/") else { return nil }
        let base = folder.resolvingSymlinksInPath().standardizedFileURL.path, url = folder.appendingPathComponent(name).resolvingSymlinksInPath().standardizedFileURL
        guard url.path.hasPrefix(base + "/"), kinds.contains(url.pathExtension.lowercased()), (try? url.resourceValues(forKeys: [.isRegularFileKey]))?.isRegularFile == true else { return nil }
        return url
    }

    // --- taking one in

    /// From a .zip or a folder into a folder of its own in `packs`. -> the keyboard for the shelf.
    static func take(_ url: URL, into packs: URL) throws -> Board {
        let files = FileManager.default
        var isFolder: ObjCBool = false
        guard files.fileExists(atPath: url.path, isDirectory: &isFolder) else { throw Trouble("That file isn't there any more.") }
        let place = files.temporaryDirectory.appendingPathComponent("pack-" + UUID().uuidString)
        defer { try? files.removeItem(at: place) }
        var from = url
        if !isFolder.boolValue {
            guard url.pathExtension.lowercased() == "zip" else { throw Trouble("A sound pack is a .zip or a folder. For one sound, click a key and choose “Your own sound”.") }
            guard let size = unpacked(url), size < most else { throw Trouble("This .zip can't be read, or it is too big for a sound pack.") }
            try files.createDirectory(at: place, withIntermediateDirectories: true)
            guard run("/usr/bin/ditto", ["-x", "-k", url.path, place.path]) != nil else { throw Trouble("This .zip can't be unpacked.") }
            from = place
        }
        guard let config = config(in: from) else { throw Trouble("There is no config.json in it, so it isn't a sound pack for keyboards.") }
        guard let list = list(try Data(contentsOf: config)) else { throw Trouble("Its config.json names no key.") }
        return try keep(list, from: config.deletingLastPathComponent(), into: packs)
    }

    private static func keep(_ list: List, from folder: URL, into packs: URL) throws -> Board {
        let files = FileManager.default, name = UUID().uuidString.prefix(8).lowercased(), into = packs.appendingPathComponent(String(name))
        try files.createDirectory(at: into, withIntermediateDirectories: true)
        var renamed: [String: String] = [:], refused: Set<String> = [], bytes = 0
        func piece(_ piece: Piece) -> Piece? {
            if renamed[piece.file] == nil, !refused.contains(piece.file) {
                guard let url = inside(folder, piece.file), let size = (try? url.resourceValues(forKeys: [.fileSizeKey]))?.fileSize, bytes + size < most, (try? AVAudioFile(forReading: url)) != nil,
                      case let new = "\(renamed.count + 1).\(url.pathExtension.lowercased())", (try? files.copyItem(at: url, to: into.appendingPathComponent(new))) != nil else { refused.insert(piece.file); return nil }
                bytes += size
                renamed[piece.file] = new
            }
            return renamed[piece.file].map { Piece(file: $0, from: piece.from, long: piece.long) }
        }
        var kept = list
        kept.keys = list.keys.mapValues { Entry(down: $0.down.compactMap(piece), up: $0.up.compactMap(piece)) }.filter { !$0.value.down.isEmpty }
        do {
            guard !kept.keys.isEmpty else {
                let ogg = refused.contains { $0.lowercased().hasSuffix("ogg") }
                throw Trouble(ogg ? "Its sounds are .ogg files that this macOS can't play. A newer macOS can." : "None of its sounds can be played.")
            }
            try JSONEncoder().encode(kept).write(to: into.appendingPathComponent("pack.json"))
            guard read(into) != nil else { throw Trouble("None of its sounds can be played.") }
        } catch { try? files.removeItem(at: into); throw error }
        return Board(Board.fresh(), String(kept.name.prefix(40)), kept.author.isEmpty ? "A sound pack" : "By \(kept.author.prefix(40))", "night", pack: String(name), room: 0)
    }

    private static func config(in folder: URL) -> URL? {
        let files = FileManager.default
        func here(_ url: URL) -> URL? {
            let file = url.appendingPathComponent("config.json")
            return (try? file.resourceValues(forKeys: [.isRegularFileKey]))?.isRegularFile == true ? file : nil
        }
        if let file = here(folder) { return file }
        let inner = ((try? files.contentsOfDirectory(at: folder, includingPropertiesForKeys: [.isDirectoryKey], options: .skipsHiddenFiles)) ?? []).filter { $0.lastPathComponent != "__MACOSX" }
        return inner.sorted { $0.path < $1.path }.lazy.compactMap(here).first
    }
    private static func unpacked(_ zip: URL) -> Int? {
        guard let said = run("/usr/bin/zipinfo", ["-t", zip.path]), let match = said.range(of: #"(\d+) bytes uncompressed"#, options: .regularExpression) else { return nil }
        return Int(said[match].prefix { $0.isNumber })
    }
    private static func run(_ program: String, _ words: [String]) -> String? {
        let job = Process(), out = Pipe()
        (job.executableURL, job.arguments, job.standardOutput, job.standardError, job.standardInput) = (URL(fileURLWithPath: program), words, out, FileHandle.nullDevice, FileHandle.nullDevice)
        guard (try? job.run()) != nil else { return nil }
        let data = out.fileHandleForReading.readDataToEndOfFile()
        job.waitUntilExit()
        return job.terminationStatus == 0 ? String(decoding: data, as: UTF8.self) : nil
    }

    // --- Mechvibes' config.json

    static func list(_ data: Data) -> List? {
        guard let said = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        var list = List(name: (said["name"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? "", author: said["author"] as? String ?? "", keys: [:])
        if list.name.isEmpty { list.name = "Sound pack" }
        if let keys = said["definitions"] as? [String: Any] {                       // the newer one: names, and [from, to]
            let all = said["audio_file"] as? String ?? ""
            for (name, value) in keys {
                guard let code = names[name], let value = value as? [String: Any] else { continue }
                let file = value["audio_file"] as? String ?? all, times = (value["timing"] as? [[Any]] ?? []).map { $0.compactMap(number) }.filter { $0.count == 2 && $0[1] > $0[0] }
                guard !file.isEmpty else { continue }
                let pieces = times.map { Piece(file: file, from: $0[0], long: $0[1] - $0[0]) }
                list.keys["\(code)"] = Entry(down: [pieces.first ?? Piece(file: file)], up: pieces.count > 1 ? [pieces[1]] : [])
            }
        } else if let keys = said["defines"] as? [String: Any] {                    // the first one: scan codes, and [from, how long] or a file
            let all = said["sound"] as? String ?? "", single = (said["key_define_type"] as? String ?? "single") == "single"
            for (name, value) in keys {
                let isUp = name.hasSuffix("-up"), number_ = Int(isUp ? String(name.dropLast(3)) : name)
                guard let scan = number_, let code = scans[scan] else { continue }
                var pieces: [Piece] = []
                if let times = value as? [Any], case let two = times.compactMap(number), two.count == 2, two[1] > 0, single, !all.isEmpty { pieces = [Piece(file: all, from: two[0], long: two[1])] }
                else if let file = value as? String { pieces = several(file) }
                guard !pieces.isEmpty else { continue }
                if isUp { list.keys["\(code)", default: Entry()].up = pieces } else { list.keys["\(code)", default: Entry()].down = pieces }
            }
            if !single, !all.isEmpty { list.keys["*"] = Entry(down: several(all), up: several(said["soundup"] as? String ?? "")) }
        }
        return list.keys.isEmpty ? nil : list
    }
    private static func number(_ value: Any) -> Double? { (value as? NSNumber)?.doubleValue }
    /// "press_{0-4}.mp3" is five files.
    private static func several(_ file: String) -> [Piece] {
        guard !file.isEmpty else { return [] }
        guard let range = file.range(of: #"\{\d+-\d+\}"#, options: .regularExpression) else { return [Piece(file: file)] }
        let ends = file[range].dropFirst().dropLast().split(separator: "-").compactMap { Int($0) }
        guard ends.count == 2, ends[0] <= ends[1], ends[1] - ends[0] < 32 else { return [] }
        return (ends[0]...ends[1]).map { Piece(file: file.replacingCharacters(in: range, with: "\($0)")) }
    }

    /// The numbers PC keyboards send -> the Mac's.
    private static let scans: [Int: Int] = {
        var out: [Int: Int] = [1: 53, 12: 27, 13: 24, 14: 51, 15: 48, 26: 33, 27: 30, 28: 36, 29: 59, 39: 41, 40: 39, 41: 50, 42: 56, 43: 42, 51: 43, 52: 47, 53: 44, 54: 60, 55: 67, 56: 58, 57: 49, 58: 57,
                               87: 103, 88: 111, 69: 71, 71: 89, 72: 91, 73: 92, 74: 78, 75: 86, 76: 87, 77: 88, 78: 69, 79: 83, 80: 84, 81: 85, 82: 82, 83: 65, 86: 10,
                               3612: 76, 3613: 62, 3637: 75, 3640: 61, 3655: 115, 3657: 116, 3663: 119, 3665: 121, 3666: 114, 3667: 117, 3675: 55, 3676: 54, 57416: 126, 57419: 123, 57421: 124, 57424: 125]
        for (n, code) in [18, 19, 20, 21, 23, 22, 26, 28, 25, 29].enumerated() { out[2 + n] = code }
        for (n, code) in [12, 13, 14, 15, 17, 16, 32, 34, 31, 35].enumerated() { out[16 + n] = code }
        for (n, code) in [0, 1, 2, 3, 5, 4, 38, 40, 37].enumerated() { out[30 + n] = code }
        for (n, code) in [6, 7, 8, 9, 11, 45, 46].enumerated() { out[44 + n] = code }
        for (n, code) in Keys.functions.prefix(10).enumerated() { out[59 + n] = code }
        return out
    }()
    private static let names: [String: Int] = {
        var out: [String: Int] = ["Escape": 53, "Backquote": 50, "Minus": 27, "Equal": 24, "Backspace": 51, "Tab": 48, "BracketLeft": 33, "BracketRight": 30, "Backslash": 42, "CapsLock": 57, "Semicolon": 41,
                                  "Quote": 39, "Enter": 36, "ShiftLeft": 56, "ShiftRight": 60, "Comma": 43, "Period": 47, "Slash": 44, "ControlLeft": 59, "ControlRight": 62, "AltLeft": 58, "AltRight": 61,
                                  "MetaLeft": 55, "MetaRight": 54, "Space": 49, "ArrowUp": 126, "ArrowDown": 125, "ArrowLeft": 123, "ArrowRight": 124, "Delete": 117, "Insert": 114, "Home": 115, "End": 119,
                                  "PageUp": 116, "PageDown": 121, "IntlBackslash": 10, "NumLock": 71, "NumpadDivide": 75, "NumpadMultiply": 67, "NumpadSubtract": 78, "NumpadAdd": 69, "NumpadEnter": 76, "NumpadDecimal": 65]
        for (letter, code) in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", [0, 11, 8, 2, 14, 3, 5, 4, 34, 38, 40, 37, 46, 45, 31, 35, 12, 15, 1, 17, 32, 9, 13, 7, 16, 6]) { out["Key\(letter)"] = code }
        for (n, code) in [29, 18, 19, 20, 21, 23, 22, 26, 28, 25].enumerated() { out["Digit\(n)"] = code }
        for (n, code) in [82, 83, 84, 85, 86, 87, 88, 89, 91, 92].enumerated() { out["Numpad\(n)"] = code }
        for (n, code) in Keys.functions.enumerated() { out["F\(n + 1)"] = code }
        return out
    }()
}
