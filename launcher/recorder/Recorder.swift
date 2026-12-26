// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
// Recording: the system audio (a global Core Audio process tap, all processes but this one)
// and one microphone (PlainMic), each converted to 16 kHz mono 16-bit PCM and streamed
// to its own WAV file. Both tracks are kept on the same clock: a gap (device change, tap
// restart) is filled with silence, and at the end the shorter file is padded, so a time in
// one file is the same moment in the other.

import AVFoundation
import CoreAudio
import Foundation

let outRate = 16000.0

// --- WAV file written as it goes ---------------------------------------------------------

final class WavWriter {
    private let handle: FileHandle
    private(set) var frames: Int64 = 0
    private var sinceHeader: Int64 = 0

    init(url: URL) throws {
        FileManager.default.createFile(atPath: url.path, contents: nil)
        handle = try FileHandle(forWritingTo: url)
        try handle.write(contentsOf: Self.header(frames: 0))
    }

    static func header(frames: Int64) -> Data {
        let rate = UInt32(outRate), bytes = UInt32(clamping: frames * 2)
        var data = Data()
        func u32(_ v: UInt32) { withUnsafeBytes(of: v.littleEndian) { data.append(contentsOf: $0) } }
        func u16(_ v: UInt16) { withUnsafeBytes(of: v.littleEndian) { data.append(contentsOf: $0) } }
        data.append(contentsOf: Array("RIFF".utf8)); u32(36 &+ bytes)
        data.append(contentsOf: Array("WAVE".utf8))
        data.append(contentsOf: Array("fmt ".utf8)); u32(16); u16(1); u16(1); u32(rate); u32(rate * 2); u16(2); u16(16)
        data.append(contentsOf: Array("data".utf8)); u32(bytes)
        return data
    }

    func append(_ samples: [Float]) {
        guard !samples.isEmpty else { return }
        var ints = [Int16](repeating: 0, count: samples.count)
        for i in 0..<samples.count {
            ints[i] = Int16(max(-1, min(1, samples[i])) * 32767)
        }
        ints.withUnsafeBufferPointer { try? handle.write(contentsOf: Data(buffer: $0)) }
        frames += Int64(samples.count)
        sinceHeader += Int64(samples.count)
        // Keep the header roughly right, so even a killed recorder leaves a playable file.
        if sinceHeader >= Int64(outRate) * 5 { patchHeader() }
    }

    func appendSilence(_ count: Int64) {
        var left = count
        while left > 0 {
            let n = Int(min(left, Int64(outRate)))
            append([Float](repeating: 0, count: n))
            left -= Int64(n)
        }
    }

    func patchHeader() {
        sinceHeader = 0
        guard let end = try? handle.offset() else { return }
        try? handle.seek(toOffset: 0)
        try? handle.write(contentsOf: Self.header(frames: frames))
        try? handle.seek(toOffset: end)
    }

    func close() {
        patchHeader()
        try? handle.synchronize()
        try? handle.close()
    }
}

// --- Any rate, mono float -> 16 kHz mono float -----------------------------------------------

final class Resampler {
    private let inFormat: AVAudioFormat
    private let outFormat: AVAudioFormat
    private let converter: AVAudioConverter?

    init(rate: Double) {
        inFormat = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: rate, channels: 1, interleaved: false)!
        outFormat = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: outRate, channels: 1, interleaved: false)!
        converter = rate == outRate ? nil : AVAudioConverter(from: inFormat, to: outFormat)
    }

    var rate: Double { inFormat.sampleRate }

    func process(_ samples: [Float]) -> [Float] {
        guard let converter else { return samples }
        guard !samples.isEmpty,
              let input = AVAudioPCMBuffer(pcmFormat: inFormat, frameCapacity: AVAudioFrameCount(samples.count))
        else { return [] }
        samples.withUnsafeBufferPointer { input.floatChannelData![0].update(from: $0.baseAddress!, count: samples.count) }
        input.frameLength = AVAudioFrameCount(samples.count)
        let capacity = AVAudioFrameCount(Double(samples.count) * outRate / inFormat.sampleRate) + 64
        guard let output = AVAudioPCMBuffer(pcmFormat: outFormat, frameCapacity: capacity) else { return [] }
        var fed = false
        var error: NSError?
        _ = converter.convert(to: output, error: &error) { _, status in
            if fed {
                status.pointee = .noDataNow
                return nil
            }
            fed = true
            status.pointee = .haveData
            return input
        }
        return Array(UnsafeBufferPointer(start: output.floatChannelData![0], count: Int(output.frameLength)))
    }
}

// --- One track: resample, keep in time, write, measure ---------------------------------------

final class Track {
    let name: String
    private let writer: WavWriter
    private let queue: DispatchQueue
    private let started: Date
    private var resampler: Resampler?
    private let levelLock = NSLock()
    private var sumSquares = 0.0
    private var count = 0
    private(set) var everHadSound = false

    init(name: String, url: URL, started: Date) throws {
        self.name = name
        self.started = started
        writer = try WavWriter(url: url)
        queue = DispatchQueue(label: "mint.recorder.\(name)", qos: .userInitiated)
    }

    /// Mono samples at `rate`, from any thread (copied; the work happens on the track's queue).
    func feed(_ samples: [Float], rate: Double) {
        queue.async { [self] in
            if resampler == nil || resampler!.rate != rate { resampler = Resampler(rate: rate) }
            let out = resampler!.process(samples)
            guard !out.isEmpty else { return }
            // Fell behind the clock by more than half a second (no buffers came): fill with silence.
            let expected = Int64(Date().timeIntervalSince(started) * outRate) - Int64(out.count)
            if expected - writer.frames > Int64(outRate / 2) {
                writer.appendSilence(expected - writer.frames)
            }
            writer.append(out)
            var sum = 0.0
            for s in out { sum += Double(s * s) }
            levelLock.lock()
            sumSquares += sum
            count += out.count
            if sum / Double(out.count) > 1e-8 { everHadSound = true }
            levelLock.unlock()
        }
    }

    /// RMS since the last call.
    func takeLevel() -> Double {
        levelLock.lock()
        defer { levelLock.unlock() }
        let rms = count > 0 ? (sumSquares / Double(count)).squareRoot() : 0
        sumSquares = 0
        count = 0
        return rms
    }

    var frames: Int64 { queue.sync { writer.frames } }

    func finish(padTo total: Int64) {
        queue.sync {
            if total > writer.frames { writer.appendSilence(total - writer.frames) }
            writer.close()
        }
    }

    func drain() { queue.sync {} }
}

// --- System audio: global process tap + private aggregate device --------------------------

@available(macOS 14.2, *)
final class SystemTap {
    private var tapID = AudioObjectID(kAudioObjectUnknown)
    private var aggregateID = AudioObjectID(kAudioObjectUnknown)
    private var procID: AudioDeviceIOProcID?
    private let queue = DispatchQueue(label: "mint.recorder.tap", qos: .userInitiated)
    private var clock: String?                          // the output device the tap keeps time with
    private var id = UUID(), leftOut: [AudioObjectID] = []       // the programs the tap doesn't hear

    private static func about(_ id: UUID, without: [AudioObjectID]) -> CATapDescription {
        let description = CATapDescription(monoGlobalTapButExcludeProcesses: without)
        description.uuid = id
        description.name = "Mint meeting recorder"
        description.isPrivate = true
        description.muteBehavior = .unmuted
        return description
    }
    private static func own() -> [AudioObjectID] { (processObject(pid: getpid()).map { [$0] } ?? []) + soundObjects() }

    /// Mint Sound came or went during the recording: the tap goes on, without it.
    private func leaveOut() {
        let now = Self.own()
        guard tapID != kAudioObjectUnknown, now != leftOut else { return }
        var addr = address(kAudioTapPropertyDescription), description = Self.about(id, without: now)
        let err = withUnsafeMutablePointer(to: &description) {
            AudioObjectSetPropertyData(tapID, &addr, 0, nil, UInt32(MemoryLayout<CATapDescription>.size), $0)
        }
        if err == noErr { leftOut = now }
    }

    /// The output device changed (earbuds in or out): the tap's clock went with it, so make the tap again on the new one.
    func check(into track: Track) {
        guard let output = defaultDevice(input: false), let uid = readString(output, kAudioDevicePropertyDeviceUID),
              uid != clock else { return leaveOut() }
        let had = aggregateID != kAudioObjectUnknown
        stop()
        do {
            try start(into: track)
        } catch {
            clock = nil                                 // (again in two seconds)
            if had { emit(["event": "warning", "message": "system audio lost: \(error); trying again"]) }
        }
    }

    /// Starts the tap; throws a readable message when it cannot.
    func start(into track: Track) throws {
        (id, leftOut) = (UUID(), Self.own())
        let description = Self.about(id, without: leftOut)
        var err = AudioHardwareCreateProcessTap(description, &tapID)
        guard err == noErr else { throw "could not create the audio tap (error \(err))" }

        var addr = address(kAudioTapPropertyFormat)
        var format = AudioStreamBasicDescription()
        var size = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
        err = AudioObjectGetPropertyData(tapID, &addr, 0, nil, &size, &format)
        guard err == noErr, format.mSampleRate > 0 else {
            stop()
            throw "could not read the tap's format (error \(err))"
        }

        // Only the tap in the aggregate (no output sub-device list), so nothing but the tap comes in
        // as input; the output device is the clock.
        var info: [String: Any] = [
            kAudioAggregateDeviceNameKey: "Mint Recorder",
            kAudioAggregateDeviceUIDKey: "mint-recorder-" + UUID().uuidString,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceIsStackedKey: false,
            kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceTapListKey: [[kAudioSubTapDriftCompensationKey: true,
                                               kAudioSubTapUIDKey: description.uuid.uuidString]],
        ]
        if let output = defaultDevice(input: false), let uid = readString(output, kAudioDevicePropertyDeviceUID) {
            info[kAudioAggregateDeviceMainSubDeviceKey] = uid
            clock = uid
        }
        err = AudioHardwareCreateAggregateDevice(info as CFDictionary, &aggregateID)
        guard err == noErr else {
            stop()
            throw "could not create the aggregate device (error \(err))"
        }

        let rate = format.mSampleRate
        let interleaved = format.mFormatFlags & kAudioFormatFlagIsNonInterleaved == 0
        let isFloat = format.mFormatFlags & kAudioFormatFlagIsFloat != 0 && format.mBitsPerChannel == 32
        guard isFloat else {
            stop()
            throw "unexpected tap format (\(format.mBitsPerChannel)-bit, flags \(format.mFormatFlags))"
        }

        err = AudioDeviceCreateIOProcIDWithBlock(&procID, aggregateID, queue) { _, inputData, _, _, _ in
            let buffers = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: inputData))
            var mono: [Float] = []
            for buffer in buffers {
                guard let raw = buffer.mData else { continue }
                let floats = raw.assumingMemoryBound(to: Float.self)
                let perFrame = interleaved ? max(1, Int(buffer.mNumberChannels)) : 1
                let frames = Int(buffer.mDataByteSize) / (4 * perFrame)
                if mono.isEmpty { mono = [Float](repeating: 0, count: frames) }
                let n = min(frames, mono.count)
                let weight = 1 / Float(interleaved ? perFrame : max(1, buffers.count))
                for f in 0..<n {
                    var sum: Float = 0
                    for c in 0..<perFrame { sum += floats[f * perFrame + c] }
                    mono[f] += sum * weight
                }
            }
            if !mono.isEmpty { track.feed(mono, rate: rate) }
        }
        guard err == noErr else {
            stop()
            throw "could not create the I/O proc (error \(err))"
        }
        err = AudioDeviceStart(aggregateID, procID)
        guard err == noErr else {
            stop()
            throw "could not start the tap device (error \(err))"
        }
    }

    func stop() {
        if aggregateID != kAudioObjectUnknown {
            if let procID {
                AudioDeviceStop(aggregateID, procID)
                AudioDeviceDestroyIOProcID(aggregateID, procID)
            }
            procID = nil
            AudioHardwareDestroyAggregateDevice(aggregateID)
            aggregateID = AudioObjectID(kAudioObjectUnknown)
        }
        if tapID != kAudioObjectUnknown {
            AudioHardwareDestroyProcessTap(tapID)
            tapID = AudioObjectID(kAudioObjectUnknown)
        }
        queue.sync {}
    }
}

// --- Microphone: one device, nothing else ---------------------------------------------------

/// How the microphone is picked (see MicChoice.swift), from the command line.
struct MicOptions {
    var chosenUID = ""
    var bluetoothAllowed = false
}

/// Main thread only.
final class MicCapture {
    private let track: Track
    private let options: MicOptions
    private var mic: PlainMic?
    private var device: AudioDeviceID?
    private var other = 0                               // checks in a row that wanted another microphone
    /// Would not open, or opened and gave nothing: left alone until then, four times as long each time.
    private var refused: [AudioDeviceID: (until: Date, times: Int)] = [:]
    private var next: (mic: PlainMic, device: AudioDeviceID, turn: Int, since: Date)?      // opened, not heard from yet
    private var turns = 0
    private let lock = NSLock()
    private var heardAt = Date()                        // these three are written on the audio thread too
    private var heardAny = false
    private var turn = 0                                // which microphone may write: the last one heard from

    init(track: Track, options: MicOptions) {
        self.track = track
        self.options = options
    }

    private func pick() -> AudioDeviceID? {
        var facts = MicFacts<AudioDeviceID>(fallback: defaultDevice(input: true), builtIn: builtInMic(),
                                            bluetoothAllowed: options.bluetoothAllowed)
        if let fallback = facts.fallback, isBluetooth(fallback) {
            facts.fallbackIsBluetooth = true
            // Open here already: then the question is whether anybody else still has a microphone open.
            facts.fallbackInUse = fallback == device ? othersOnMicrophone() : deviceRunningSomewhere(fallback)
        }
        if !options.chosenUID.isEmpty { facts.chosen = inputDevice(uid: options.chosenUID) }
        facts.lidClosed = lidClosed()
        return chooseMic(facts.without(isRefused)) ?? chooseMic(facts)
    }

    private func isRefused(_ device: AudioDeviceID) -> Bool { refused[device].map { $0.until > Date() } ?? false }

    private func refuse(_ device: AudioDeviceID) {
        let times = refused[device]?.times ?? 0
        refused[device] = (Date() + min(3600, 30 * pow(4, Double(times))), times + 1)
    }

    var deviceNamed: String? { device.map(deviceName) }

    func start() throws {
        var problem: Error = "no microphone input"
        for _ in 0..<3 {
            guard let wanted = pick(), !isRefused(wanted) else { break }
            do { return try open(wanted) } catch { problem = error }
        }
        throw problem
    }

    /// The one in use goes on until the new one is heard (`settle`): one that opens and gives nothing costs no sound.
    private func open(_ wanted: AudioDeviceID) throws {
        other = 0
        turns += 1
        let mine = turns
        var rate = 0.0
        do {
            guard let made = PlainMic(device: wanted, heard: { [weak self] samples in
                guard let self else { return }
                self.lock.lock()
                let first = self.turn < mine
                if first { self.turn = mine }
                let current = self.turn == mine
                if current { (self.heardAt, self.heardAny) = (Date(), true) }
                self.lock.unlock()
                if current { self.track.feed(Array(samples), rate: rate) }
                if first { DispatchQueue.main.async { [weak self] in self?.settle() } }
            }) else { throw "it could not be read" }
            rate = made.rate
            if let problem = made.start(onChange: { [weak self] in self?.check() }) { throw problem }
            if mic == nil {
                lock.lock()
                (heardAt, heardAny) = (Date(), false)
                lock.unlock()
                (mic, device) = (made, wanted)
            } else {
                next = (made, wanted, mine, Date())
            }
        } catch {
            refuse(wanted)
            throw error
        }
    }

    /// The new microphone was heard: the one before it can go.
    private func settle() {
        lock.lock()
        let heard = turn
        lock.unlock()
        guard let new = next, heard >= new.turn else { return }
        next = nil
        mic?.stop()
        let before = device
        (mic, device) = (new.mic, new.device)
        if before != new.device {
            emit(["event": "warning", "message": "microphone changed; recording from \(deviceName(new.device)) now"])
        }
    }

    /// Every two seconds, and when another microphone becomes the default: the one in use went away or fell silent, or
    /// the call took or left the headset's. What was missed meanwhile is filled with silence (Track).
    func check() {
        settle()
        if let waiting = next {                         // (earbuds may take a few seconds to begin)
            if Date().timeIntervalSince(waiting.since) < 8 { return }
            next = nil
            waiting.mic.stop()
            refuse(waiting.device)
            return
        }
        lock.lock()
        let quiet = Date().timeIntervalSince(heardAt), gaveNothing = !heardAny
        lock.unlock()
        let alive = mic != nil && quiet < (gaveNothing ? 6 : 3) && device.map(deviceAlive) == true
        if let device {
            if alive, !gaveNothing { refused[device] = nil }
            if !alive, gaveNothing { refuse(device) }           // it opened, and then nothing
        }
        guard let wanted = pick() else { return }
        other = wanted == device ? 0 : other + 1
        if alive && other < 2 { return }                // (two checks: a call that is only testing the microphone)
        do {
            try open(wanted)
        } catch {
            emit(["event": "warning", "message": "\(deviceName(wanted)) could not be opened: \(error)"])
        }
    }

    func stop() {
        next?.mic.stop()
        next = nil
        mic?.stop()
        mic = nil
    }
}

extension String: @retroactive Error {}
