// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// One app's sound on its way to the speakers: louder or quieter, and never beyond what they can play.
//
// The way numbers are shared with the audio thread is after Smorza by rokoov (MIT); fading the volume frame by frame and fitting two channels
// to one are after Fader by pantafive (MIT). That a limiter must look ahead to stay clean at 400 % was shown by Subele by Carlos Tapia (MIT).

import Accelerate
import CoreAudio
import Foundation

enum Loudness {
    /// 1 is the app's own volume, `most` is louder than the app can be by itself.
    static let most = 1.5
    /// How much the sound is multiplied by. Half way sounds about half as loud, as on macOS's own slider.
    static func gain(_ level: Double) -> Float { let level = min(max(level, 0), most); return Float(level * level) }
}

/// Everything the Mac plays, louder than its own volume allows: for a while, and only when it was asked for.
enum Boost {
    static let most = 4.0, steps = [1.0, 1.5, 2, 3, 4], usual = 2.0
    static func fit(_ by: Double) -> Double { by.isFinite ? min(max(by, 1), most) : 1 }
    /// The next one of the buttons, up or down.
    static func next(_ by: Double, up: Bool) -> Double { (up ? steps.first { $0 > by } : steps.last { $0 < by }) ?? (up ? most : 1) }
    static func words(_ by: Double) -> String { "\(Int((by * 100).rounded())) %" }
}

/// What plays on one device at the same time: two sounds that fit alone may be too much together. Each says how loud it wants to be, and when that is more than
/// there is room for, the loud ones share what the quiet ones leave. Only as long as one of them is made louder than it is: otherwise all is as without Mint Sound.
/// One number of 32 bits for each, written by its own audio thread alone; below zero: it is made louder.
final class Room {
    private static let many = 64                             // (each route has two for a moment when it is made anew)
    private let needs: UnsafeMutablePointer<Float>
    private var taken = Set<Int>()                           // (the engine's queue)
    init() { needs = .allocate(capacity: Room.many); needs.initialize(repeating: 0, count: Room.many) }
    deinit { needs.deallocate() }
    /// nil: all are taken, and this one plays as if it were alone.
    func enter() -> Int? { (0..<Room.many).first { taken.insert($0).inserted } }
    func leave(_ place: Int) { rest(place); taken.remove(place) }
    fileprivate func rest(_ place: Int) { needs[place] = 0 }

    /// How loud the one at `place` may be. On the audio thread.
    fileprivate func part(_ place: Int, wants need: Float, _ strong: Bool, of whole: Float) -> Float {
        needs[place] = strong ? -need : need
        var all: Float = 0, louder = false, many: Float = 0
        for n in 0..<Room.many where needs[n] != 0 { all += abs(needs[n]); louder = louder || needs[n] < 0; many += 1 }
        let whole = min(whole, Mix.ceiling)
        guard louder, all > whole, many > 0 else { return .infinity }
        var part = whole / many                              // an equal part each; what the quiet ones don't need goes to the others
        for _ in 0..<Room.many {
            var left = whole, loud: Float = 0
            for n in 0..<Room.many { if abs(needs[n]) <= part { left -= abs(needs[n]) } else { loud += 1 } }
            guard loud > 0, left / loud > part else { break }
            part = left / loud
        }
        return part
    }
}

/// `render` runs on macOS's audio thread, which must never wait: it takes no lock, asks for no memory and calls nothing that could. What it
/// shares with the engine are single numbers of 32 bits, which can't be read half written.
///
/// The limiter sees a peak 5 ms before it is played and has turned the sound down by then, in a straight line and for both sides alike. It holds on a little
/// longer than a deep note takes, so it turns a whole note down instead of bending its shape, which is what one hears as a rattle.
final class Mix {
    /// The loudest it lets through when it makes something louder. The rest is for what the sound does between two samples.
    static let ceiling: Float = 0.94
    static let ahead = 0.005                                 // s
    private static let hold = 0.015, recover = 0.08          // s it stays down after a peak, and then takes to let go
    private static let memory = 0.3                          // s in which its part of the room is given back
    static let soon = 0.03, slowly = 0.5                     // s a new volume takes: a slider, a call that begins

    private let shared: UnsafeMutablePointer<Float>          // target, step, peak, 1 once it counts for nobody
    private let turns: UnsafeMutablePointer<UInt32>
    private let tapAt: Int, left: Int, right: Int, rate: Double, release: Float
    private let room: Room?, place: Int?
    private var hasLeft = false                              // (the engine's)

    // (the audio thread's own)
    private var gain: Float, held: Float = 1, need: Float = 0
    private let late: Int, window: Int                       // in frames: how much later it plays, how long a peak counts
    private let waiting: UnsafeMutablePointer<Float>         // the sound of the last 5 ms
    private let steps: UnsafeMutablePointer<Float>           // how far down it was at each of them; the mean is what counts
    private let lows: UnsafeMutablePointer<Float>, lowAt: UnsafeMutablePointer<Int>        // the lowest in the window: only those that still can be
    private var sum: Double, at = 0, first = 0, lowsNow = 0, time = 0

    /// `tapAt`: where the app's sound is among what comes in. `pair`: the two channels of the device that are left and right.
    init(tapAt: Int, pair: (left: Int, right: Int) = (0, 1), rate: Double, from start: Float, to target: Float, in room: Room? = nil) {
        shared = .allocate(capacity: 4)
        turns = .allocate(capacity: 1)
        (self.tapAt, left, right, self.rate) = (tapAt, pair.left, pair.right, max(rate, 8000))
        release = Float(1 - exp(-1 / (self.rate * Self.recover)))
        late = Int(self.rate * Self.ahead)
        window = late + Int(self.rate * Self.hold)
        (waiting, steps) = (.allocate(capacity: late * 2), .allocate(capacity: late))
        (lows, lowAt) = (.allocate(capacity: window + 1), .allocate(capacity: window + 1))
        (self.room, place) = (room, room?.enter())
        gain = start
        sum = Double(late)
        shared.initialize(repeating: 0, count: 4)
        turns.initialize(to: 0)
        waiting.initialize(repeating: 0, count: late * 2)
        steps.initialize(repeating: 1, count: late)
        lows.initialize(repeating: 1, count: window + 1)
        lowAt.initialize(repeating: 0, count: window + 1)
        go(to: target)
    }
    deinit {
        for part in [shared, waiting, steps, lows] { part.deallocate() }
        turns.deallocate()
        lowAt.deallocate()
    }

    // --- the engine's side

    var target: Float { shared[0] }
    func go(to gain: Float, in seconds: Double = Mix.soon) {
        shared[1] = Float(1 - exp(-3 / (rate * seconds)))
        shared[0] = max(0, gain)
    }
    /// How often it was asked for sound. It stands still when macOS stopped asking.
    var count: UInt32 { turns[0] }
    /// The loudest sample since the last time.
    func peak() -> Float { defer { shared[2] = 0 }; return shared[2] }
    /// It doesn't play now: the others may have its part of the room.
    func rest() { if let place, shared[3] == 0 { room?.rest(place) } }
    /// Another one takes over from it: from now on it counts for nobody.
    func alone() {
        shared[3] = 1
        if let place, !hasLeft { room?.rest(place) }
    }
    /// It has ended, and its audio thread with it. On the engine's queue, and always before it is let go of.
    func leave() {
        guard let place, !hasLeft else { return }
        alone()
        hasLeft = true
        room?.leave(place)
    }

    // --- the audio thread's

    func render(_ input: UnsafePointer<AudioBufferList>, _ output: UnsafeMutablePointer<AudioBufferList>) {
        let into = UnsafeMutableAudioBufferListPointer(output), from = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: input))
        turns[0] &+= 1
        var sound: UnsafeMutablePointer<Float>?, wide = 0, have = 0
        if tapAt < from.count, from[tapAt].mNumberChannels > 0, let data = from[tapAt].mData {
            wide = Int(from[tapAt].mNumberChannels)
            sound = data.assumingMemoryBound(to: Float.self)
            have = Int(from[tapAt].mDataByteSize) / (4 * wide)
        }
        let target = shared[0], step = shared[1], release = release, most = most(sound, have, wide, target)
        // (numbers of its own: the object's are slow to reach)
        let late = late, window = window, size = window + 1, waiting = waiting, steps = steps, lows = lows, lowAt = lowAt, part = 1 / Double(late)
        var gain = gain, held = held, sum = sum, at = at, first = first, many = lowsNow, time = time
        /// One moment of the app's sound, 5 ms after it came, at its volume.
        func next(_ frame: Int) -> (Float, Float) {
            gain += (target - gain) * step
            var a: Float = 0, b: Float = 0
            if let sound, frame < have {
                a = sound[frame * wide] * gain
                b = wide > 1 ? sound[frame * wide + 1] * gain : a
            }
            var peak = max(abs(a), abs(b))
            if !(peak < 1e6) { (a, b, peak) = (0, 0, 0) }    // (no number at all: one would be heard for ever)
            let top = min(Self.top(gain), most), need = peak > top ? top / peak : 1

            // the lowest need within the window: a new one makes all higher ones before it meaningless
            while many > 0, lows[(first + many - 1) % size] >= need { many -= 1 }
            lows[(first + many) % size] = need
            lowAt[(first + many) % size] = time
            many += 1
            if lowAt[first] <= time - window { first = (first + 1) % size; many -= 1 }
            time += 1
            let low = lows[first]
            held = low < held ? low : held + (low - held) * release
            if low - held < 0.001 { held = low }             // (the last bit is too small for a Float to add)

            sum += Double(held) - Double(steps[at])
            steps[at] = held
            let down = Float(sum * part), out = (waiting[2 * at] * down, waiting[2 * at + 1] * down)
            (waiting[2 * at], waiting[2 * at + 1]) = (a, b)
            at = at + 1 == late ? 0 : at + 1
            return out
        }
        if into.count == 1, into[0].mNumberChannels == 2, left == 0, right == 1, let data = into[0].mData {          // speakers and headphones: nearly always
            let out = data.assumingMemoryBound(to: Float.self)
            for frame in 0..<Int(into[0].mDataByteSize) / 8 { (out[frame * 2], out[frame * 2 + 1]) = next(frame) }
        } else {
            spread(into, next)
        }
        (self.held, self.sum, self.at, self.first, lowsNow, self.time) = (held, sum, at, first, many, time)
        self.gain = abs(gain - target) < 1e-6 ? target : gain
    }

    /// What isn't made louder may be as loud as it was.
    private static func top(_ gain: Float) -> Float { max(ceiling, 1 - max(0, gain - 1)) }

    /// How loud it may be beside the others on this device.
    private func most(_ sound: UnsafeMutablePointer<Float>?, _ have: Int, _ wide: Int, _ target: Float) -> Float {
        var loudest: Float = 0
        if let sound, have > 0 { vDSP_maxmgv(sound, 1, &loudest, vDSP_Length(have * wide)) }
        if !(loudest < 1e6) { loudest = 0 }
        shared[2] = max(shared[2], loudest)
        guard let room, let place, shared[3] == 0 else { return .infinity }
        let by = max(gain, target), top = Self.top(by)
        need = max(min(top, loudest * by), need * Float(exp(-Double(have) / (rate * Self.memory))))
        return room.part(place, wants: need, by > 1, of: top)
    }

    /// Any other device: one channel, or many of which two are left and right.
    private func spread(_ into: UnsafeMutableAudioBufferListPointer, _ next: (Int) -> (Float, Float)) {
        var frames = 0, channels = 0
        for buffer in into where buffer.mNumberChannels > 0 {
            channels += Int(buffer.mNumberChannels)
            frames = max(frames, Int(buffer.mDataByteSize) / (4 * Int(buffer.mNumberChannels)))
        }
        let (one, two) = left < channels && right < channels ? (left, right) : (0, 1)
        for frame in 0..<frames {
            let (a, b) = next(frame)
            var first = 0
            for buffer in into {
                let count = Int(buffer.mNumberChannels)
                defer { first += count }
                guard count > 0, let data = buffer.mData, frame < Int(buffer.mDataByteSize) / (4 * count) else { continue }
                let out = data.assumingMemoryBound(to: Float.self) + frame * count
                for n in 0..<count {
                    let channel = first + n
                    out[n] = channels == 1 ? (a + b) / 2 : channel == one ? a : channel == two ? b : 0
                }
            }
        }
    }
}
