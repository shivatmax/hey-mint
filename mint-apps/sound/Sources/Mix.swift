// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// One app's sound on its way to the speakers: louder or quieter, and never beyond what they can play.
//
// The limiter and the way numbers are shared with the audio thread are after Smorza by rokoov (MIT); fading the volume frame by frame and
// fitting two channels to one are after Fader by pantafive (MIT).

import CoreAudio
import Foundation

enum Loudness {
    /// 1 is the app's own volume, `most` is louder than the app can be by itself.
    static let most = 1.5
    /// How much the sound is multiplied by. Half way sounds about half as loud, as on macOS's own slider.
    static func gain(_ level: Double) -> Float { let level = min(max(level, 0), most); return Float(level * level) }
}

/// `render` runs on macOS's audio thread, which must never wait: it takes no lock, asks for no memory and calls nothing that could. What it
/// shares with the engine are single numbers of 32 bits, which can't be read half written.
final class Mix {
    /// The loudest it lets through, a hair below what clips.
    static let ceiling: Float = 0.98
    private static let recover = 0.08                        // s in which the limiter lets go again after a peak
    static let soon = 0.03, slowly = 0.5                     // s a new volume takes: a slider, a call that begins

    private let shared: UnsafeMutablePointer<Float>          // target, step, peak
    private let turns: UnsafeMutablePointer<UInt32>
    private let tapAt: Int, left: Int, right: Int, rate: Double, release: Float
    private var gain: Float, held: Float = 1                 // (the audio thread's own)

    /// `tapAt`: where the app's sound is among what comes in. `pair`: the two channels of the device that are left and right.
    init(tapAt: Int, pair: (left: Int, right: Int) = (0, 1), rate: Double, from start: Float, to target: Float) {
        shared = .allocate(capacity: 3)
        turns = .allocate(capacity: 1)
        (self.tapAt, left, right, self.rate) = (tapAt, pair.left, pair.right, max(rate, 8000))
        release = Float(1 - exp(-1 / (self.rate * Self.recover)))
        gain = start
        shared.initialize(repeating: 0, count: 3)
        turns.initialize(to: 0)
        go(to: target)
    }
    deinit { shared.deallocate(); turns.deallocate() }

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
        let target = shared[0], step = shared[1], release = release, ceiling = Self.ceiling
        var gain = gain, held = held, loudest = shared[2]                          // (numbers of its own: the object's are slow to reach)
        /// One moment of the app's sound, at its volume.
        func next(_ frame: Int) -> (Float, Float) {
            gain += (target - gain) * step
            var a: Float = 0, b: Float = 0
            if let sound, frame < have {
                a = sound[frame * wide]
                b = wide > 1 ? sound[frame * wide + 1] : a
            }
            loudest = max(loudest, abs(a), abs(b))
            a *= gain
            b *= gain
            let peak = max(abs(a), abs(b)), need = peak > ceiling ? ceiling / peak : 1
            held = need < held ? need : held + (need - held) * release
            if need - held < 0.001 { held = need }           // (the last bit is too small for a Float to add)
            return (a * held, b * held)
        }
        if into.count == 1, into[0].mNumberChannels == 2, left == 0, right == 1, let data = into[0].mData {          // speakers and headphones: nearly always
            let out = data.assumingMemoryBound(to: Float.self)
            for frame in 0..<Int(into[0].mDataByteSize) / 8 { (out[frame * 2], out[frame * 2 + 1]) = next(frame) }
        } else {
            spread(into, next)
        }
        self.held = held
        self.gain = abs(gain - target) < 1e-6 ? target : gain
        shared[2] = loudest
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
