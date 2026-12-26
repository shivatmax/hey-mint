// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// A video: its pictures, the preview with the marks, and the new video. The preview and the new video are made by the same code.

import AVFoundation
import AppKit
import CoreImage

final class Clip: @unchecked Sendable {
    let url: URL, asset: AVURLAsset, size: CGSize, plain: CGSize, seconds: Double, frame: Double, sounds: Bool
    private let video: AVAssetTrack, turn: CGAffineTransform, audio: [(track: AVAssetTrack, range: CMTimeRange)], seen: [(stored: CGSize, part: CGRect)]
    private let stills: AVAssetImageGenerator, quick: AVAssetImageGenerator

    struct Wrong: Error { let words: String }

    private init(_ url: URL, _ asset: AVURLAsset, _ video: AVAssetTrack, _ turn: CGAffineTransform, _ audio: [(track: AVAssetTrack, range: CMTimeRange)], size: CGSize, plain: CGSize, seen: [(stored: CGSize, part: CGRect)], seconds: Double, rate: Double) {
        (self.plain, self.seen) = (plain, seen)
        (self.url, self.asset, self.video, self.turn, self.audio, self.size, self.seconds) = (url, asset, video, turn, audio, size, seconds)
        frame = 1 / (rate > 1 ? min(rate, 240) : 30)
        sounds = !audio.isEmpty
        stills = AVAssetImageGenerator(asset: asset)
        quick = AVAssetImageGenerator(asset: asset)
        for (maker, apart) in [(stills, CMTime.zero), (quick, CMTime(seconds: 0.15, preferredTimescale: 600))] {
            maker.appliesPreferredTrackTransform = true
            maker.requestedTimeToleranceBefore = apart
            maker.requestedTimeToleranceAfter = apart
        }
        quick.maximumSize = CGSize(width: 1280, height: 1280)
    }

    static func open(_ url: URL) async throws -> Clip {
        let asset = AVURLAsset(url: url, options: [AVURLAssetPreferPreciseDurationAndTimingKey: true])
        let sorry = Wrong(words: "This video can't be opened here. Mint Video can turn it into one that can")
        guard let video = try? await asset.loadTracks(withMediaType: .video).first else { throw sorry }
        guard let (turn, plain, rate, range) = try? await video.load(.preferredTransform, .naturalSize, .nominalFrameRate, .timeRange), let kinds = try? await video.load(.formatDescriptions),
              try await asset.load(.isPlayable) else { throw sorry }
        if (try? await asset.load(.hasProtectedContent)) == true { throw Wrong(words: "This video is protected against copying") }
        var audio: [(track: AVAssetTrack, range: CMTimeRange)] = []
        for track in (try? await asset.loadTracks(withMediaType: .audio)) ?? [] {
            if let range = try? await track.load(.timeRange) { audio.append((track, range)) }
        }
        let seen = kinds.map { kind in
            let stored = CMVideoFormatDescriptionGetDimensions(kind)
            return (stored: CGSize(width: Int(stored.width), height: Int(stored.height)), part: CMVideoFormatDescriptionGetCleanAperture(kind, originIsAtTopLeft: false))
        }
        let big = CGRect(origin: .zero, size: plain).applying(turn).size
        let long = range.end.seconds                         // (as long as its picture is)
        guard long.isFinite, long > 0, abs(big.width) >= 2, abs(big.height) >= 2 else { throw sorry }
        return Clip(url, asset, video, turn, audio, size: CGSize(width: abs(big.width).rounded(), height: abs(big.height).rounded()), plain: plain, seen: seen, seconds: long, rate: Double(rate))
    }

    /// The last time that still has a picture.
    var last: Double { max(0, seconds - frame) }

    static func time(_ seconds: Double) -> CMTime { CMTime(seconds: seconds, preferredTimescale: 60000) }

    // --- pictures of it

    /// `quickly`: about there, and not so big; while a hand is moving.
    func still(_ time: Double, quickly: Bool = false) async -> CGImage? {
        let maker = quickly ? quick : stills
        if let made = try? await maker.image(at: Clip.time(min(max(time, 0), last))).image { return made }
        return try? await quick.image(at: Clip.time(min(max(time, 0), last))).image
    }

    func strip(_ count: Int, high: CGFloat) async -> [CGImage] {
        let maker = AVAssetImageGenerator(asset: asset)
        maker.appliesPreferredTrackTransform = true
        maker.maximumSize = CGSize(width: 0, height: high)
        var out: [CGImage] = []
        for n in 0..<max(1, count) {
            if Task.isCancelled { return out }
            if let made = try? await maker.image(at: Clip.time(seconds * (Double(n) + 0.5) / Double(max(1, count)))).image { out.append(made) }
        }
        return out
    }

    // --- the new video

    /// Cut, and standing still where it should.
    func cut(_ times: Times) throws -> AVMutableComposition {
        let made = AVMutableComposition()
        guard let picture = made.addMutableTrack(withMediaType: .video, preferredTrackID: kCMPersistentTrackID_Invalid) else { throw Wrong(words: "This video can't be changed") }
        let voices = audio.compactMap { voice in made.addMutableTrack(withMediaType: .audio, preferredTrackID: kCMPersistentTrackID_Invalid).map { (voice, $0) } }
        var here = times.from, there = CMTime.zero
        func go(to next: Double) throws {
            guard next - here > 0.0005 else { return }
            let part = CMTimeRange(start: Clip.time(here), end: Clip.time(next))
            try picture.insertTimeRange(part, of: video, at: there)
            // A sound that is shorter than the picture is no reason to stop.
            for (from, to) in voices {
                let real = part.intersection(from.range)
                if real.duration > .zero { try to.insertTimeRange(real, of: from.track, at: there + (real.start - part.start)) }
            }
            there = there + part.duration
            here = next
        }
        for hold in times.holds {
            try go(to: hold.at)
            let one = CMTimeRange(start: Clip.time(min(hold.at, last)), duration: CMTime(value: 60, timescale: 60000))
            try picture.insertTimeRange(one, of: video, at: there)
            picture.scaleTimeRange(CMTimeRange(start: there, duration: one.duration), toDuration: Clip.time(hold.long))
            there = there + Clip.time(hold.long)
        }
        try go(to: times.to)
        picture.preferredTransform = turn
        return made
    }

    /// The longest side a new video has: more can't be played everywhere.
    static let most: CGFloat = 3840

    /// How big the new video is, and how much of its size is left. Sides are even: the format wants that.
    static func shape(_ size: CGSize, crop: CGRect?) -> (part: CGRect, out: CGSize, scale: CGFloat) {
        let all = CGRect(origin: .zero, size: size), part = (crop ?? all).integral.intersection(all)
        let scale = min(1, most / max(part.width, part.height, 1))
        func even(_ side: CGFloat) -> CGFloat { max(16, (side * scale / 2).rounded(.down) * 2) }
        return (part, CGSize(width: even(part.width), height: even(part.height)), scale)
    }

    func film(_ made: AVComposition, _ times: Times, _ sheet: Sheet, moves: Bool) -> AVVideoComposition {
        let (part, out, _) = Clip.shape(size, crop: sheet.crop), high = size.height
        let film = AVMutableVideoComposition(), order = Order()
        order.timeRange = CMTimeRange(start: .zero, duration: made.duration)
        order.track = made.tracks(withMediaType: .video).first?.trackID ?? kCMPersistentTrackID_Invalid
        order.requiredSourceTrackIDs = [NSNumber(value: order.track)]
        (order.plain, order.seen) = (plain, seen)
        order.brush = Brush(size, times, sheet.marks, moves: moves)
        // From the way the camera was held to upright, counted from below, as Core Image does.
        let lying = CGRect(origin: .zero, size: plain).applying(turn)
        order.upright = CGAffineTransform(a: 1, b: 0, c: 0, d: -1, tx: 0, ty: plain.height).concatenating(turn)
            .concatenating(CGAffineTransform(translationX: -lying.minX, y: -lying.minY)).concatenating(CGAffineTransform(a: 1, b: 0, c: 0, d: -1, tx: 0, ty: high))
        order.place = CGAffineTransform(translationX: -part.minX, y: -(high - part.maxY)).concatenating(CGAffineTransform(scaleX: out.width / part.width, y: out.height / part.height))
        order.out = CGRect(origin: .zero, size: out)
        film.customVideoCompositorClass = Weaver.self
        film.instructions = [order]
        film.renderSize = out
        film.frameDuration = Clip.time(max(frame, 1.0 / 60))
        film.colorPrimaries = AVVideoColorPrimaries_ITU_R_709_2
        film.colorTransferFunction = AVVideoTransferFunction_ITU_R_709_2
        film.colorYCbCrMatrix = AVVideoYCbCrMatrix_ITU_R_709_2
        return film
    }

    /// What `Weaver` has to do.
    private final class Order: NSObject, AVVideoCompositionInstructionProtocol, @unchecked Sendable {
        var timeRange = CMTimeRange.zero, requiredSourceTrackIDs: [NSValue]?
        let enablePostProcessing = false, passthroughTrackID = kCMPersistentTrackID_Invalid
        /// Every picture is asked for, also while the video stands still: the marks may move.
        let containsTweening = true
        var track = kCMPersistentTrackID_Invalid, upright = CGAffineTransform.identity, place = CGAffineTransform.identity, out = CGRect.zero
        var brush: Brush?
        /// Its natural size, and which part of the stored pixels is meant to be seen (counted from below). Some cameras store pixels that aren't square, or an edge
        /// that nobody should see: a mark must lie where the user saw it.
        var plain = CGSize.zero, seen: [(stored: CGSize, part: CGRect)] = []

        func natural(_ buffer: CVPixelBuffer) -> CIImage {
            let image = CIImage(cvPixelBuffer: buffer), stored = image.extent.size
            let part = seen.first { $0.stored == stored }?.part ?? image.extent
            guard part.size != plain || part != image.extent, part.width > 0, part.height > 0 else { return image }
            return image.cropped(to: part).transformed(by: CGAffineTransform(translationX: -part.minX, y: -part.minY).concatenating(CGAffineTransform(scaleX: plain.width / part.width, y: plain.height / part.height)))
        }
    }

    /// Makes each picture of the new video, on a thread of macOS's video engine.
    private final class Weaver: NSObject, AVVideoCompositing, @unchecked Sendable {
        let sourcePixelBufferAttributes: [String: any Sendable]? = [kCVPixelBufferPixelFormatTypeKey as String: [kCVPixelFormatType_32BGRA]]
        let requiredPixelBufferAttributesForRenderContext: [String: any Sendable] = [kCVPixelBufferPixelFormatTypeKey as String: [kCVPixelFormatType_32BGRA]]
        private static let space = CGColorSpace(name: CGColorSpace.itur_709)!
        func renderContextChanged(_ next: AVVideoCompositionRenderContext) {}

        func startRequest(_ request: AVAsynchronousVideoCompositionRequest) {
            autoreleasepool {
                guard let order = request.videoCompositionInstruction as? Order, let brush = order.brush, let buffer = request.renderContext.newPixelBuffer() else {
                    return request.finish(with: Wrong(words: "This video can't be changed"))
                }
                let black = CIImage(color: .black).cropped(to: order.out)
                var image = black
                if let source = request.sourceFrame(byTrackID: order.track) {
                    let picture = order.natural(source).transformed(by: order.upright)
                    image = brush.paint(picture, request.compositionTime.seconds).transformed(by: order.place).composited(over: black)
                }
                Brush.context.render(image, to: buffer, bounds: order.out, colorSpace: Weaver.space)
                request.finish(withComposedVideoFrame: buffer)
            }
        }
    }

    /// Puts the marks on the pictures of a video.
    private final class Brush: @unchecked Sendable {
        static let context = CIContext(options: [.cacheIntermediates: false])
        private let size: CGSize, times: Times, marks: [Mark], moves: Bool, lock = NSLock()
        private var before: [Moment]?, sheet: CIImage?
        init(_ size: CGSize, _ times: Times, _ marks: [Mark], moves: Bool) { (self.size, self.times, self.marks, self.moves) = (size, times, marks, moves) }

        func paint(_ picture: CIImage, _ now: Double) -> CIImage {
            let moments = times.moments(marks, at: now, moves: moves), all = CGRect(origin: .zero, size: size)
            guard !moments.isEmpty else { return picture }
            if Painter.needsBase(moments) {
                let plain = CGColorSpace(name: CGColorSpace.sRGB)!
                guard let base = Brush.context.createCGImage(picture, from: all, format: .RGBA8, colorSpace: plain), let made = Brush.sheet(size, moments, base) else {
                    return CIImage(color: .black).cropped(to: all)      // (never what should be hidden)
                }
                return made
            }
            lock.lock()
            defer { lock.unlock() }
            if before != moments { (before, sheet) = (moments, Brush.sheet(size, moments, nil)) }
            return sheet.map { $0.composited(over: picture) } ?? picture
        }

        private static func sheet(_ size: CGSize, _ moments: [Moment], _ base: CGImage?) -> CIImage? {
            guard let context = Painter.canvas(size) else { return nil }
            context.translateBy(x: 0, y: size.height)
            context.scaleBy(x: 1, y: -1)
            Painter(size, base).paint(moments, in: context)
            return context.makeImage().map { CIImage(cgImage: $0) }
        }
    }

    /// A new file at `to`. `far` is told how much is done.
    func make(_ sheet: Sheet, to place: URL, job: Job, far: @escaping @MainActor (Double) -> Void) async throws {
        let times = Times(sheet.marks, cut: sheet.trim ?? 0...seconds)
        let made = try cut(times), film = film(made, times, sheet, moves: true)
        guard let session = AVAssetExportSession(asset: made, presetName: AVAssetExportPresetHighestQuality) else { throw Wrong(words: "This video can't be changed") }
        session.videoComposition = film
        session.outputURL = place
        session.outputFileType = .mp4
        session.shouldOptimizeForNetworkUse = true
        session.metadata = []                                // (where it was taken is nobody's business)
        session.metadataItemFilter = .forSharing()
        guard job.begin(session) else { throw CancellationError() }
        let watch = Task { @MainActor in
            while !Task.isCancelled {
                far(Double(session.progress))
                try? await Task.sleep(nanoseconds: 150_000_000)
            }
        }
        await session.export()
        watch.cancel()
        if session.status == .cancelled { throw CancellationError() }
        guard session.status == .completed else { throw Wrong(words: session.error?.localizedDescription ?? "The video couldn't be made") }
    }

    /// Making a video, to stop it.
    final class Job: @unchecked Sendable {
        private let lock = NSLock()
        private var session: AVAssetExportSession?, over = false
        func begin(_ session: AVAssetExportSession) -> Bool {
            lock.lock()
            defer { lock.unlock() }
            if !over { self.session = session }
            return !over
        }
        func stop() {
            lock.lock()
            defer { lock.unlock() }
            over = true
            session?.cancelExport()
        }
    }
}
