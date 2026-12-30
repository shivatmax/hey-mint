// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Plays the keys. The sounds lie ready in memory; macOS's audio thread adds up the ones that are sounding, a few thousandths of a second
// at a time, so that a key is heard when it lands. When nobody types for a while, the line to the speakers is closed: no processor time,
// and the Mac can sleep.

import AudioToolbox
import Foundation

/// What the audio thread works on. It never waits: when another thread holds the lock for a moment, it plays what it has the next time.
final class Mixer {
    static let most = 48, rate = 48_000.0
    private struct Sounding {
        var data: UnsafeMutablePointer<Int16>?, frames = 0, channels = 1
        var at = 0.0, step = 1.0, left: Float = 0, right: Float = 0, born: UInt64 = 0, turn: UInt64 = 0
    }
    private let lock: UnsafeMutablePointer<os_unfair_lock_s>, voices: UnsafeMutablePointer<Sounding>
    private var turns: UInt64 = 0
    /// Presses that waited longer than this for the speakers to wake up stay silent: late clicks are worse than none.
    private let patience: UInt64

    init() {
        lock = .allocate(capacity: 1)
        lock.initialize(to: os_unfair_lock_s())
        voices = .allocate(capacity: Self.most)
        voices.initialize(repeating: Sounding(), count: Self.most)
        var base = mach_timebase_info_data_t()
        mach_timebase_info(&base)
        patience = UInt64(0.35 * 1e9) * UInt64(base.denom) / UInt64(base.numer)
    }
    deinit { voices.deallocate(); lock.deallocate() }

    /// From any thread but the audio one. The one who calls keeps `clip` alive.
    func add(_ play: Bank.Play, volume: Float) {
        os_unfair_lock_lock(lock)
        defer { os_unfair_lock_unlock(lock) }
        turns += 1
        var slot = 0
        for n in 0..<Self.most {                             // a free place, or that of the one that began first
            if voices[n].data == nil { slot = n; break }
            if voices[n].turn < voices[slot].turn { slot = n }
        }
        let gain = play.gain * volume
        voices[slot] = Sounding(data: play.clip.data, frames: play.clip.frames, channels: play.clip.channels, at: 0, step: max(0.1, min(8, play.step)),
                             left: gain * min(1, 1 - play.pan), right: gain * min(1, 1 + play.pan), born: mach_absolute_time(), turn: turns)
    }
    /// How far it is: everything that began until now can be ended with `drop`.
    var mark: UInt64 { os_unfair_lock_lock(lock); defer { os_unfair_lock_unlock(lock) }; return turns }
    func drop(until mark: UInt64 = .max) {
        os_unfair_lock_lock(lock)
        defer { os_unfair_lock_unlock(lock) }
        for n in 0..<Self.most where voices[n].turn <= mark { voices[n].data = nil }
    }
    func sounds(until mark: UInt64) -> Bool { os_unfair_lock_lock(lock); defer { os_unfair_lock_unlock(lock) }; return (0..<Self.most).contains { voices[$0].data != nil && voices[$0].turn <= mark } }
    var sounding: Int { os_unfair_lock_lock(lock); defer { os_unfair_lock_unlock(lock) }; return (0..<Self.most).reduce(0) { $0 + (voices[$1].data == nil ? 0 : 1) } }

    /// The audio thread.
    func render(_ frames: Int, _ left: UnsafeMutablePointer<Float>, _ right: UnsafeMutablePointer<Float>, now: UInt64) {
        for n in 0..<frames { left[n] = 0; right[n] = 0 }
        guard os_unfair_lock_trylock(lock) else { return }
        let whole: Float = 1 / 32768
        for v in 0..<Self.most {
            guard let data = voices[v].data else { continue }
            if voices[v].at == 0, now > voices[v].born, now - voices[v].born > patience { voices[v].data = nil; continue }
            let last = voices[v].frames - 1, wide = voices[v].channels, step = voices[v].step, a = voices[v].left * whole, b = voices[v].right * whole
            var at = voices[v].at
            for n in 0..<frames {
                let here = Int(at)
                guard here < last else { voices[v].data = nil; break }
                let part = Float(at - Double(here))
                if wide == 2 {
                    let p = data + here * 2
                    left[n] += (Float(p[0]) + (Float(p[2]) - Float(p[0])) * part) * a
                    right[n] += (Float(p[1]) + (Float(p[3]) - Float(p[1])) * part) * b
                } else {
                    let p = data + here, x = Float(p[0]) + (Float(p[1]) - Float(p[0])) * part
                    left[n] += x * a
                    right[n] += x * b
                }
                at += step
            }
            voices[v].at = at
        }
        os_unfair_lock_unlock(lock)
        for n in 0..<frames { left[n] = Self.soft(left[n]); right[n] = Self.soft(right[n]) }
    }
    /// Many keys at once stay below what the speakers can do, without a crackle.
    static func soft(_ x: Float) -> Float {
        let size = abs(x)
        return size < 0.7 ? x : (x < 0 ? -1 : 1) * (0.7 + 0.28 * tanh((size - 0.7) / 0.28))
    }
}

final class Engine: @unchecked Sendable {
    static let rest = 20.0                                   // s without a key until the line is closed
    let mixer = Mixer()
    private let queue = DispatchQueue(label: "keyboard.engine", qos: .userInteractive)
    private var unit: AudioUnit?, runs = false, last = 0.0, waits = false, ear: Ear?, bank: Bank?
    private let lock = NSLock()
    private var starting = false
    /// For the checks and for measuring: when the audio thread was asked for the first time after a start, and how many frames each time.
    private(set) var began: UInt64 = 0, frames = 0

    init() {
        ear = Ear(.system, kAudioHardwarePropertyDefaultOutputDevice, on: queue) { [weak self] in self?.close() }     // (the next key opens the new one)
    }

    /// The sounds to play from now on. The ones before stay until what is sounding has ended, and no longer: a slider makes many.
    func use(_ new: Bank) {
        lock.lock()
        let old = bank
        bank = new
        lock.unlock()
        guard let old else { return }
        let mark = mixer.mark
        leave(old, mark, tries: 24)
    }
    private func leave(_ old: Bank, _ mark: UInt64, tries: Int) {
        queue.asyncAfter(deadline: .now() + 0.25) { [weak self, mixer] in
            if tries > 0, mixer.sounds(until: mark) { self?.leave(old, mark, tries: tries - 1) } else { mixer.drop(until: mark) }
            _ = old
        }
    }

    /// From any thread. `volume`: 0 to 1, as on the slider.
    func key(_ code: Int, down: Bool, wide: Bool, volume: Double) {
        play(volume) { $0.play(code, down: down, wide: wide) }
    }
    func mouse(down: Bool, volume: Double) {
        play(volume) { bank in bank.mouse.map { Bank.Play(clip: down ? $0.down : $0.up, step: 1, gain: 1, pan: 0) } }
    }
    private func play(_ volume: Double, _ what: (Bank) -> Bank.Play?) {
        lock.lock()                                          // (a sound is taken and begun in one go: `use` can't take its keyboard away in between)
        guard let bank, let play = what(bank) else { return lock.unlock() }
        mixer.add(play, volume: Float(volume * volume) * 1.5)
        last = Self.clock()
        let go = !runs && !starting
        if go { starting = true }
        lock.unlock()
        if go { queue.async { self.open() } }
    }
    private static func clock() -> Double { ProcessInfo.processInfo.systemUptime }

    // --- the line to the speakers, on its queue

    private func open() {
        defer { lock.lock(); starting = false; lock.unlock() }
        guard !runs else { return }
        if unit == nil { unit = make() }
        guard let unit else { return }
        began = 0
        if AudioOutputUnitStart(unit) != noErr {             // (the device went away: once more with a new line)
            throwAway()
            self.unit = make()
            guard let again = self.unit, AudioOutputUnitStart(again) == noErr else { return throwAway() }
        }
        lock.lock(); runs = true; lock.unlock()
        look(in: Self.rest)
    }
    private func look(in seconds: Double) {
        guard !waits else { return }
        waits = true
        queue.asyncAfter(deadline: .now() + seconds) { [weak self] in
            guard let self else { return }
            waits = false
            lock.lock(); let quiet = Self.clock() - last; lock.unlock()
            guard runs else { return }
            if quiet < Self.rest - 0.5 { return look(in: max(1, Self.rest - quiet)) }
            stop()
        }
    }
    private func stop() {
        guard let unit, runs else { return }
        AudioOutputUnitStop(unit)
        lock.lock(); runs = false; lock.unlock()
        mixer.drop()
    }
    private func close() { stop(); throwAway() }
    private func throwAway() {
        guard let unit else { return }
        AudioUnitUninitialize(unit)
        AudioComponentInstanceDispose(unit)
        self.unit = nil
    }
    /// After sleep, and at the end.
    func reset(wait: Bool = false) { if wait { queue.sync { close() } } else { queue.async { self.close() } } }

    private func make() -> AudioUnit? {
        var what = AudioComponentDescription(componentType: kAudioUnitType_Output, componentSubType: kAudioUnitSubType_DefaultOutput, componentManufacturer: kAudioUnitManufacturer_Apple, componentFlags: 0, componentFlagsMask: 0)
        var made: AudioUnit?
        guard let part = AudioComponentFindNext(nil, &what), AudioComponentInstanceNew(part, &made) == noErr, let unit = made else { return nil }
        var format = AudioStreamBasicDescription(mSampleRate: Mixer.rate, mFormatID: kAudioFormatLinearPCM, mFormatFlags: kAudioFormatFlagsNativeFloatPacked | kAudioFormatFlagIsNonInterleaved,
                                                 mBytesPerPacket: 4, mFramesPerPacket: 1, mBytesPerFrame: 4, mChannelsPerFrame: 2, mBitsPerChannel: 32, mReserved: 0)
        var call = AURenderCallbackStruct(inputProc: { me, _, time, _, frames, data in
            let engine = Unmanaged<Engine>.fromOpaque(me).takeUnretainedValue()
            guard let data, case let list = UnsafeMutableAudioBufferListPointer(data), list.count > 1, let left = list[0].mData, let right = list[1].mData else { return noErr }
            let now = mach_absolute_time()
            if engine.began == 0 { engine.began = now; engine.frames = Int(frames) }
            engine.mixer.render(Int(frames), left.assumingMemoryBound(to: Float.self), right.assumingMemoryBound(to: Float.self), now: now)
            return noErr
        }, inputProcRefCon: Unmanaged.passUnretained(self).toOpaque())
        guard AudioUnitSetProperty(unit, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Input, 0, &format, UInt32(MemoryLayout.size(ofValue: format))) == noErr,
              AudioUnitSetProperty(unit, kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input, 0, &call, UInt32(MemoryLayout.size(ofValue: call))) == noErr else { AudioComponentInstanceDispose(unit); return nil }
        // small steps, so that a key is heard at once (only for this program; macOS takes the nearest size it can)
        var few: UInt32 = 128
        AudioUnitSetProperty(unit, kAudioDevicePropertyBufferFrameSize, kAudioUnitScope_Global, 0, &few, 4)
        guard AudioUnitInitialize(unit) == noErr else { AudioComponentInstanceDispose(unit); return nil }
        return unit
    }
}
