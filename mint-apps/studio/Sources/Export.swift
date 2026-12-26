// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Writes the finished file: a video, a GIF, a picture, a sound or the captions. Never over a file that is there.

import AVFoundation
import CoreImage
import ImageIO
import UniformTypeIdentifiers

struct Wish: Equatable {
    var kind = "video"              // video | gif | picture | sound | captions
    var short = 1080                // pixels of the shorter side; 0: as many as there are
    var rate = 60
    var quality = "good"            // small | good | best | fit
    var megabytes = 25.0            // for fit
    var small = true                // H.265: half the size, not for very old devices
    var clear = false               // a video whose background can be seen through

    var ending: String {
        switch kind {
        case "gif": return "gif"
        case "picture": return "png"
        case "sound": return "m4a"
        case "captions": return "srt"
        default: return clear ? "mov" : "mp4"
        }
    }

    static func size(_ project: Project, _ wish: Wish) -> CGSize {
        let own = Plan.natural(project), side = min(own.width, own.height)
        if wish.kind == "picture" { return Plan.size(project, short: wish.short == 0 ? nil : CGFloat(wish.short), most: 12000) }
        if wish.kind == "gif" { return Plan.size(project, short: min(side, CGFloat(wish.short == 0 ? 600 : wish.short)), most: 1280) }
        // (a small video isn't blown up more than twice)
        let asked = wish.short == 0 ? side : min(CGFloat(wish.short), side * 2), whole = Plan.size(project, short: wish.short == 0 ? nil : asked)
        guard wish.quality == "fit", !wish.clear else { return whole }
        // (a large picture with too few bits is mud: a smaller one looks better)
        let room = bits(whole, wish, length: project.long)
        for short in [asked, 1440, 1080, 720, 540, 360] where short <= asked {
            let size = Plan.size(project, short: short)
            if room >= size.width * size.height * wish.pace * 0.022 { return size }
        }
        return Plan.size(project, short: min(asked, 270))
    }
    /// Twice the frames isn't twice the work: they are alike.
    private var pace: Double { pow(Double(rate) / 30, 0.6) * 30 }

    /// How the sound is written. When a long video has to fit in a small file, its sound gets smaller too.
    func sound(_ length: Double) -> (rate: Double, channels: Int, bits: Int) {
        guard kind == "video", quality == "fit" else { return (48000, 2, 160_000) }
        let all = megabytes * 8_000_000 * 0.94 / max(length, 0.5)
        return all > 700_000 ? (48000, 2, 128_000) : all > 260_000 ? (48000, 2, 64_000) : (24000, 1, 24_000)
    }

    static func bits(_ size: CGSize, _ wish: Wish, length: Double) -> Double {
        if wish.quality == "fit" {
            var best = wish
            best.quality = "best"
            // (never more than looks better)
            return min(bits(size, best, length: length), max(40_000, wish.megabytes * 8_000_000 * 0.94 / max(length, 0.5) - Double(wish.sound(length).bits)))
        }
        let each = wish.quality == "best" ? 0.17 : wish.quality == "small" ? 0.035 : 0.085
        return min(120_000_000, max(400_000, size.width * size.height * wish.pace * each * (wish.small ? 0.62 : 1)))
    }

    /// About how large the file gets, in MB.
    static func megabytes(_ project: Project, _ wish: Wish) -> Double {
        let long = project.long
        if wish.kind == "sound" { return long * 160_000 / 8_000_000 }
        if wish.kind == "video" { return (bits(size(project, wish), wish, length: long) * (wish.quality == "fit" ? 1 : 0.75) + Double(wish.sound(long).bits)) * long / 8_000_000 }
        return 0
    }
    /// It is too long to get as small as was asked for.
    static func isTooLong(_ project: Project, _ wish: Wish) -> Bool { wish.kind == "video" && wish.quality == "fit" && !wish.clear && megabytes(project, wish) > wish.megabytes }
}

enum Export {
    /// A name nobody has yet: Film.mp4, Film 2.mp4 …
    static func free(_ folder: URL, _ name: String, _ ending: String) -> URL {
        var clean = name.map { "/:\\\0\n".contains($0) ? "-" : String($0) }.joined().trimmingCharacters(in: .whitespacesAndNewlines)
        while clean.hasPrefix(".") { clean.removeFirst() }
        while clean.utf8.count > 200 { clean.removeLast() }
        if clean.isEmpty { clean = "Mint Studio" }
        var url = folder.appendingPathComponent("\(clean).\(ending)"), n = 2
        while (try? url.checkResourceIsReachable()) == true || (try? FileManager.default.destinationOfSymbolicLink(atPath: url.path)) != nil { url = folder.appendingPathComponent("\(clean) \(n).\(ending)"); n += 1 }
        return url
    }

    /// Everything into a folder; gives the file. `at`: the moment for a picture.
    static func run(_ project: Project, _ stuff: Stuff, _ wish: Wish, into folder: URL, at: Double = 0, far: @escaping @Sendable (Double) -> Void) async throws -> URL {
        guard !project.clips.isEmpty else { throw Trouble("There is nothing in it yet.") }
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        // (in a folder of its own: what the writer leaves beside it when it is stopped goes too)
        let desk = folder.appendingPathComponent(".\(UUID().uuidString)", isDirectory: true), part = desk.appendingPathComponent("part.\(wish.ending)")
        try FileManager.default.createDirectory(at: desk, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: desk) }
        switch wish.kind {
        case "captions":
            let text = srt(project)
            guard !text.isEmpty else { throw Trouble("There are no words yet. Make captions first.") }
            try text.write(to: part, atomically: true, encoding: .utf8)
        case "picture": try await picture(project, stuff, Wish.size(project, wish), at: at, to: part)
        case "sound": try await film(project, stuff, wish, to: part, sees: false, far: far)
        case "gif": try await gif(project, stuff, wish, to: part, far: far)
        default: try await film(project, stuff, wish, to: part, sees: true, far: far)
        }
        try Task.checkCancellation()
        for _ in 0..<50 {
            let to = free(folder, project.name, wish.ending)
            // (moving never replaces, so two that finish together don't meet)
            do { try FileManager.default.moveItem(at: part, to: to); return to } catch let error as CocoaError where error.code == .fileWriteFileExists { continue }
        }
        throw Trouble("The file couldn't be saved.")
    }

    // --- a picture

    /// One frame, drawn as large as wanted.
    static func still(_ project: Project, _ stuff: Stuff, _ size: CGSize, at: Double) async throws -> CGImage {
        let scene = Scene(project, stuff, size: size)
        var main: CIImage?, person: CIImage?
        if let (_, source, moment) = scene.spot(at), source.kind == "video" || source.kind == "screen" {
            main = try await frame(stuff.url(source.file), moment)
            if project.bubble.show, let side = source.camera { person = try? await frame(stuff.url(side.file), moment - side.late) }
        }
        return try shot(scene.draw(at, main: main, person: person, cutter: Cutter(Painter.context)), size)
    }

    static func shot(_ image: CIImage, _ size: CGSize) throws -> CGImage {
        guard let made = Painter.context.createCGImage(image, from: CGRect(origin: .zero, size: size), format: .BGRA8, colorSpace: nil)?.copy(colorSpace: Paint.space) else { throw Trouble("The picture couldn't be made.") }
        return made
    }

    /// A frame as it is in the file: not turned.
    static func frame(_ url: URL, _ moment: Double) async throws -> CIImage {
        guard FileManager.default.fileExists(atPath: url.path) else { throw Trouble("“\(url.lastPathComponent)” isn't where it was. Put it back, or remove it here.") }
        let make = AVAssetImageGenerator(asset: AVURLAsset(url: url))
        (make.requestedTimeToleranceBefore, make.requestedTimeToleranceAfter, make.appliesPreferredTrackTransform) = (.zero, .zero, false)
        let made: CGImage
        do { made = try await make.image(at: Movie.time(moment)).image } catch {       // (the last moment may be just after the last frame)
            (make.requestedTimeToleranceBefore, make.requestedTimeToleranceAfter) = (.positiveInfinity, .positiveInfinity)
            made = try await make.image(at: Movie.time(moment)).image
        }
        return Paint.image(Paint.draw(made.width, made.height) { $0.draw(made, in: CGRect(x: 0, y: 0, width: made.width, height: made.height)) })
    }

    private static func picture(_ project: Project, _ stuff: Stuff, _ size: CGSize, at: Double, to: URL) async throws {
        let made = try await still(project, stuff, size, at: at)
        // in the colours every program understands
        guard let space = CGColorSpace(name: CGColorSpace.sRGB), let context = CGContext(data: nil, width: made.width, height: made.height, bitsPerComponent: 8, bytesPerRow: 0, space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { throw Trouble("There is not enough memory.") }
        context.draw(made, in: CGRect(x: 0, y: 0, width: made.width, height: made.height))
        guard let file = CGImageDestinationCreateWithURL(to as CFURL, UTType.png.identifier as CFString, 1, nil), let whole = context.makeImage() else { throw Trouble("The picture couldn't be saved.") }
        CGImageDestinationAddImage(file, whole, nil)
        guard CGImageDestinationFinalize(file) else { throw Trouble("The picture couldn't be saved.") }
    }

    // --- a video, or only its sound

    private static func film(_ project: Project, _ stuff: Stuff, _ wish: Wish, to: URL, sees: Bool, far: @escaping @Sendable (Double) -> Void) async throws {
        let movie = try await Movie.make(project, stuff), size = Wish.size(project, wish), long = movie.length.seconds
        guard long > 0 else { throw Trouble("There is nothing in it yet.") }
        let reader = try AVAssetReader(asset: movie.asset), writer = try AVAssetWriter(outputURL: to, fileType: !sees ? .m4a : wish.clear ? .mov : .mp4)
        reader.timeRange = CMTimeRange(start: .zero, duration: movie.length)
        writer.shouldOptimizeForNetworkUse = true
        var jobs: [(AVAssetWriterInput, AVAssetReaderOutput)] = []
        if sees {
            let out = AVAssetReaderVideoCompositionOutput(videoTracks: try await movie.asset.loadTracks(withMediaType: .video), videoSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA])
            out.videoComposition = movie.look(Live(Scene(project, stuff, size: size)), size: size, rate: Double(wish.rate))
            out.alwaysCopiesSampleData = false
            reader.add(out)
            let modern = wish.small || max(size.width, size.height) > 4096 || min(size.width, size.height) > 2304
            var how: [String: Any] = [AVVideoWidthKey: Int(size.width), AVVideoHeightKey: Int(size.height),
                                      AVVideoColorPropertiesKey: [AVVideoColorPrimariesKey: AVVideoColorPrimaries_ITU_R_709_2, AVVideoTransferFunctionKey: AVVideoTransferFunction_ITU_R_709_2, AVVideoYCbCrMatrixKey: AVVideoYCbCrMatrix_ITU_R_709_2]]
            let bits = Wish.bits(size, wish, length: long)
            var press: [String: Any] = [AVVideoAverageBitRateKey: Int(bits), AVVideoExpectedSourceFrameRateKey: wish.rate, AVVideoMaxKeyFrameIntervalDurationKey: 2]
            if wish.clear { how[AVVideoCodecKey] = AVVideoCodecType.hevcWithAlpha } else {
                how[AVVideoCodecKey] = modern ? AVVideoCodecType.hevc : AVVideoCodecType.h264
                if !modern { press[AVVideoProfileLevelKey] = AVVideoProfileLevelH264HighAutoLevel }
                if wish.quality == "fit" { press["DataRateLimits"] = [bits * 1.25 / 8, 1] }
            }
            how[AVVideoCompressionPropertiesKey] = press
            let input = AVAssetWriterInput(mediaType: .video, outputSettings: how)
            input.expectsMediaDataInRealTime = false
            writer.add(input)
            jobs.append((input, out))
        }
        let sounds = try await movie.asset.loadTracks(withMediaType: .audio)
        if !sounds.isEmpty {
            let out = AVAssetReaderAudioMixOutput(audioTracks: sounds, audioSettings: [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 48000, AVNumberOfChannelsKey: 2, AVLinearPCMBitDepthKey: 32, AVLinearPCMIsFloatKey: true, AVLinearPCMIsNonInterleaved: false])
            out.audioMix = movie.mix
            out.audioTimePitchAlgorithm = .spectral
            reader.add(out)
            let sound = wish.sound(long)
            let input = AVAssetWriterInput(mediaType: .audio, outputSettings: [AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: sound.rate, AVNumberOfChannelsKey: sound.channels, AVEncoderBitRateKey: sound.bits])
            writer.add(input)
            jobs.append((input, out))
        } else if !sees { throw Trouble("There is no sound in it.") }
        guard reader.startReading() else { throw reader.error ?? Trouble("The video can't be read.") }
        guard writer.startWriting() else { throw writer.error ?? Trouble("The file can't be written here.") }
        writer.startSession(atSourceTime: .zero)
        let (last, told, group) = (long, Told(far), Feeds(jobs.count))
        await withTaskCancellationHandler {
            await withTaskGroup(of: Void.self) { tasks in
                for (n, job) in jobs.enumerated() { tasks.addTask { await feed(job.0, job.1, n, group, until: sees ? nil : long, reader) { if n == 0 { told.say(min(0.99, $0 / last)) } } } }
            }
        } onCancel: { group.halt(); reader.cancelReading() }
        if Task.isCancelled { writer.cancelWriting(); throw CancellationError() }
        if reader.status == .failed { writer.cancelWriting(); throw reader.error ?? Trouble("The video can't be read.") }
        writer.endSession(atSourceTime: movie.length)          // (sound that was stretched may go on for a moment)
        await writer.finishWriting()
        guard writer.status == .completed else { throw writer.error ?? Trouble("The file couldn't be written.") }
        far(1)
    }

    /// Not more often than there is something to see.
    private final class Told: @unchecked Sendable {
        private var last = -1.0
        private let far: @Sendable (Double) -> Void
        init(_ far: @escaping @Sendable (Double) -> Void) { self.far = far }
        func say(_ part: Double) { if part - last > 0.004 { last = part; far(part) } }
    }

    /// Picture and sound are written side by side. When one can't be (a full disk), the other is never asked for more, so both end.
    private final class Feeds: @unchecked Sendable {
        private let lock = NSLock()
        private var ends: [Int: () -> Void] = [:], isOver = false, halted = false
        init(_ count: Int) {}
        /// The user pressed Stop.
        func halt() { lock.lock(); halted = true; lock.unlock() }
        var isHalted: Bool { lock.lock(); defer { lock.unlock() }; return halted }
        func begin(_ n: Int, _ end: @escaping () -> Void) { lock.lock(); let late = isOver; if !late { ends[n] = end }; lock.unlock(); if late { end() } }
        /// `all`: something went wrong.
        func end(_ n: Int, all: Bool) {
            lock.lock()
            let told = all ? Array(ends.values) : ends[n].map { [$0] } ?? []
            if all { isOver = true; ends = [:] } else { ends[n] = nil }
            lock.unlock()
            told.forEach { $0() }
        }
    }

    /// `until`: a sound goes on that long, in silence if nothing else is there.
    private static func feed(_ input: AVAssetWriterInput, _ from: AVAssetReaderOutput, _ n: Int, _ feeds: Feeds, until: Double?, _ reader: AVAssetReader, _ at: @escaping (Double) -> Void) async {
        await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
            var over = false, last: CMSampleBuffer?, wrote = 0
            feeds.begin(n) { done.resume() }
            input.requestMediaDataWhenReady(on: DispatchQueue(label: "studio.export.\(n)", qos: .userInitiated)) {
                while input.isReadyForMoreMediaData, !over {
                    let more: Bool? = autoreleasepool {
                        if let piece = from.copyNextSampleBuffer() {
                            let begins = CMSampleBufferGetPresentationTimeStamp(piece).seconds
                            at(begins)
                            if until != nil { last = piece; wrote = Int((begins * 48000).rounded()) + CMSampleBufferGetNumSamples(piece) }
                            return input.append(piece) ? true : nil
                        }
                        guard let until, let last, !feeds.isHalted, reader.status != .failed else { return false }          // (stopped: no silence instead)
                        let left = min(48000, Int((until * 48000).rounded()) - wrote)
                        guard left > 0, let quiet = Tape.silence(left, like: last, at: wrote) else { return false }
                        wrote += left
                        return input.append(quiet) ? true : nil
                    }
                    if more != true { over = true; input.markAsFinished(); feeds.end(n, all: more == nil) }
                }
            }
        }
    }

    // --- a GIF

    private static func gif(_ project: Project, _ stuff: Stuff, _ wish: Wish, to: URL, far: @escaping @Sendable (Double) -> Void) async throws {
        let movie = try await Movie.make(project, stuff), size = Wish.size(project, wish), rate = Double(min(25, max(5, wish.rate)))
        let reader = try AVAssetReader(asset: movie.asset), out = AVAssetReaderVideoCompositionOutput(videoTracks: try await movie.asset.loadTracks(withMediaType: .video), videoSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA])
        out.videoComposition = movie.look(Live(Scene(project, stuff, size: size)), size: size, rate: rate)
        reader.add(out)
        guard reader.startReading() else { throw reader.error ?? Trouble("The video can't be read.") }
        guard let file = CGImageDestinationCreateWithURL(to as CFURL, UTType.gif.identifier as CFString, Int((movie.length.seconds * rate).rounded(.up)) + 1, nil) else { throw Trouble("The file can't be written here.") }
        CGImageDestinationSetProperties(file, [kCGImagePropertyGIFDictionary: [kCGImagePropertyGIFLoopCount: 0]] as CFDictionary)
        // (a GIF counts in hundredths of a second)
        var last: Double?, waiting: CGImage?, count = 0
        func add(_ image: CGImage, _ long: Double) {
            CGImageDestinationAddImage(file, image, [kCGImagePropertyGIFDictionary: [kCGImagePropertyGIFDelayTime: long, kCGImagePropertyGIFUnclampedDelayTime: long]] as CFDictionary)
            count += 1
        }
        while let piece = out.copyNextSampleBuffer() {
            if Task.isCancelled { reader.cancelReading(); throw CancellationError() }
            try autoreleasepool {
                guard let buffer = CMSampleBufferGetImageBuffer(piece) else { return }
                let at = CMSampleBufferGetPresentationTimeStamp(piece).seconds
                let image = try shot(CIImage(cvPixelBuffer: buffer, options: [.colorSpace: NSNull()]), size)
                if let waiting, let last { add(waiting, max(0.02, ((at * 100).rounded() - (last * 100).rounded()) / 100)) }
                (waiting, last) = (image, at)
                far(min(0.9, at / movie.length.seconds * 0.9))
            }
        }
        if reader.status == .failed { throw reader.error ?? Trouble("The video can't be read.") }
        if let waiting { add(waiting, (100 / rate).rounded() / 100) }
        guard count > 0, CGImageDestinationFinalize(file) else { throw Trouble("The GIF couldn't be saved.") }
        far(1)
    }

    // --- captions

    static func srt(_ project: Project) -> String {
        var asked = project
        asked.lines.show = true
        func stamp(_ t: Double) -> String { let ms = Int((max(0, t) * 1000).rounded()); return String(format: "%02d:%02d:%02d,%03d", ms / 3_600_000, ms / 60000 % 60, ms / 1000 % 60, ms % 1000) }
        return Scene.lines(asked, wide: 1000, size: 48).enumerated().map { n, line in "\(n + 1)\n\(stamp(line.from)) --> \(stamp(line.to))\n\(line.words.map(\.text).joined(separator: " "))\n" }.joined(separator: "\n")
    }
}
