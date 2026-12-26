// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Sound: how loud it is over time, where nobody speaks, and a cleaner, evener copy made with Apple's own voice isolation.

import AVFoundation

enum Peaks {
    static let rate = 100.0

    /// How loud it is (0…1), 100 times a second. nil: it can't be read now.
    static func read(_ url: URL) async -> [Float]? {
        var out: [Float] = [], sum: Float = 0, n = 0
        let each = Int(Pcm.rate / rate)
        do { try await Pcm.read(url, channels: 1) { samples in
            for s in samples {
                sum += s * s
                n += 1
                if n == each { out.append(min(1, (sum / Float(each)).squareRoot() * 2.2)); (sum, n) = (0, 0) }
            }
            return !Task.isCancelled
        } } catch { return nil }
        return out
    }
}

/// Plain samples of a file's sound, 48,000 a second.
enum Pcm {
    static let rate = 48000.0

    static func read(_ url: URL, channels: Int, each: ([Float]) throws -> Bool) async throws {
        let asset = AVURLAsset(url: url)
        let tracks = try await Works.heard(asset)
        guard let track = tracks.first else { throw Trouble("There is no sound in it.") }
        let reader = try AVAssetReader(asset: asset), how: [String: Any] = [AVFormatIDKey: kAudioFormatLinearPCM, AVLinearPCMBitDepthKey: 32, AVLinearPCMIsFloatKey: true, AVLinearPCMIsNonInterleaved: false,
                                                                         AVSampleRateKey: rate, AVNumberOfChannelsKey: channels]
        let out = tracks.count == 1 ? AVAssetReaderTrackOutput(track: track, outputSettings: how) : AVAssetReaderAudioMixOutput(audioTracks: tracks, audioSettings: how)
        out.alwaysCopiesSampleData = false
        reader.add(out)
        guard reader.startReading() else { throw reader.error ?? Trouble("Its sound can't be read.") }
        // sound that begins later than the file does stays where it is
        var first = true
        while let piece = out.copyNextSampleBuffer() {
            if first {
                first = false
                let late = CMSampleBufferGetPresentationTimeStamp(piece).seconds
                if late > 0.001, late < 36000 { var left = Int(late * rate) * channels; while left > 0 { let n = min(left, 96000); if try !each([Float](repeating: 0, count: n)) { reader.cancelReading(); return }; left -= n } }
            }
            guard let block = CMSampleBufferGetDataBuffer(piece) else { continue }
            let bytes = CMBlockBufferGetDataLength(block)
            var samples = [Float](repeating: 0, count: bytes / 4)
            let went = samples.withUnsafeMutableBytes { CMBlockBufferCopyDataBytes(block, atOffset: 0, dataLength: bytes, destination: $0.baseAddress!) }
            guard went == noErr else { continue }
            if try !each(samples) { reader.cancelReading(); return }
        }
        if reader.status == .failed { throw reader.error ?? Trouble("Its sound can't be read.") }
    }

    /// The same sound as a file without loss, for programs that want a file.
    static func write(_ url: URL, to: URL, channels: Int, rate out: Double = rate) async throws {
        let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: rate, channels: AVAudioChannelCount(channels), interleaved: true)!
        let file = try AVAudioFile(forWriting: to, settings: [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: rate, AVNumberOfChannelsKey: channels, AVLinearPCMBitDepthKey: 16, AVLinearPCMIsFloatKey: false],
                                   commonFormat: .pcmFormatFloat32, interleaved: true)
        try await read(url, channels: channels) { samples in
            guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(samples.count / channels)) else { return false }
            buffer.frameLength = buffer.frameCapacity
            samples.withUnsafeBufferPointer { buffer.floatChannelData![0].update(from: $0.baseAddress!, count: samples.count) }
            try file.write(from: buffer)
            return !Task.isCancelled
        }
        try Task.checkCancellation()
    }
}

enum Pauses {
    /// Where nobody speaks for at least `least` seconds. `room`: how much of the quiet stays on either side.
    static func find(_ peaks: [Float], least: Double = 0.7, room: Double = 0.14) -> [Stretch] {
        guard peaks.count > 50 else { return [] }
        let loud = peaks.map { 20 * log10(max($0, 1e-5)) }, sorted = loud.sorted()
        let floor = sorted[sorted.count / 10], voice = sorted[min(sorted.count - 1, sorted.count * 93 / 100)]
        guard voice > -50 else { return [] }                         // (nobody speaks at all)
        guard voice - floor > 9 else { return [] }                   // (music, or noise as loud as the voice: nothing to tell them apart by)
        let edge = min(voice - 13, max(voice - 32, floor + (voice - floor) * 0.33))
        var out: [Stretch] = [], from: Int?
        func end(_ to: Int) {
            guard let start = from else { return }
            from = nil
            let a = Double(start) / Peaks.rate + (start == 0 ? 0 : room), b = Double(to) / Peaks.rate - (to == loud.count ? 0 : room)
            if Double(to - start) / Peaks.rate >= least, b - a > 0.1 { out.append(a...b) }
        }
        var over = 0
        for n in loud.indices {
            if loud[n] < edge { over = 0; if from == nil { from = n } }
            else { over += 1; if over >= 4 { end(n - 3) } }              // (a click of the mouse is no voice)
        }
        end(loud.count)
        return out
    }

    /// Where there is nothing to hear at all (the Mac's own sound: a video that plays is no pause). What isn't there is silent.
    static func silent(_ peaks: [Float], length: Double, least: Double) -> [Stretch] {
        var out: [Stretch] = [], from = 0.0
        for (n, loud) in peaks.enumerated() where loud > 0.008 {
            let at = Double(n) / Peaks.rate
            if at - from >= least { out.append(from...at) }
            from = at + 1 / Peaks.rate
        }
        if length - from >= least { out.append(from...length) }
        return out
    }

    /// What is in both.
    static func both(_ a: [Stretch], _ b: [Stretch], least: Double) -> [Stretch] {
        var out: [Stretch] = []
        for one in a { for two in b {
            let from = max(one.lowerBound, two.lowerBound), to = min(one.upperBound, two.upperBound)
            if to - from >= least { out.append(from...to) }
        } }
        return out.sorted { $0.lowerBound < $1.lowerBound }
    }
}

enum VoiceWork {
    /// A copy with less noise and an even loudness. As long as the original, to the sample.
    static func make(_ url: URL, to: URL, clean: Bool, even: Bool, far: @escaping (Double) -> Void = { _ in }) async throws {
        let raw = to.deletingLastPathComponent().appendingPathComponent("raw-\(UUID().uuidString).wav")
        defer { try? FileManager.default.removeItem(at: raw) }
        try await Pcm.write(url, to: raw, channels: 1)
        let part = to.deletingLastPathComponent().appendingPathComponent("part-\(UUID().uuidString).wav")
        defer { try? FileManager.default.removeItem(at: part) }
        if clean { try isolate(raw, to: part) { far($0 * 0.7) } } else { try FileManager.default.copyItem(at: raw, to: part) }
        try level(part, to: to, even: even)
        far(1)
    }

    private static func isolate(_ from: URL, to: URL, far: (Double) -> Void) throws {
        let file = try AVAudioFile(forReading: from), format = file.processingFormat, length = file.length
        let about = AudioComponentDescription(componentType: kAudioUnitType_Effect, componentSubType: kAudioUnitSubType_AUSoundIsolation, componentManufacturer: kAudioUnitManufacturer_Apple, componentFlags: 0, componentFlagsMask: 0)
        let engine = AVAudioEngine(), player = AVAudioPlayerNode(), effect = AVAudioUnitEffect(audioComponentDescription: about)
        engine.attach(player)
        engine.attach(effect)
        engine.connect(player, to: effect, format: format)
        engine.connect(effect, to: engine.mainMixerNode, format: format)
        try engine.enableManualRenderingMode(.offline, format: format, maximumFrameCount: 4096)
        // (a little of the room stays: without any it sounds like a telephone)
        effect.auAudioUnit.parameterTree?.allParameters.first { $0.address == 0 }?.value = 94
        try engine.start()
        defer { engine.stop() }
        player.scheduleFile(file, at: nil)
        player.play()
        let out = try AVAudioFile(forWriting: to, settings: file.fileFormat.settings, commonFormat: .pcmFormatFloat32, interleaved: false)
        var late = AVAudioFramePosition((effect.auAudioUnit.latency * format.sampleRate).rounded()), wrote: AVAudioFramePosition = 0
        guard let buffer = AVAudioPCMBuffer(pcmFormat: engine.manualRenderingFormat, frameCapacity: 4096) else { throw Trouble("There is not enough memory.") }
        while wrote < length {
            try Task.checkCancellation()
            switch try engine.renderOffline(4096, to: buffer) {
            case .success:
                let skip = min(late, AVAudioFramePosition(buffer.frameLength))
                late -= skip
                let use = min(length - wrote, AVAudioFramePosition(buffer.frameLength) - skip)
                guard use > 0 else { continue }
                if skip > 0, let data = buffer.floatChannelData { for c in 0..<Int(format.channelCount) { memmove(data[c], data[c] + Int(skip), Int(use) * 4) } }
                buffer.frameLength = AVAudioFrameCount(use)
                try out.write(from: buffer)
                wrote += use
                far(Double(wrote) / Double(max(1, length)))
            case .insufficientDataFromInputNode, .cannotDoInCurrentContext: continue
            default: throw Trouble("The sound couldn't be cleaned.")
            }
        }
    }

    private static func level(_ from: URL, to: URL, even: Bool) throws {
        let file = try AVAudioFile(forReading: from), format = file.processingFormat, block = Int(format.sampleRate * 0.1)
        guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(block)) else { throw Trouble("There is not enough memory.") }
        var gains: [Float] = []
        if even {
            var power: [Double] = []
            while file.framePosition < file.length {
                try file.read(into: buffer, frameCount: AVAudioFrameCount(block))
                guard buffer.frameLength > 0, let data = buffer.floatChannelData?[0] else { break }
                var sum = 0.0
                for i in 0..<Int(buffer.frameLength) { sum += Double(data[i] * data[i]) }
                power.append(sum / Double(buffer.frameLength))
            }
            file.framePosition = 0
            gains = ride(power)
        }
        let out = try AVAudioFile(forWriting: to, settings: file.fileFormat.settings, commonFormat: .pcmFormatFloat32, interleaved: false)
        var n = 0, now = gains.first ?? 1
        while file.framePosition < file.length {
            try Task.checkCancellation()
            try file.read(into: buffer, frameCount: AVAudioFrameCount(block))
            guard buffer.frameLength > 0, let data = buffer.floatChannelData?[0] else { break }
            if even {
                let next = gains.indices.contains(n) ? gains[n] : now, count = Int(buffer.frameLength)
                for i in 0..<count {
                    let x = data[i] * (now + (next - now) * Float(i) / Float(count)), size = abs(x)
                    data[i] = size > 0.7 ? (x < 0 ? -1 : 1) * (0.7 + 0.27 * tanh((size - 0.7) / 0.27)) : x        // (never over full scale)
                }
                now = next
                n += 1
            }
            try out.write(from: buffer)
        }
    }

    /// How much louder each tenth of a second must be: one amount for all of it, and a little more where the voice is quieter.
    static func ride(_ power: [Double]) -> [Float] {
        func db(_ p: Double) -> Double { 10 * log10(max(p, 1e-12)) }
        let loud = power.filter { db($0) > -60 }
        guard !loud.isEmpty else { return power.map { _ in 1 } }
        let gate = db(loud.reduce(0, +) / Double(loud.count)) - 12, voiced = loud.filter { db($0) > gate }
        let all = db(voiced.reduce(0, +) / Double(max(1, voiced.count))), base = min(26, max(-12, -18 - all))
        var out: [Float] = [], smooth = 0.0
        for n in power.indices {
            var sum = 0.0, count = 0.0
            for m in max(0, n - 12)...min(power.count - 1, n + 12) where db(power[m]) > gate { sum += power[m]; count += 1 }
            let extra = count > 2 ? min(7, max(-7, (all - db(sum / count)) * 0.6)) : smooth
            smooth += (extra - smooth) * 0.25
            out.append(Float(pow(10, (base + smooth) / 20)))
        }
        return out
    }
}
