// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The presets: the four simple choices, all of HandBrake's, and the ones the user saved.

import Foundation

enum Aim: String, CaseIterable {
    case everywhere, small, best, send
    var title: String { ["everywhere": "Plays anywhere", "small": "Smallest", "best": "Best picture", "send": "To send"][rawValue]! }
    var words: String { ["everywhere": "Phones, TVs, any app", "small": "For newer devices", "best": "Big, takes longer", "send": "Fits a size"][rawValue]! }
    fileprivate func base(_ bright: Bool) -> String {
        switch self {
        case .everywhere, .send: return "Fast 1080p30"
        case .small: return "Fast 2160p60 4K HEVC"
        case .best: return bright ? "HQ 2160p60 4K HEVC Surround" : "HQ 1080p30 Surround"
        }
    }
}

@MainActor
final class Presets {
    struct Group { let title: String, names: [String] }
    private var known: [String: Recipe] = [:]
    private(set) var groups: [Group] = []
    private(set) var own: [Recipe] = []
    private var file: URL { Engine.home.appendingPathComponent("presets.json") }

    /// Asks the engine for its presets, once. `then` is also called when that is long done.
    func load(_ then: @escaping () -> Void) {
        if let data = try? Data(contentsOf: file) {
            own = Recipe.all(in: data)
            if own.isEmpty, (try? JSONSerialization.jsonObject(with: data)) == nil {               // (it can't be read: it is put aside, not written over)
                try? FileManager.default.moveItem(at: file, to: file.deletingLastPathComponent().appendingPathComponent("presets-\(Int(Date().timeIntervalSince1970)).json"))
            }
        }
        guard groups.isEmpty else { return then() }
        Presets.ask(["--preset-list"]) { [weak self] text in
            guard let self else { return }
            self.groups = Presets.read(text)
            then()
        }
    }

    /// What the engine lists: names of groups at the edge, presets four spaces in, their descriptions deeper.
    nonisolated static func read(_ text: String) -> [Group] {
        var out: [(String, [String])] = []
        for line in text.components(separatedBy: "\n") {
            if line.hasSuffix("/"), !line.hasPrefix(" "), !line.hasPrefix("[") { out.append((String(line.dropLast()), [])) }
            else if line.hasPrefix("    "), !line.hasPrefix("     "), !out.isEmpty { out[out.count - 1].1.append(line.trimmingCharacters(in: .whitespaces)) }
        }
        // (chips of other computers)
        let others = ["NVENC", "QSV", "VCN", " MF "]
        return out.map { group in Group(title: group.0, names: group.1.filter { name in !others.contains { name.contains($0) } }) }.filter { !$0.names.isEmpty }
    }

    func get(_ name: String, _ then: @escaping (Recipe?) -> Void) {
        if let one = known[name] { return then(one) }
        Presets.ask(["--preset-export", name, "-Z", name]) { [weak self] text in
            let one = text.firstIndex(of: "{").flatMap { Recipe.all(in: Data(text[$0...].utf8)).first }
            if let one { self?.known[name] = one }
            then(one)
        }
    }

    /// One of the simple choices, for this film.
    func get(_ look: Aim, _ film: Film, _ then: @escaping (Recipe?) -> Void) {
        get(look.base(film.bright)) { one in
            guard var one else { return then(nil) }
            // (old phones and TVs play no more than this; the others may be as big and smooth as the video, H.265 up to 4K)
            one.most = look == .everywhere ? (1920, 1080) : look == .small ? (3840, 2160) : (0, 0)
            one.rate = look == .everywhere ? "30" : ""
            one.steady = false
            (one.facts, one.marks, one.web) = (true, true, look != .best)
            if film.bright, look == .everywhere || look == .send { one.plain = true }
            if look == .send { one.speed = "medium" }
            then(one)
        }
    }

    // --- the user's
    func keep(_ recipe: Recipe, as name: String) {
        var new = recipe
        new.name = name
        own.removeAll { $0.name == name }
        own.append(new)
        save()
    }
    func forget(_ name: String) { own.removeAll { $0.name == name }; save() }
    /// -> how many were in the file, and how many of them are new
    func bring(_ data: Data) -> (found: Int, new: Int) {
        let all = Recipe.all(in: data).filter { !$0.name.isEmpty }, before = own.count
        for var one in all {
            let name = one.name
            var n = 2
            // (the user's own of that name stays, and the same file again brings nothing)
            while let old = own.first(where: { $0.name == one.name }), !(old == one) { (one.name, n) = ("\(name) \(n)", n + 1) }
            if !own.contains(where: { $0.name == one.name }) { own.append(one) }
        }
        if own.count > before { save() }
        return (all.count, own.count - before)
    }
    private func save() {
        let whole: [String: Any] = ["PresetList": own.map(\.json), "VersionMajor": 78, "VersionMinor": 0, "VersionMicro": 0]
        try? JSONSerialization.data(withJSONObject: whole, options: [.prettyPrinted, .sortedKeys]).write(to: file, options: .atomic)
    }

    /// A short question to the engine, on another thread.
    nonisolated static func ask(_ words: [String], _ then: @escaping @MainActor (String) -> Void) {
        let program = Engine.program
        DispatchQueue.global(qos: .userInitiated).async {
            let run = Process(), out = Pipe()
            run.executableURL = program
            run.arguments = words
            run.standardInput = FileHandle.nullDevice
            run.standardOutput = out
            run.standardError = words.first == "--preset-list" ? out : FileHandle.nullDevice      // (the list goes to the log)
            var said = Data()
            if (try? run.run()) != nil {
                said = out.fileHandleForReading.readDataToEndOfFile()
                run.waitUntilExit()
            }
            let text = String(decoding: said, as: UTF8.self)
            DispatchQueue.main.async { MainActor.assumeIsolated { then(text) } }
        }
    }
}
