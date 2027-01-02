// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What the user wants, kept in a file; what the window shows of it; and whom a shortcut or a sentence means. Nothing here touches the sound.

import Foundation

/// What the user wants for one app.
struct Want: Equatable {
    var level = 1.0, muted = false, output = ""              // output: a device's uid ("" = the one everything plays on)
    var kept = false                                         // it stays in the list, also when it is quiet
    var gain: Float { muted ? 0 : Loudness.gain(level) }
    var isUsual: Bool { !muted && level == 1 && output.isEmpty }
    /// Nothing to remember.
    var isNothing: Bool { isUsual && !kept }
}

extension Want: Codable {
    enum CodingKeys: String, CodingKey { case level, muted, output, kept }
    init(from decoder: Decoder) throws {                     // (a part that is missing or strange is as usual)
        let all = try decoder.container(keyedBy: CodingKeys.self)
        let level = (try? all.decode(Double.self, forKey: .level)) ?? 1
        self.init(level: level.isFinite ? min(max(level, 0), Loudness.most) : 1, muted: (try? all.decode(Bool.self, forKey: .muted)) ?? false,
                  output: (try? all.decode(String.self, forKey: .output)) ?? "", kept: (try? all.decode(Bool.self, forKey: .kept)) ?? false)
    }

    /// One press of a key: to the next tenth. It is heard again if it was silent, as with the Mac's own keys.
    func stepped(_ up: Bool) -> Want {
        var new = self
        let tenths = (level * 10).rounded(up ? .down : .up) + (up ? 1 : -1)
        new.level = min(max(tenths / 10, 0), Loudness.most)
        new.muted = false
        return new
    }
    var percent: Int { Int((level * 100).rounded()) }
}

/// Mint's own voice. Mint changes it itself, where it speaks: played again by Mint Sound, macOS's echo cancelling wouldn't know it, and Mint would hear
/// itself. It is in the list from the start; whoever takes it out has `kept` false in the file. Silent is Mint's own "Spoken replies" switched off: that is
/// a choice about Mint, so "everything back to 100 %" leaves it as it is.
enum Own {
    static let key = "mint"
    static func name(_ mint: String) -> String { mint + "\u{2019}s voice" }
    /// What the row says when Mint tells how loud it speaks now.
    static func heard(_ voice: Voice?, _ want: Want) -> Want {
        voice.map { Want(level: $0.level, muted: $0.silent, kept: want.kept) } ?? want
    }
}

extension Want {
    /// Would "everything back to 100 %" change it?
    func isChanged(_ key: String) -> Bool { key == Own.key ? kept && level != 1 : muted || level != 1 }
    /// At 100 % again. What it plays on is another matter: music on the headphones doesn't jump to the speakers.
    var loudAsUsual: Want { Want(output: output, kept: kept) }
}

enum Saved {
    /// One entry that is no volume doesn't cost the others.
    private struct Part: Decodable {
        let want: Want?
        init(from decoder: Decoder) throws { want = try? Want(from: decoder) }
    }
    static func read(_ file: URL) -> [String: Want] {
        guard let data = try? Data(contentsOf: file), let all = try? JSONDecoder().decode([String: Part].self, from: data) else { return [:] }
        return all.compactMapValues(\.want).filter { !$0.value.isNothing || $0.key == Own.key }
    }
    static func write(_ wants: [String: Want], to file: URL) throws {
        let coder = JSONEncoder()
        coder.outputFormatting = [.sortedKeys, .prettyPrinted]
        try coder.encode(wants.filter { !$0.value.isNothing || $0.key == Own.key }).write(to: file, options: .atomic)
    }
}

/// One app in the window.
struct Line: Equatable {
    let key: String, name: String, pid: Int32
    var want = Want(), plays = false, isCall = false, failed = false, calmed = false, output = ""         // output: the name of a device of its own
    var browser = "", blind = false                          // a website: what it plays in now; no browser may be asked for its tabs
    var isSite: Bool { Sites.isSite(key) }
    var isOwn: Bool { key == Own.key }
    var runs: Bool { pid != 0 || isSite || isOwn }
}

enum Lines {
    /// How long an app that went quiet stays in the list: the video that was just paused.
    static let stays = 300.0

    /// `shown`: the keys in the window now, in their order. They stay where they are as long as it is open, so that nothing jumps under the pointer.
    /// `own`: what Mint's voice is called, "" while it has none. Always the first row, unless it was taken out.
    /// None of the browsers that could play it may be asked.
    static func isBlind(_ picture: Picture) -> Bool {
        let there = picture.players.filter { Browsers.known[$0.key] != nil }
        return !picture.blind.isEmpty && there.allSatisfy { picture.blind.contains($0.key) }
    }
    static func make(_ picture: Picture, _ wants: [String: Want], heard: [String: Double], shown: [String], now: Double, calm: Bool, own: String = "",
                     name: (String) -> String? = { _ in nil }) -> [Line] {
        var found: [String: Line] = [:]
        for player in picture.players where picture.sites[player.key] == nil {       // (its one sound is the website's now)
            let want = wants[player.key] ?? Want(), lately = heard[player.key].map { now - $0 < stays } ?? false
            guard player.plays || !player.isMacsCall && (lately || !want.isNothing || shown.contains(player.key)) else { continue }
            var line = Line(key: player.key, name: player.name, pid: player.pid, want: want, plays: player.plays, isCall: player.isMacsCall)
            line.failed = picture.failed.contains(player.key)
            line.calmed = calm && !picture.inCall.isEmpty && !picture.inCall.contains(player.key) && !player.isMacsCall
            if !want.output.isEmpty { line.output = picture.devices.first { $0.uid == want.output }?.name ?? "" }
            found[player.key] = line
        }
        for (key, want) in wants where found[key] == nil && key != Own.key && (want.kept || Sites.isSite(key)) {
            if Sites.isSite(key) {
                var line = Line(key: key, name: Sites.named(key).name, pid: 0, want: want)
                if let player = picture.players.first(where: { picture.sites[$0.key] == key }) {
                    (line.browser, line.plays, line.failed) = (player.name, player.plays, picture.failed.contains(player.key))
                    line.calmed = calm && !picture.inCall.isEmpty && !picture.inCall.contains(player.key)
                }
                if !want.output.isEmpty { line.output = picture.devices.first { $0.uid == want.output }?.name ?? "" }
                line.blind = line.browser.isEmpty && isBlind(picture)
                found[key] = line
            } else if !picture.players.contains(where: { $0.key == key }), let name = name(key) {
                found[key] = Line(key: key, name: name, pid: 0, want: want)
            }
        }
        let old = shown.compactMap { found.removeValue(forKey: $0) }
        let new = found.values.sorted { one, two in
            one.plays != two.plays ? one.plays : one.name.localizedCaseInsensitiveCompare(two.name) == .orderedAscending
        }
        let mints = wants[Own.key] ?? Want(kept: true)
        guard !own.isEmpty, mints.kept else { return old + new }
        return [Line(key: Own.key, name: own, pid: 0, want: mints)] + old + new
    }
}

enum Meant {
    /// Whom a key means: the app in front if it can be heard, else the one that plays, else the one that played last.
    static func app(_ players: [Player], front: String?, heard: [String: Double]) -> Player? {
        let all = players.filter { !$0.isMacsCall }
        if let front, let there = all.first(where: { $0.key == front }), there.plays || heard[front] != nil { return there }
        func latest(_ some: [Player]) -> Player? { some.max { (heard[$0.key] ?? 0, $1.key) < (heard[$1.key] ?? 0, $0.key) } }
        return latest(all.filter(\.plays)) ?? latest(all.filter { heard[$0.key] != nil })
    }

    enum Order: Equatable { case to(Double), by(Double), quieter, louder, mute, unmute, normal }

    /// "Spotify to 30 percent", "mute Chrome", "zoom louder" -> the app's name as it was said, and what to do with it. nil: no telling.
    static func order(_ words: String) -> (name: String, order: Order)? {
        let plain = words.lowercased().replacingOccurrences(of: "%", with: " % ")
        var rest: [String] = [], order: Order?, number: Double?, step = false, before = ""
        for word in plain.split(whereSeparator: { $0.isWhitespace || ",;:“”\"".contains($0) }).map(String.init) {
            defer { before = word }
            if let new = Double(word), new.isFinite, new >= 0 {
                (number, step) = (min(new / 100, Loudness.most), before == "by" || before != "to" && before != "at" && (order == .quieter || order == .louder))
                continue
            }
            if let known = orders[word], order == nil { order = known; continue }
            if !fill.contains(word) { rest.append(word) }
        }
        if let number {
            if step, order != .quieter, order != .louder { return nil }           // ("by 10": up or down?)
            order = step ? .by(order == .louder ? number : -number) : .to(number)
        }
        guard let order, !rest.isEmpty else { return nil }
        return (rest.joined(separator: " "), order)
    }
    private static let orders: [String: Order] = [
        "quieter": .quieter, "down": .quieter, "softer": .quieter, "lower": .quieter, "louder": .louder, "up": .louder, "mute": .mute, "silent": .mute,
        "silence": .mute, "unmute": .unmute, "normal": .normal, "reset": .normal, "usual": .normal, "raise": .louder, "increase": .louder, "reduce": .quieter, "decrease": .quieter, "half": .to(0.5), "full": .to(1), "max": .to(Loudness.most)]
    private static let fill: Set<String> = ["to", "at", "by", "the", "volume", "of", "set", "make", "turn", "percent", "%", "app", "sound", "please", "a", "bit", "s", "back"]

    enum Whole: Equatable { case to(Double), by(Double), more, less, usual, notOurs }

    /// "boost 200", "the Mac to 300 percent", "boost off": about the whole Mac and no app. nil: it is about something else. `usual`: as strong as in the
    /// settings. `notOurs`: the Mac's own volume, up to 100 %, which Mint changes itself.
    static func whole(_ words: String) -> Whole? {
        let plain = words.lowercased().replacingOccurrences(of: "%", with: " % ").replacingOccurrences(of: "\u{2019}", with: "'")
        let said = plain.split(whereSeparator: { $0.isWhitespace || ",;:“”\"".contains($0) }).map(String.init), boost = said.contains("boost")
        guard boost || said.contains(where: macs.contains) else { return nil }
        var number: Double?, percent = false, by = false, off = false, most = false, way = 0, before = ""
        for word in said {
            defer { before = word }
            let times = word.hasSuffix("x") && word.count > 1
            if let new = Double(times ? String(word.dropLast()) : word), new.isFinite, new >= 0 { (number, by, percent) = (times ? new * 100 : new, before == "by", times); continue }
            if ["%", "percent"].contains(word) { percent = true; continue }
            if offs.contains(word) { off = true; continue }
            if let side = ways[word] { way = side; continue }
            if ["max", "maximum", "most", "full"].contains(word) { most = true; continue }
            if let known = ["double": 200.0, "twice": 200, "triple": 300][word] { (number, percent) = (known, true); continue }
            if word != "boost", !macs.contains(word), !fill.contains(word), !fillWhole.contains(word) { return nil }               // (an app's name)
        }
        if boost, off { return .to(1) }
        if let number {
            let part = boost && !percent && number <= Boost.most ? number : number / 100          // ("boost 2" is twice as loud)
            if boost, by, part == number / 100 { return .by(way < 0 ? -part : part) }
            return boost || !by && part > 1 ? .to(Boost.fit(part)) : .notOurs
        }
        return !boost ? .notOurs : most ? .to(Boost.most) : way > 0 ? .more : way < 0 ? .less : .usual
    }
    private static let macs: Set = ["mac", "mac's", "macs", "macbook", "computer", "system"]
    private static let offs: Set = ["off", "no", "stop", "end", "normal", "usual", "reset", "without", "disable", "cancel", "remove", "quit"]
    private static let ways = ["more": 1, "up": 1, "louder": 1, "raise": 1, "increase": 1, "stronger": 1, "higher": 1,
                               "down": -1, "quieter": -1, "lower": -1, "less": -1, "reduce": -1, "decrease": -1, "softer": -1, "weaker": -1]
    private static let fillWhole: Set = ["on", "my", "whole", "entire", "lot", "much", "and", "it", "switch", "enable", "start", "times", "x", "than", "with", "an", "extra"]

    /// The app that is called so: exactly, else the only one whose name has these words (or the other way round: "google chrome browser").
    static func named(_ name: String, _ players: [Player], exactly: Bool = false) -> Player? {
        func plain(_ text: String) -> String { text.lowercased().filter { $0.isLetter || $0.isNumber } }
        let wanted = plain(name), all = players.filter { !$0.isMacsCall && $0.key != Whose.faceTime && !plain($0.name).isEmpty }      // (FaceTime's calls are macOS's: no volume of their own)
        guard !wanted.isEmpty else { return nil }
        if let same = all.first(where: { plain($0.name) == wanted }) { return same }
        guard !exactly else { return nil }
        let near = all.filter { plain($0.name).contains(wanted) || wanted.contains(plain($0.name)) }
        return near.count == 1 ? near[0] : near.filter(\.plays).count == 1 ? near.first(where: \.plays) : nil
    }

    /// Whom a sentence means: one that can be heard now; else an app on this Mac called exactly so ("Slack" is the app, though it is closed, and not the
    /// website that was added); else one that is known or on this Mac and nearly called so; else a website by its own name or address, or with "web" in the words.
    static func whom(_ name: String, known: [Player], here: () -> [Player]) -> Player? {
        if let one = named(name, known, exactly: true) { return one }
        let words = name.lowercased().split(separator: " ").map(String.init), web = words.contains { $0 == "web" || $0 == "website" }
        let sites = Sites.known.map { Player(key: $0.key, name: $0.name, pid: 0) }
        if web, let one = named(words.filter { $0 != "web" && $0 != "website" }.joined(separator: " "), sites) { return one }
        if let one = named(name, known.filter(\.plays)) { return one }
        let apps = here()
        if let one = named(name, apps, exactly: true) ?? named(name, known) ?? named(name, apps) { return one }
        if let key = Sites.key(typed: name) { return Player(key: key, name: Sites.named(key).name, pid: 0) }
        return named(name, sites.filter { !$0.name.hasSuffix("on the web") })
    }

    static func apply(_ order: Order, to want: Want) -> Want {
        var new = want
        switch order {
        case .to(let level): (new.level, new.muted) = (level, false)
        case .quieter: new = want.stepped(false).stepped(false)          // (a word asks for more than a press of a key)
        case .louder: new = want.stepped(true).stepped(true)
        case .mute: new.muted = true
        case .unmute: new.muted = false
        case .normal: new = want.loudAsUsual
        case .by(let step): (new.level, new.muted) = (min(max(((want.level + step) * 100).rounded() / 100, 0), Loudness.most), false)
        }
        return new
    }
}
