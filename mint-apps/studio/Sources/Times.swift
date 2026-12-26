// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The timeline: which moment of the footage is seen when, and all that can be done to the clips. Only numbers, nothing is drawn or played.

import Foundation

typealias Stretch = ClosedRange<Double>

extension Project {
    /// Shorter than this, a clip isn't worth having.
    static let least = 0.05

    struct Spot: Equatable {
        var clip: Int
        var time: Double            // in the footage
    }

    /// When each clip begins.
    var starts: [Double] {
        var at = 0.0
        return clips.map { clip in defer { at += clip.long }; return at }
    }

    func spot(at time: Double) -> Spot? {
        guard !clips.isEmpty else { return nil }
        var at = 0.0
        for (n, clip) in clips.enumerated() {
            if time < at + clip.long || n == clips.count - 1 {
                return Spot(clip: n, time: min(clip.to, max(clip.from, clip.from + (time - at) * clip.speed)))
            }
            at += clip.long
        }
        return nil
    }

    /// When a moment of the footage is seen; nil if it was cut out.
    func time(of moment: Double, in source: String) -> Double? {
        var at = 0.0
        for clip in clips {
            if clip.source == source, moment >= clip.from - 1e-6, moment <= clip.to + 1e-6 { return at + (moment - clip.from) / clip.speed }
            at += clip.long
        }
        return nil
    }

    /// All the times when something that lasts from..to in the footage is seen. Pieces that follow each other are one.
    func times(from: Double, to: Double, in source: String) -> [Stretch] {
        var out: [Stretch] = [], at = 0.0
        for clip in clips {
            let a = max(from, clip.from), b = min(to, clip.to)
            if clip.source == source, b > a {
                let piece = (at + (a - clip.from) / clip.speed)...(at + (b - clip.from) / clip.speed)
                if let last = out.last, piece.lowerBound - last.upperBound < 1e-4 { out[out.count - 1] = last.lowerBound...piece.upperBound } else { out.append(piece) }
            }
            at += clip.long
        }
        return out
    }

    // --- what can be done to the clips

    /// Two clips where one was. Gives the place of the second one.
    @discardableResult
    mutating func split(at time: Double) -> Int? {
        guard let spot = spot(at: time) else { return nil }
        let clip = clips[spot.clip]
        guard spot.time - clip.from >= Self.least, clip.to - spot.time >= Self.least else { return nil }
        var second = clip
        second.id = UUID().uuidString
        second.from = spot.time
        clips[spot.clip].to = spot.time
        clips.insert(second, at: spot.clip + 1)
        return spot.clip + 1
    }

    /// Take out what is seen between two times.
    mutating func cut(_ times: Stretch) {
        var out: [Clip] = [], at = 0.0
        for clip in clips {
            let a = clip.from + (times.lowerBound - at) * clip.speed, b = clip.from + (times.upperBound - at) * clip.speed
            at += clip.long
            out += Self.without([a...max(a, b)], clip)
        }
        if !out.isEmpty { clips = out }
    }

    /// Take these moments of some footage out, wherever they are seen.
    mutating func cut(_ moments: [Stretch], in source: String) {
        let out = clips.flatMap { $0.source == source ? Self.without(moments, $0) : [$0] }
        if !out.isEmpty { clips = out }
    }

    /// Keep only what is seen between two times.
    mutating func keep(_ times: Stretch) {
        let whole = long
        if times.upperBound < whole { cut(times.upperBound...whole) }
        if times.lowerBound > 0 { cut(0...times.lowerBound) }
    }

    /// These moments go by faster (and in silence, as nobody can follow them).
    mutating func hurry(_ moments: [Stretch], in source: String, speed: Double) {
        clips = clips.flatMap { clip -> [Clip] in
            guard clip.source == source, !clip.isHurried else { return [clip] }
            var out: [Clip] = [], from = clip.from
            func add(_ a: Double, _ b: Double, fast: Bool) {
                guard b - a >= Self.least - 1e-9 else { if var last = out.last, b > a { last.to = b; out[out.count - 1] = last }; return }
                var piece = clip
                if !out.isEmpty { piece.id = UUID().uuidString }
                (piece.from, piece.to) = (a, b)
                if fast { piece.speed = clip.speed * speed; piece.loud = 0 }
                out.append(piece)
            }
            for part in moments.sorted(by: { $0.lowerBound < $1.lowerBound }) {
                let a = max(from, part.lowerBound), b = min(clip.to, part.upperBound)
                guard b - a >= Self.least - 1e-9 else { continue }
                add(from, a, fast: false)
                add(a, b, fast: true)
                from = b
            }
            add(from, clip.to, fast: false)
            return out.isEmpty ? [clip] : out
        }
    }

    /// What of some footage is seen nowhere.
    func missing(_ source: String, least: Double = 0.002) -> [Stretch] {
        guard let footage = self.source(source), !footage.isPicture else { return [] }
        var out: [Stretch] = [], at = 0.0
        for clip in clips.filter({ $0.source == source }).sorted(by: { $0.from < $1.from }) {
            if clip.from - at >= least { out.append(at...clip.from) }
            at = max(at, clip.to)
        }
        if footage.length - at >= least { out.append(at...footage.length) }
        return out
    }
    var isShorter: Bool { sources.contains { !missing($0.id, least: Self.least).isEmpty } }

    /// Bring back all that was cut out, where it was. What is still there stays as it is: how fast, how loud and in which order.
    mutating func restore() {
        for (place, footage) in sources.enumerated() {
            for part in missing(footage.id) {
                var piece = Clip(source: footage.id, from: part.lowerBound, to: part.upperBound)
                let before = clips.indices.filter { clips[$0].source == footage.id && clips[$0].to <= part.lowerBound + 0.001 }.max { clips[$0].to < clips[$1].to }
                let after = clips.indices.filter { clips[$0].source == footage.id && clips[$0].from >= part.upperBound - 0.001 }.min { clips[$0].from < clips[$1].from }
                // (as its neighbour is, unless that one is hurried through)
                if let like = [before, after].compactMap({ $0 }).map({ clips[$0] }).first(where: { !$0.isHurried }) { (piece.speed, piece.loud) = (like.speed, like.loud) }
                func fits(_ n: Int) -> Bool { clips[n].speed == piece.speed && clips[n].loud == piece.loud }
                let follows = before.map { $0 + 1 == after } ?? false
                if let before, fits(before), clips[before].to >= part.lowerBound - 0.001 {
                    clips[before].to = part.upperBound
                    if follows, let after, fits(after) { clips[before].to = clips[after].to; clips.remove(at: after) }
                } else if let after, fits(after) { clips[after].from = part.lowerBound
                } else if piece.to - piece.from < Self.least { continue
                } else if let at = before.map({ $0 + 1 }) ?? after { clips.insert(piece, at: at)
                } else {                                                // (nothing of it was left: after the footage that came before it)
                    let earlier = Set(sources.prefix(place).map(\.id))
                    clips.insert(piece, at: (clips.lastIndex { earlier.contains($0.source) } ?? -1) + 1)
                }
            }
        }
    }

    /// A clip begins or ends somewhere else in its footage.
    mutating func trim(_ n: Int, from: Double? = nil, to: Double? = nil) {
        guard clips.indices.contains(n), let footage = source(clips[n].source) else { return }
        let most = footage.isPicture ? 3600 : footage.length
        if let from { clips[n].from = min(max(0, from), clips[n].to - Self.least) }
        if let to { clips[n].to = max(min(most, to), clips[n].from + Self.least) }
    }

    mutating func move(_ n: Int, to place: Int) {
        guard clips.indices.contains(n) else { return }
        let clip = clips.remove(at: n)
        clips.insert(clip, at: min(max(0, place > n ? place - 1 : place), clips.count))
    }

    mutating func remove(_ n: Int) {
        guard clips.count > 1, clips.indices.contains(n) else { return }
        clips.remove(at: n)
        tidy()
    }

    /// Footage nobody sees any more, and what belonged to it, goes. (Its file stays.)
    mutating func tidy() {
        let used = Set(clips.map(\.source))
        sources.removeAll { !used.contains($0.id) }
        zooms.removeAll { !used.contains($0.source) }
        marks.removeAll { !used.contains($0.source) }
        words = words.filter { used.contains($0.key) }
    }

    private static func without(_ moments: [Stretch], _ clip: Clip) -> [Clip] {
        var out: [Clip] = [], from = clip.from
        func add(_ a: Double, _ b: Double) {
            guard b - a >= least - 1e-9 else { return }
            var piece = clip
            if !out.isEmpty { piece.id = UUID().uuidString }
            (piece.from, piece.to) = (a, b)
            out.append(piece)
        }
        for part in moments.sorted(by: { $0.lowerBound < $1.lowerBound }) where part.upperBound > from && part.lowerBound < clip.to && part.upperBound > part.lowerBound {
            add(from, min(part.lowerBound, clip.to))
            from = max(from, part.upperBound)
        }
        add(from, clip.to)
        return out
    }
}

enum Clock {
    /// 1:05 or 1:05.3 or 1:02:05
    static func words(_ time: Double, tenths: Bool = false) -> String {
        let all = Int((max(0, time) * 10 + (tenths ? 1e-6 : 5)).rounded(.down)), s = all / 10
        let short = s >= 3600 ? String(format: "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60) : String(format: "%d:%02d", s / 60, s % 60)
        return tenths ? short + ".\(all % 10)" : short
    }
}
