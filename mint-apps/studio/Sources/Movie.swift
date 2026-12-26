// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// A project as something macOS can play and write: its clips one after the other, its sounds mixed, and each frame drawn by Scene.

import AVFoundation
import CoreImage

/// The scene that is being shown. It may be replaced while it plays.
final class Live: @unchecked Sendable {
    private let lock = NSLock()
    private var now: Scene
    init(_ scene: Scene) { now = scene }
    var scene: Scene { get { lock.lock(); defer { lock.unlock() }; return now } set { lock.lock(); now = newValue; lock.unlock() } }
}

final class Order: NSObject, AVVideoCompositionInstructionProtocol {
    let timeRange: CMTimeRange, live: Live, main: CMPersistentTrackID, camera: CMPersistentTrackID?
    let enablePostProcessing = false, containsTweening = true, passthroughTrackID = kCMPersistentTrackID_Invalid
    let requiredSourceTrackIDs: [NSValue]?
    init(_ range: CMTimeRange, _ live: Live, main: CMPersistentTrackID, camera: CMPersistentTrackID?) {
        (timeRange, self.live, self.main, self.camera) = (range, live, main, camera)
        requiredSourceTrackIDs = ([main] + (camera.map { [$0] } ?? [])).map { NSNumber(value: $0) }
    }
}

final class Painter: NSObject, AVVideoCompositing {
    static let context: CIContext = {
        let how: [CIContextOption: Any] = [.workingColorSpace: NSNull(), .outputColorSpace: NSNull(), .cacheIntermediates: false, .name: "Mint Studio"]
        return MTLCreateSystemDefaultDevice().map { CIContext(mtlDevice: $0, options: how) } ?? CIContext(options: how)
    }()
    private let queue = DispatchQueue(label: "studio.painter", qos: .userInitiated)
    private let cutter = Cutter(Painter.context), other = Cutter(Painter.context)
    private var stopped = 0                 // (on `queue`)
    private let lock = NSLock()
    private var round = 0

    private static let kind: [String: Any] = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferMetalCompatibilityKey as String: true]
    let sourcePixelBufferAttributes: [String: Any]? = Painter.kind
    let requiredPixelBufferAttributesForRenderContext: [String: Any] = Painter.kind
    func renderContextChanged(_ new: AVVideoCompositionRenderContext) {}

    func startRequest(_ request: AVAsynchronousVideoCompositionRequest) {
        lock.lock(); let mine = round; lock.unlock()
        queue.async { [self] in
            lock.lock(); let gone = mine != round; lock.unlock()
            if gone { return request.finishCancelledRequest() }
            autoreleasepool {
                guard let order = request.videoCompositionInstruction as? Order, let out = request.renderContext.newPixelBuffer() else { return request.finish(with: Trouble("There is not enough memory.")) }
                func frame(_ id: CMPersistentTrackID) -> CIImage? { request.sourceFrame(byTrackID: id).map { CIImage(cvPixelBuffer: $0, options: [.colorSpace: NSNull()]) } }
                let image = order.live.scene.draw(request.compositionTime.seconds, main: frame(order.main), person: order.camera.flatMap(frame), cutter: cutter, personCutter: other)
                Self.render(image, to: out)
                request.finish(withComposedVideoFrame: out)
            }
        }
    }

    func cancelAllPendingVideoCompositionRequests() { lock.lock(); round += 1; lock.unlock() }

    static func render(_ image: CIImage, to out: CVPixelBuffer) {
        // (a scene for another size, for the moment of a change)
        let w = CGFloat(CVPixelBufferGetWidth(out)), h = CGFloat(CVPixelBufferGetHeight(out)), own = image.extent
        let fits = abs(own.width - w) < 1 && abs(own.height - h) < 1 || own.width < 1 || own.isInfinite
        let laid = fits ? image : image.transformed(by: CGAffineTransform(scaleX: w / own.width, y: h / own.height))
        context.render(laid, to: out, bounds: CGRect(x: 0, y: 0, width: w, height: h), colorSpace: nil)
        CVBufferSetAttachment(out, kCVImageBufferColorPrimariesKey, kCVImageBufferColorPrimaries_ITU_R_709_2, .shouldPropagate)
        CVBufferSetAttachment(out, kCVImageBufferTransferFunctionKey, kCVImageBufferTransferFunction_ITU_R_709_2, .shouldPropagate)
        CVBufferSetAttachment(out, kCVImageBufferYCbCrMatrixKey, kCVImageBufferYCbCrMatrix_ITU_R_709_2, .shouldPropagate)
    }
}

struct Movie {
    let asset: AVMutableComposition, mix: AVMutableAudioMix, main: CMPersistentTrackID, camera: CMPersistentTrackID?, length: CMTime

    static func time(_ seconds: Double) -> CMTime { CMTime(seconds: max(0, seconds), preferredTimescale: 90000) }

    /// Everything that is seen and heard, but not how: that is the scene's.
    static func make(_ project: Project, _ stuff: Stuff) async throws -> Movie {
        let whole = AVMutableComposition(), project = project
        guard let main = whole.addMutableTrack(withMediaType: .video, preferredTrackID: 1) else { throw Trouble("The video can't be put together.") }
        var assets: [String: AVURLAsset] = [:], tracks: [String: (AVAssetTrack, CMTimeRange)?] = [:]
        func track(_ url: URL, _ kind: AVMediaType) async throws -> (AVAssetTrack, CMTimeRange)? {
            let key = "\(kind.rawValue)|\(url.path)"
            if let known = tracks[key] { return known }
            let asset = assets[url.path] ?? AVURLAsset(url: url, options: [AVURLAssetPreferPreciseDurationAndTimingKey: true])
            assets[url.path] = asset
            guard FileManager.default.fileExists(atPath: url.path) else { throw Trouble("“\(url.lastPathComponent)” isn't where it was. Put it back, or remove it here.") }
            let found = try await kind == .audio ? Works.heard(asset).first : asset.loadTracks(withMediaType: kind).first
            var out: (AVAssetTrack, CMTimeRange)?
            if let found { out = (found, try await found.load(.timeRange)) }
            tracks[key] = .some(out)
            return out
        }

        /// Puts from..to of the footage at the end of a track; `late`: the file began that much after the footage. What there is no file for stays empty.
        func add(_ track: AVMutableCompositionTrack, _ piece: (AVAssetTrack, CMTimeRange), late: Double, _ clip: Clip, at: CMTime) throws {
            let from = max(clip.from, late + piece.1.start.seconds), to = min(clip.to, late + piece.1.end.seconds)
            guard to - from > 0.002 else { return }
            let start = CMTimeAdd(at, time((from - clip.from) / clip.speed)), range = CMTimeRange(start: time(from - late), duration: time(to - from))
            // (a track is filled in order: `at` never goes back)
            try track.insertTimeRange(range, of: piece.0, at: start)
            if abs(clip.speed - 1) > 0.001 { track.scaleTimeRange(CMTimeRange(start: start, duration: range.duration), toDuration: time((to - from) / clip.speed)) }
        }

        let persons = project.sources.contains { $0.camera != nil } && project.bubble.show
        let camera = persons ? whole.addMutableTrack(withMediaType: .video, preferredTrackID: 2) : nil
        let voice = whole.addMutableTrack(withMediaType: .audio, preferredTrackID: 3), system = project.sources.contains { $0.system != nil } ? whole.addMutableTrack(withMediaType: .audio, preferredTrackID: 4) : nil
        let voiceLoud = AVMutableAudioMixInputParameters(track: voice), systemLoud = AVMutableAudioMixInputParameters(track: system)
        voiceLoud.audioTimePitchAlgorithm = .spectral
        systemLoud.audioTimePitchAlgorithm = .spectral
        var at = CMTime.zero, talk: [Stretch] = [], more: [(AVMutableCompositionTrack, AVMutableAudioMixInputParameters)] = []
        for clip in project.clips {
            guard let source = project.source(clip.source) else { continue }
            let long = time(clip.long), next = CMTimeAdd(at, long)
            if source.kind == "video" || source.kind == "screen" {
                guard let picture = try await track(stuff.url(source.file), .video) else { throw Trouble("“\(source.name)” has no picture.") }
                try add(main, picture, late: 0, clip, at: at)
            } else {                                                        // (something must be there for each frame to be drawn on)
                guard let blank = try await track(try await Blank.url(), .video) else { throw Trouble("The video can't be put together.") }
                try main.insertTimeRange(CMTimeRange(start: .zero, duration: time(1)), of: blank.0, at: at)
                main.scaleTimeRange(CMTimeRange(start: at, duration: time(1)), toDuration: long)
            }
            if let camera, let side = source.camera, let picture = try await track(stuff.url(side.file), .video) { try add(camera, picture, late: side.late, clip, at: at) }
            func loud(_ mix: AVMutableAudioMixInputParameters, _ much: Double) {
                // (a few thousandths of a second to get there: no clicks at the cuts)
                let value = Float(min(1, much)), edge = min(0.012, clip.long / 4)
                mix.setVolumeRamp(fromStartVolume: 0, toEndVolume: value, timeRange: CMTimeRange(start: at, duration: time(edge)))
                mix.setVolumeRamp(fromStartVolume: value, toEndVolume: 0, timeRange: CMTimeRange(start: CMTimeSubtract(next, time(edge)), duration: time(edge)))
            }
            if let voice, clip.loud > 0, let (file, late) = Works.voice(project, source, stuff), let sound = try await track(file, .audio) {
                try add(voice, sound, late: late, clip, at: at)
                loud(voiceLoud, clip.loud * project.sound.voice)
                // (some recorders keep each voice in a track of its own)
                var rest: [AVAssetTrack] = []
                if let asset = assets[file.path] { rest = Array(try await Works.heard(asset).dropFirst()) }
                for (n, one) in rest.enumerated() {
                    if n == more.count {
                        guard let made = whole.addMutableTrack(withMediaType: .audio, preferredTrackID: CMPersistentTrackID(10 + n)) else { break }
                        let mix = AVMutableAudioMixInputParameters(track: made)
                        mix.audioTimePitchAlgorithm = .spectral
                        more.append((made, mix))
                    }
                    try add(more[n].0, (one, try await one.load(.timeRange)), late: late, clip, at: at)
                    loud(more[n].1, clip.loud * project.sound.voice)
                }
            }
            if let system, clip.loud > 0, let side = source.system, let sound = try await track(stuff.url(side.file), .audio) {
                try add(system, sound, late: side.late, clip, at: at)
                loud(systemLoud, clip.loud * project.sound.system)
            }
            if project.sound.duck, clip.loud > 0 { talk += Self.talking(stuff.peaks(source.id), clip).map { ($0.lowerBound + at.seconds)...($0.upperBound + at.seconds) } }
            at = next
        }
        var mixes = [voiceLoud, systemLoud] + more.map(\.1)
        if !project.sound.music.isEmpty, at > .zero, let music = try await track(stuff.url(project.sound.music), .audio), music.1.duration.seconds > 0.5, let under = whole.addMutableTrack(withMediaType: .audio, preferredTrackID: 5) {
            var from = CMTime.zero
            while from < at {
                let piece = CMTimeMinimum(music.1.duration, CMTimeSubtract(at, from))
                try under.insertTimeRange(CMTimeRange(start: music.1.start, duration: piece), of: music.0, at: from)
                from = CMTimeAdd(from, piece)
            }
            let mix = AVMutableAudioMixInputParameters(track: under)
            for ramp in Self.ramps(talk, end: at.seconds, full: project.sound.loud) {
                mix.setVolumeRamp(fromStartVolume: Float(ramp.was), toEndVolume: Float(ramp.now), timeRange: CMTimeRange(start: time(ramp.from), end: time(ramp.to)))
            }
            mixes.append(mix)
        }
        for track in [voice, system].compactMap({ $0 }) + more.map(\.0) where track.segments.isEmpty { whole.removeTrack(track); mixes.removeAll { $0.trackID == track.trackID } }
        let mix = AVMutableAudioMix()
        mix.inputParameters = mixes.filter { $0.trackID != kCMPersistentTrackID_Invalid }
        return Movie(asset: whole, mix: mix, main: 1, camera: camera == nil ? nil : 2, length: at)
    }

    /// Where somebody speaks, in the clip's own time.
    static func talking(_ peaks: [Float], _ clip: Clip) -> [Stretch] {
        guard !peaks.isEmpty else { return [] }
        var out: [Stretch] = [], from = clip.from
        for quiet in Pauses.find(peaks, least: 1.2, room: 0.2) where quiet.upperBound > clip.from && quiet.lowerBound < clip.to {
            if quiet.lowerBound > from { out.append(((from - clip.from) / clip.speed)...((quiet.lowerBound - clip.from) / clip.speed)) }
            from = max(from, quiet.upperBound)
        }
        if from < clip.to { out.append(((from - clip.from) / clip.speed)...((clip.to - clip.from) / clip.speed)) }
        return out
    }

    /// How loud the music is: softer while somebody speaks, and gone at the end. One after the other, never two at once (AVFoundation throws at that).
    static func ramps(_ talk: [Stretch], end: Double, full: Double) -> [(from: Double, to: Double, was: Double, now: Double)] {
        var out: [(from: Double, to: Double, was: Double, now: Double)] = [], level: Double?
        let fade = min(1.6, end / 3), last = end - fade
        for piece in levels(talk, end: end) where last - piece.from > 0.02 {
            let now = piece.down ? full * 0.35 : full, soft = min(piece.down ? 0.25 : 0.7, piece.to - piece.from, last - piece.from)
            out.append((piece.from, piece.from + soft, level ?? now, now))
            level = now
        }
        out.append((last, end, level ?? full, 0))
        return out
    }

    /// When the music is down and when it isn't, one after the other.
    static func levels(_ talk: [Stretch], end: Double) -> [(from: Double, to: Double, down: Bool)] {
        var out: [(from: Double, to: Double, down: Bool)] = [], at = 0.0
        for part in talk.sorted(by: { $0.lowerBound < $1.lowerBound }) where part.upperBound > at {
            if part.lowerBound - at > 0.9 || (at == 0 && part.lowerBound > 0.3) { out.append((at, part.lowerBound, false)); at = part.lowerBound }
            if let last = out.last, last.down { out[out.count - 1].to = part.upperBound } else { out.append((at, part.upperBound, true)) }
            at = part.upperBound
        }
        if end - at > 0.3 { out.append((at, end, false)) }
        return out
    }

    func look(_ live: Live, size: CGSize, rate: Double) -> AVMutableVideoComposition {
        let look = AVMutableVideoComposition()
        look.customVideoCompositorClass = Painter.self
        look.renderSize = size
        look.frameDuration = CMTime(value: 1, timescale: CMTimeScale(rate.rounded()))
        look.colorPrimaries = AVVideoColorPrimaries_ITU_R_709_2
        look.colorTransferFunction = AVVideoTransferFunction_ITU_R_709_2
        look.colorYCbCrMatrix = AVVideoYCbCrMatrix_ITU_R_709_2
        look.instructions = [Order(CMTimeRange(start: .zero, duration: length), live, main: main, camera: camera)]
        return look
    }
}

/// A second of nothing, for pictures and sounds to be drawn on.
enum Blank {
    private static let lock = NSLock()
    private static var made: URL?

    static func url() async throws -> URL {
        if let known = known() { return known }
        let to = FileManager.default.temporaryDirectory.appendingPathComponent("mint-studio-blank-\(UUID().uuidString).mov")
        let writer = try AVAssetWriter(outputURL: to, fileType: .mov)
        let input = AVAssetWriterInput(mediaType: .video, outputSettings: [AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: 64, AVVideoHeightKey: 64])
        let feed = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferWidthKey as String: 64, kCVPixelBufferHeightKey as String: 64])
        writer.add(input)
        guard writer.startWriting() else { throw writer.error ?? Trouble("There is no room for new files.") }
        writer.startSession(atSourceTime: .zero)
        for n in 0..<31 {
            var buffer: CVPixelBuffer?
            if let pool = feed.pixelBufferPool { CVPixelBufferPoolCreatePixelBuffer(nil, pool, &buffer) }
            guard let buffer else { break }
            CVPixelBufferLockBaseAddress(buffer, [])
            memset(CVPixelBufferGetBaseAddress(buffer), 0, CVPixelBufferGetDataSize(buffer))
            CVPixelBufferUnlockBaseAddress(buffer, [])
            while !input.isReadyForMoreMediaData { try await Task.sleep(nanoseconds: 2_000_000) }
            feed.append(buffer, withPresentationTime: CMTime(value: CMTimeValue(n), timescale: 30))
        }
        input.markAsFinished()
        await writer.finishWriting()
        guard writer.status == .completed else { throw writer.error ?? Trouble("There is no room for new files.") }
        return keep(to)
    }

    private static func known() -> URL? { lock.lock(); defer { lock.unlock() }; return made.flatMap { FileManager.default.fileExists(atPath: $0.path) ? $0 : nil } }
    private static func keep(_ url: URL) -> URL { lock.lock(); defer { lock.unlock() }; made = url; return url }
}
