// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// All the sounds of the keyboard that is in use, made once and kept in memory: which one plays for a key, how high and how loud.

import Foundation

/// Sounds before they are finished: groups of a few that are alike, and which group a key takes.
struct Sounds {
    struct Group {
        var downs: [Strip], ups: [Strip]
        init(_ downs: [Strip], _ ups: [Strip] = []) { (self.downs, self.ups) = (downs, ups) }
    }
    struct Pick {
        var group: Int, step: Double, gain: Float
        init(_ group: Int, _ step: Double = 1, _ gain: Float = 1) { (self.group, self.step, self.gain) = (group, step, gain) }
    }
    var groups: [Group], main = 0, loud = 1.0, whose: (Int) -> Pick
    init(groups: [Group], main: Int = 0, loud: Double = 1, whose: @escaping (Int) -> Pick) { (self.groups, self.main, self.loud, self.whose) = (groups, main, loud, whose) }

    /// A built keyboard: seven presses and four releases of a letter key, a few of each bigger one.
    init(_ parts: Parts, tone: Double) {
        let voice = Knock(parts, tone: tone)
        var dice = Dice(41)
        self.init(groups: Kind.allCases.map { kind in
            Group((0..<(kind == .letter ? 7 : 3)).map { _ in voice.strip(kind, up: false, &dice) }, (0..<(kind == .letter ? 4 : 2)).map { _ in voice.strip(kind, up: true, &dice) })
        }, loud: voice.loud) { code in
            let kind = Keys.kind(code)
            // every key has its own place in the case, so its own height; the rows further back are a little brighter
            return Pick(kind.rawValue, 1 + Dice.fixed(code) * 0.045 + (3 - Keys.place(code).y) * 0.008, Float(kind.loud * (1 + Dice.fixed(code &+ 500) * 0.08)))
        }
    }
}

final class Bank {
    struct Play { let clip: Clip, step: Double, gain: Float, pan: Float }
    private struct Group { var downs: [Clip], ups: [Clip] }
    private struct Single { var downs: [Clip], ups: [Clip], step: Double, gain: Float }
    private var groups: [Group] = [], singles: [Int: Single] = [:]
    private var whose: (Int) -> Sounds.Pick = { _ in Sounds.Pick(0) }
    private var keyed: [Int: Single] = [:]                                          // a pack: a sound for each key
    private(set) var mouse: (down: Clip, up: Clip)?
    private let dice = NSLock()
    private var chance = Dice(Int(DispatchTime.now().uptimeNanoseconds & 0xFFFFFF)), last: [Int: Int] = [:]

    /// The loudness every keyboard gets, so that a change of keyboard is no change of volume.
    static let target = 0.16

    /// `packs`: where the packs' folders are. `sounds`: the folder of the sounds that people chose for single keys.
    init(_ state: State, packs: URL, sounds: URL, clicks: Bool) {
        let board = state.now
        var dice = Dice(97)
        if let pack = board.pack, let read = Pack.read(packs.appendingPathComponent(pack)) {
            let step = pow(2, board.tone * 0.5)
            keyed = Self.level(read).mapValues { Single(downs: $0.downs, ups: $0.ups, step: step, gain: 1) }
        }
        if keyed.isEmpty { (groups, whose) = Self.finish(Self.sounds(board), room: board.room, &dice) }
        var guests: [String: ([Group], (Int) -> Sounds.Pick, [Int: Single])] = [:]
        for (key, own) in state.keys {
            guard let code = Int(key), !own.isPlain else { continue }
            let step = pow(2, own.pitch / 12), gain = Float(own.level)
            if own.sound.isEmpty {
                guard let now = single(code) else { continue }
                singles[code] = Single(downs: now.downs, ups: now.ups, step: now.step * step, gain: now.gain * gain)
            } else if let id = own.board, let other = state.find(id) {
                if guests[id] == nil {
                    if let pack = other.pack { guests[id] = ([], whose, Self.level(Pack.read(packs.appendingPathComponent(pack)) ?? [:]).mapValues { Single(downs: $0.downs, ups: $0.ups, step: 1, gain: 1) }) }
                    else { let made = Self.finish(Self.sounds(other), room: other.room, &dice); guests[id] = (made.0, made.1, [:]) }
                }
                guard let (groups, whose, keyed) = guests[id], let now = Self.single(code, groups, whose, keyed) else { continue }
                singles[code] = Single(downs: now.downs, ups: now.ups, step: now.step * step, gain: now.gain * gain)
            } else if let file = own.file {
                guard !file.contains("/"), let clip = Pack.sound(sounds.appendingPathComponent(file), most: 4) else { continue }
                singles[code] = Single(downs: [Self.even(clip)], ups: [], step: step, gain: gain)
            } else if let strip = Tune.effect(own.sound) {
                singles[code] = Single(downs: [strip.done(room: 0.25, gain: Self.gain(strip), &dice)], ups: [], step: step, gain: gain)
            }
        }
        if clicks {
            let down = Tune.mouse(up: false, &dice), gain = Self.gain(down) * 0.6
            mouse = (down.done(room: 0.1, gain: gain, &dice), Tune.mouse(up: true, &dice).done(room: 0.1, gain: gain, &dice))
        }
    }

    static func sounds(_ board: Board) -> Sounds {
        if let tune = board.tune, let set = Tune.set(tune, tone: board.tone) { return set }
        return Sounds(board.parts ?? Parts(), tone: board.tone)
    }

    /// How loud a click seems: its strength over a tenth of a second, without the deep part that ears hardly hear.
    static func loudness(_ wave: [Float]) -> Double {
        var filter = Filter(.high, 260), sum = 0.0
        let from = Clip.start(wave)
        for n in from..<min(wave.count, from + Int(0.1 * Strip.rate)) { let x = filter.next(Double(wave[n])) + 0.25 * Double(wave[n]); sum += x * x }
        return sqrt(sum / (0.1 * Strip.rate))
    }
    private static func gain(_ strip: Strip) -> Double {
        let loud = loudness(strip.wave), peak = Double(strip.wave.reduce(Float(0)) { max($0, abs($1)) })
        return min(target / max(loud, 1e-6), 0.92 / max(peak, 1e-6))
    }
    private static func finish(_ sounds: Sounds, room: Double, _ dice: inout Dice) -> ([Group], (Int) -> Sounds.Pick) {
        let main = sounds.groups[sounds.main].downs
        let loud = main.map { loudness($0.wave) }.reduce(0, +) / Double(max(1, main.count))
        let all: [Strip] = sounds.groups.flatMap { $0.downs + $0.ups }
        let peak: Float = all.map { clip in clip.wave.reduce(Float(0)) { max($0, abs($1)) } }.max() ?? 1
        let gain = min(target / max(loud, 1e-6), 0.86 / max(Double(peak), 1e-6)) * sounds.loud
        return (sounds.groups.map { group in Group(downs: group.downs.map { $0.done(room: room, gain: gain, &dice) }, ups: group.ups.map { $0.done(room: room, gain: gain, &dice) }) }, sounds.whose)
    }
    static func level(_ pack: [Int: Pack.Sound]) -> [Int: Pack.Sound] {
        let all = pack.sorted { $0.key < $1.key }.compactMap(\.value.downs.first)
        guard !all.isEmpty else { return pack }
        let some = all.prefix(24), loud = some.map { loudness($0.middle) }.reduce(0, +) / Double(some.count), peak = Double(all.map(\.peak).max() ?? 1)
        let gain = Float(min(target / max(loud, 1e-6), 0.92 / max(peak, 1e-6), 12))
        guard abs(gain - 1) > 0.05 else { return pack }
        var made: [ObjectIdentifier: Clip] = [:]                                     // (many keys can share one sound: it stays one)
        func louder(_ clip: Clip) -> Clip {
            if let one = made[ObjectIdentifier(clip)] { return one }
            let new = clip.louder(gain)
            made[ObjectIdentifier(clip)] = new
            return new
        }
        return pack.mapValues { Pack.Sound(downs: $0.downs.map(louder), ups: $0.ups.map(louder)) }
    }
    /// A file of somebody's own: as loud as the rest, and without the silence before it, so that it comes with the key.
    private static func even(_ clip: Clip) -> Clip { clip.louder(Float(min(target / max(loudness(clip.middle), 1e-6), 0.92 / max(Double(clip.peak), 1e-6), 12)), from: Clip.start(clip.middle)) }

    private func single(_ code: Int) -> Single? { Self.single(code, groups, whose, keyed) }
    private static func single(_ code: Int, _ groups: [Group], _ whose: (Int) -> Sounds.Pick, _ keyed: [Int: Single]) -> Single? {
        if !keyed.isEmpty {
            if let one = keyed[code] { return one }
            let same = keyed.keys.filter { Keys.kind($0) == Keys.kind(code) }.sorted(), some = same.isEmpty ? keyed.keys.sorted() : same
            return keyed[some[abs(code) % some.count]]                               // a key that the pack doesn't know
        }
        let pick = whose(code)
        guard groups.indices.contains(pick.group) else { return nil }
        return Single(downs: groups[pick.group].downs, ups: groups[pick.group].ups, step: pick.step, gain: pick.gain)
    }

    /// What plays for a key. Never twice the same sound in a row, never exactly as high or as loud.
    func play(_ code: Int, down: Bool, wide: Bool) -> Play? {
        guard let one = singles[code] ?? single(code) else { return nil }
        let list = down ? one.downs : one.ups
        guard !list.isEmpty else { return nil }
        dice.lock()
        defer { dice.unlock() }
        let slot = code * 2 + (down ? 0 : 1)
        var n = Int(chance.next() * Double(list.count)) % list.count
        if list.count > 1, n == last[slot] { n = (n + 1) % list.count }
        last[slot] = n
        return Play(clip: list[n], step: one.step * list[n].rate / Strip.rate * chance.about(0.008), gain: one.gain * Float(chance.about(0.07)), pan: wide ? Float(Keys.side(code)) * 0.55 : 0)
    }
    var size: Int {
        var seen = Set<ObjectIdentifier>(), sum = 0
        for clip in groups.flatMap({ $0.downs + $0.ups }) + (Array(singles.values) + Array(keyed.values)).flatMap({ $0.downs + $0.ups }) where seen.insert(ObjectIdentifier(clip)).inserted { sum += clip.frames * clip.channels * 2 }
        return sum
    }
}

extension Clip {
    /// Where something begins to sound, less a moment.
    static func start(_ wave: [Float]) -> Int {
        let floor = wave.reduce(Float(0)) { max($0, abs($1)) } * 0.03
        return max(0, (wave.firstIndex { abs($0) > floor } ?? 0) - 48)
    }
    func louder(_ gain: Float, from: Int = 0) -> Clip {
        func side(_ n: Int) -> [Float] { (min(from, frames - 1)..<frames).map { Float(data[$0 * channels + n]) / 32767 } }
        return Clip(side(0), channels == 2 ? side(1) : nil, rate: rate, gain: gain)
    }
}
