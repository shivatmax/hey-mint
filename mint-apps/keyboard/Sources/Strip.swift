// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The small tools the sounds are made with: chance, noise, things that ring, filters, a room, and the finished sound.
//
// A key is a small hammer: something hard or soft hits something that rings for a few thousandths of a second. So `hit` is the heart of it:
// a push of a certain length (short: hard and bright, long: soft and dull) goes through many small resonances at once. That a key should be
// many short bands of noise and not a few clear tones was learnt from thockyard by Niraj Khetre and Clatterbox (THIRD_PARTY.md); the code is our own.

import Foundation

/// The same chance each time for the same start, so that a key keeps its character.
struct Dice {
    private var state: UInt64
    init(_ seed: Int) { state = UInt64(bitPattern: Int64(seed)) &* 0x9E37_79B9_7F4A_7C15 &+ 0xD1B5_4A32_D192_ED03 }
    mutating func next() -> Double {
        state &+= 0x9E37_79B9_7F4A_7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        return Double((z ^ (z >> 31)) >> 11) / 9_007_199_254_740_992
    }
    /// -1 to 1.
    mutating func swing() -> Double { next() * 2 - 1 }
    /// About 1: at most `by` more or less.
    mutating func about(_ by: Double) -> Double { 1 + swing() * by }
    mutating func between(_ low: Double, _ high: Double) -> Double { low + next() * (high - low) }
}

/// One thing that rings: how high, how strong, and how long (ms until a third is left).
struct Ring { var hz: Double, amp: Double, ms: Double }

/// Finished: 16 bits, left and right in turn. Its memory stays where it is as long as it lives, for the audio thread.
final class Clip {
    let data: UnsafeMutablePointer<Int16>, frames: Int, channels: Int, rate: Double
    private let bytes: Int
    init(_ left: [Float], _ right: [Float]? = nil, rate: Double = Strip.rate, gain: Float = 1) {
        (frames, channels, self.rate) = (left.count, right == nil ? 1 : 2, rate)
        // pages of its own: they go back to macOS at once, however many keyboards a dragged slider made
        bytes = max(1, frames * channels) * 2
        let room = mmap(nil, bytes, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0)
        guard let room, room != MAP_FAILED else { fatalError("no memory for a sound") }
        data = room.bindMemory(to: Int16.self, capacity: bytes / 2)
        func whole(_ value: Float) -> Int16 { Int16(max(-1, min(1, value * gain)) * 32767) }
        for n in 0..<frames {
            data[n * channels] = whole(left[n])
            if let right { data[n * 2 + 1] = whole(right[n]) }
        }
    }
    deinit { munmap(data, bytes) }
    var peak: Float { (0..<frames * channels).reduce(Float(0)) { max($0, abs(Float(data[$1])) / 32767) } }
    /// One channel, as it is heard from the middle.
    var middle: [Float] { (0..<frames).map { n in channels == 1 ? Float(data[n]) / 32767 : (Float(data[n * 2]) + Float(data[n * 2 + 1])) / 65534 } }
}

/// A strip of sound that things are added to.
struct Strip {
    static let rate = 48_000.0
    var wave: [Float]
    init(_ seconds: Double) { wave = [Float](repeating: 0, count: max(1, Int(seconds * Strip.rate))) }
    private func at(_ seconds: Double) -> Int { max(0, Int(seconds * Strip.rate)) }

    /// Something is hit: a push of `push` ms, more or less rough, and all `rings` answer.
    mutating func hit(_ start: Double, push: Double, rough: Double, _ rings: [Ring], _ dice: inout Dice) {
        let from = at(start), long = max(2, Int(push / 1000 * Strip.rate))
        guard from < wave.count else { return }
        var force = [Double](repeating: 0, count: long), sum = 0.0
        for n in 0..<long {
            let bow = sin(.pi * (Double(n) + 0.5) / Double(long))
            force[n] = bow * (1 + rough * 2.2 * dice.swing())
            sum += bow
        }
        for ring in rings where ring.hz > 25 && ring.hz < Strip.rate * 0.45 && ring.ms > 0 && ring.amp != 0 {
            let turn = 2 * .pi * ring.hz / Strip.rate, tau = ring.ms / 1000 * Strip.rate, fade = exp(-1 / tau)
            let a = 2 * fade * cos(turn), b = -fade * fade, into = ring.amp * sin(turn) / sum
            let end = min(wave.count, from + long + Int(tau * 7))
            var one = 0.0, two = 0.0
            for n in from..<end {
                let now = a * one + b * two + (n - from < long ? force[n - from] * into : 0)
                (two, one) = (one, now)
                wave[n] += Float(now)
            }
        }
    }

    /// A tone that fades, with a soft beginning; it can glide from one height to another.
    mutating func tone(_ start: Double, _ hz: Double, to end: Double? = nil, glide: Double = 1, amp: Double, ms: Double, attack: Double = 0.3, phase: Double = 0) {
        let from = at(start), tau = ms / 1000 * Strip.rate, rise = max(1, attack / 1000 * Strip.rate), slide = max(1, glide / 1000 * Strip.rate)
        guard from < wave.count, tau > 0 else { return }
        var turn = phase, level = amp
        let fade = exp(-1 / tau), last = end ?? hz, bend = exp(-1 / slide)
        var away = hz - last
        for n in from..<min(wave.count, from + Int(tau * 7)) {
            wave[n] += Float(sin(turn) * level * min(1, Double(n - from) / rise))
            turn += 2 * .pi * (last + away) / Strip.rate
            away *= bend
            level *= fade
        }
    }

    /// A burst of noise between two heights. `swell`: it comes and goes instead of starting at once.
    mutating func noise(_ start: Double, _ low: Double, _ high: Double, amp: Double, ms: Double, swell: Bool = false, _ dice: inout Dice) {
        let from = at(start), tau = ms / 1000 * Strip.rate, count = min(wave.count - from, Int(swell ? tau : tau * 6))
        guard count > 0, tau > 0 else { return }
        var under = Filter(.low, high), over = Filter(.high, low), level = amp
        let fade = exp(-1 / tau)
        for n in 0..<count {
            let shape = swell ? sin(.pi * Double(n) / tau) * amp : level * min(1, Double(n + 1) / 4)
            wave[from + n] += Float(over.next(under.next(dice.swing() * shape)))
            level *= fade
        }
    }

    /// A beep of an old games machine.
    mutating func beep(_ start: Double, _ hz: Double, to end: Double, seconds: Double, amp: Double) {
        let from = at(start), count = min(wave.count - from, Int(seconds * Strip.rate))
        guard count > 0 else { return }
        var turn = 0.0
        for n in 0..<count {
            let gone = Double(n) / Double(count)
            turn += (hz + (end - hz) * gone) / Strip.rate
            wave[from + n] += Float((turn.truncatingRemainder(dividingBy: 1) < 0.5 ? amp : -amp) * min(1, Double(n) / 30) * (1 - gone))
        }
    }

    mutating func filter(_ kind: Filter.Kind, _ hz: Double) {
        var filter = Filter(kind, hz)
        for n in wave.indices { wave[n] = Float(filter.next(Double(wave[n]))) }
    }

    /// Cut where nothing is left to hear, and put into a room: a few soft echoes, others on the left than on the right.
    func done(room: Double, gain: Double = 1, _ dice: inout Dice) -> Clip {
        var end = wave.count
        let loudest = wave.reduce(Float(0)) { max($0, abs($1)) }, floor = max(loudest * 0.002, 1e-6)
        while end > 64, abs(wave[end - 1]) < floor { end -= 1 }
        let fade = min(end, Int(0.006 * Strip.rate))
        var dry = Array(wave[0..<end])
        for n in 0..<fade { dry[end - 1 - n] *= Float(n) / Float(fade) }
        guard room > 0.01 else { return Clip(dry, dry, gain: Float(gain)) }
        let far = Int((0.018 + 0.034 * room) * Strip.rate)
        var sides = [[Float]](repeating: [Float](repeating: 0, count: end + far + 8), count: 2)
        for side in 0..<2 {
            for n in 0..<end { sides[side][n] = dry[n] }
            for step in 0..<5 {                                                     // the desk first, then the walls: later, duller and weaker
                let late = Int((0.0021 + 0.0034 * Double(step) * (1 + 1.6 * room) * dice.about(0.35) + (side == 1 ? 0.0007 : 0)) * Strip.rate)
                let level = Float(room * 0.5 * pow(0.72, Double(step)) * (dice.next() < 0.5 ? -1 : 1)), dull = Float(0.28 + 0.1 * Double(step))
                var held: Float = 0
                for n in 0..<end where n + late < sides[side].count { held += (dry[n] - held) * (1 - dull); sides[side][n + late] += held * level }
            }
        }
        let peak = sides.joined().reduce(Float(0)) { max($0, abs($1)) }              // (the echoes can come on top of the loudest moment)
        return Clip(sides[0], sides[1], gain: min(Float(gain), 0.95 / max(peak, 1e-6)))
    }
}

/// A plain second-order filter.
struct Filter {
    enum Kind { case low, high }
    private let b0: Double, b1: Double, a1: Double, a2: Double
    private var x1 = 0.0, x2 = 0.0, y1 = 0.0, y2 = 0.0
    init(_ kind: Kind, _ hz: Double) {
        let turn = 2 * .pi * min(max(hz, 5), Strip.rate * 0.45) / Strip.rate, c = cos(turn), alpha = sin(turn) / 1.414, a0 = 1 + alpha
        (b1, b0) = kind == .low ? ((1 - c) / a0, (1 - c) / 2 / a0) : (-(1 + c) / a0, (1 + c) / 2 / a0)
        (a1, a2) = (-2 * c / a0, (1 - alpha) / a0)
    }
    mutating func next(_ x: Double) -> Double {
        let y = b0 * (x + x2) + b1 * x1 - a1 * y1 - a2 * y2
        (x2, x1, y2, y1) = (x1, x, y1, y)
        return y
    }
}
