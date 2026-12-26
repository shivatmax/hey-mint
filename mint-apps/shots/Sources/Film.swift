// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Records a part of the screen, in a program of its own (--job film): ScreenCaptureKit's pictures and the Mac's sound into an .mp4.
// The same way as Mint's own recorder (launcher/screenrec/Capture.swift). And makes a GIF of a recording (--job gif).

import AVFoundation
@preconcurrency import ScreenCaptureKit
import UniformTypeIdentifiers
import VideoToolbox

enum Film {
    struct Order {
        let file: URL, display: UInt32, area: CGRect, hiding: Set<UInt32>, sound: Bool, pointer: Bool, seconds: Double

        /// film <file> <display> <x> <y> <wide> <high> <windows to leave out: 1,2,3> <sound 0|1> <pointer 0|1> <seconds>
        init?(_ words: [String]) {
            guard words.count == 11, let display = UInt32(words[2]), let seconds = Double(words[10]) else { return nil }
            let place = words[3...6].compactMap(Double.init)
            guard place.count == 4, place[2] >= 8, place[3] >= 8 else { return nil }
            (file, self.display, area) = (URL(fileURLWithPath: words[1]), display, CGRect(x: place[0], y: place[1], width: place[2], height: place[3]))
            (hiding, sound, pointer, self.seconds) = (Set(words[7].split(separator: ",").compactMap { UInt32($0) }), words[8] == "1", words[9] == "1", seconds)
        }
        static func words(_ file: URL, display: UInt32, area: CGRect, hiding: [Int], sound: Bool, pointer: Bool, seconds: Double) -> [String] {
            ["film", file.path, "\(display)"] + [area.minX, area.minY, area.width, area.height].map { "\(Double($0))" } + [hiding.map(String.init).joined(separator: ","), sound ? "1" : "0", pointer ? "1" : "0", "\(seconds)"]
        }
    }

    nonisolated(unsafe) private static var now: Reel?

    /// It says "started" when the first picture is in, and "done" when the file is whole. It stops when its input closes.
    static func start(_ order: Order) {
        let reel = Reel(order)
        now = reel
        Thread.detachNewThread { _ = FileHandle.standardInput.readDataToEndOfFile(); reel.stop() }
        DispatchQueue.main.asyncAfter(deadline: .now() + order.seconds) { reel.stop() }
        Task.detached { await reel.begin() }
    }

    static func say(_ words: String) { try? FileHandle.standardOutput.write(contentsOf: Data((words + "\n").utf8)) }          // (the app may have gone)

    /// A small picture of how it begins, for the card. It lies beside the film until then.
    static func picture(_ film: URL) -> URL { film.deletingPathExtension().appendingPathExtension("png") }
    private static func still(_ buffer: CVImageBuffer, _ film: URL) {
        var image: CGImage?
        guard VTCreateCGImageFromCVPixelBuffer(buffer, options: nil, imageOut: &image) == noErr, let small = image.flatMap({ Keep.small($0, most: 480) }) else { return }
        try? Keep.png(small, unit: 1)?.write(to: picture(film))
    }

    /// How many points the film gets: even, and no more than the Mac's encoder takes.
    static func size(_ area: CGSize, scale: Double) -> (Int, Int) {
        var (wide, high) = (area.width * scale, area.height * scale)
        if max(wide, high) > 4096 { let part = 4096 / max(wide, high); (wide, high) = (wide * part, high * part) }
        return (max(2, Int(wide.rounded()) & ~1), max(2, Int(high.rounded()) & ~1))
    }

    final class Reel: NSObject, SCStreamOutput, SCStreamDelegate, @unchecked Sendable {
        private let order: Order, queue = DispatchQueue(label: "mint.shots.film")
        private var stream: SCStream?, writer: AVAssetWriter?, video: AVAssetWriterInput?, audio: AVAssetWriterInput?
        private var began: CMTime?, last: CMSampleBuffer?, lastTime = CMTime.invalid, stopping = false, isStarting = true
        private static let tick = CMTime(value: 1, timescale: 30)

        init(_ order: Order) { self.order = order }
        private func fail(_ words: String) -> Never { Film.say("failed \(words)"); exit(1) }

        func begin() async {
            guard let content = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false),
                  let display = content.displays.first(where: { $0.displayID == order.display }) else { fail("no screen") }
            let filter = SCContentFilter(display: display, excludingWindows: content.windows.filter { order.hiding.contains($0.windowID) })
            let (wide, high) = Film.size(order.area.size, scale: Double(filter.pointPixelScale)), config = SCStreamConfiguration()
            (config.width, config.height, config.sourceRect, config.queueDepth, config.minimumFrameInterval) = (wide, high, order.area, 6, Reel.tick)
            (config.pixelFormat, config.colorSpaceName, config.showsCursor) = (kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange, CGColorSpace.sRGB, order.pointer)
            if #available(macOS 15.0, *) { config.showMouseClicks = order.pointer }
            if order.sound { (config.capturesAudio, config.excludesCurrentProcessAudio, config.sampleRate, config.channelCount) = (true, true, 48000, 2) }
            do {
                let writer = try AVAssetWriter(outputURL: order.file, fileType: .mp4)
                writer.movieFragmentInterval = CMTime(seconds: 5, preferredTimescale: 600)              // (what is there still plays if it is ended by force)
                let video = AVAssetWriterInput(mediaType: .video, outputSettings: [
                    AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: wide, AVVideoHeightKey: high,
                    AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: max(2_000_000, min(40_000_000, Int(Double(wide * high) * 1.8))), AVVideoExpectedSourceFrameRateKey: 30,
                                                      AVVideoMaxKeyFrameIntervalKey: 60, AVVideoAllowFrameReorderingKey: false, AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel] as [String: Any],
                    AVVideoColorPropertiesKey: [AVVideoColorPrimariesKey: AVVideoColorPrimaries_ITU_R_709_2, AVVideoTransferFunctionKey: AVVideoTransferFunction_ITU_R_709_2, AVVideoYCbCrMatrixKey: AVVideoYCbCrMatrix_ITU_R_709_2]])
                video.expectsMediaDataInRealTime = true
                writer.add(video)
                if order.sound {
                    let audio = AVAssetWriterInput(mediaType: .audio, outputSettings: [AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: 48000, AVNumberOfChannelsKey: 2, AVEncoderBitRateKey: 160_000])
                    audio.expectsMediaDataInRealTime = true
                    writer.add(audio)
                    self.audio = audio
                }
                guard writer.startWriting() else { fail("can't write") }
                (self.writer, self.video) = (writer, video)
                let stream = SCStream(filter: filter, configuration: config, delegate: self)
                try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
                if order.sound { try stream.addStreamOutput(self, type: .audio, sampleHandlerQueue: queue) }
                try await stream.startCapture()
                queue.async { self.isStarting = false; self.stopping ? self.end() : (self.stream = stream) }
            } catch { fail("can't record") }
        }

        func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
            guard !stopping, sample.isValid else { return }
            let time = sample.presentationTimeStamp
            if type == .audio {
                if let audio, let began, time >= began, audio.isReadyForMoreMediaData { audio.append(sample) }
                return
            }
            guard type == .screen, let about = (CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]])?.first,
                  let state = about[.status] as? Int, SCFrameStatus(rawValue: state) == .complete, CMSampleBufferGetImageBuffer(sample) != nil, let writer, let video else { return }
            if writer.status == .failed { return broken() }
            if began == nil {
                writer.startSession(atSourceTime: time)
                began = time
                Film.say("started")
                if let buffer = CMSampleBufferGetImageBuffer(sample) { Film.still(buffer, order.file) }
            }
            guard !lastTime.isValid || time > lastTime, video.isReadyForMoreMediaData, video.append(sample) else { return }
            (last, lastTime) = (sample, time)
        }

        func stream(_ stream: SCStream, didStopWithError error: Error) { queue.async { self.stream = nil }; stop() }        // (the menu bar's own stop button too)

        func stop() {
            queue.async { [self] in
                guard !stopping else { return }
                stopping = true
                guard writer != nil, began != nil else {
                    if !isStarting || writer == nil { end() }
                    return queue.asyncAfter(deadline: .now() + 8) { self.end() }                    // (still starting: begin() ends it, unless macOS never answers)
                }
                let now = CMClockGetTime(CMClockGetHostTimeClock())
                guard let stream else { return end(now) }
                let done = DispatchSemaphore(value: 0)
                stream.stopCapture { _ in done.signal() }
                DispatchQueue.global().async { _ = done.wait(timeout: .now() + 3); self.queue.async { self.end(now) } }
            }
        }

        /// The disk is full, or something like it: what was written until then is kept. (A piece every five seconds: it plays up to the last one.)
        private func broken() {
            stopping = true
            stream?.stopCapture { _ in }
            Film.say("failed can't write")
            exit(1)
        }

        private func end(_ now: CMTime? = nil) {
            if let writer, began != nil, writer.status == .failed { broken() }
            guard let writer, let video, began != nil, let now, writer.status == .writing else {
                writer?.cancelWriting()
                try? FileManager.default.removeItem(at: order.file)
                Film.say("nothing")
                exit(1)
            }
            // A screen on which nothing moves sends nothing: the last picture stays until the end.
            var end = now
            let stamp = CMTimeSubtract(now, Reel.tick)
            if let last, stamp >= CMTimeAdd(lastTime, Reel.tick) {
                var timing = CMSampleTimingInfo(duration: Reel.tick, presentationTimeStamp: stamp, decodeTimeStamp: .invalid), copy: CMSampleBuffer?
                if CMSampleBufferCreateCopyWithNewTiming(allocator: nil, sampleBuffer: last, sampleTimingEntryCount: 1, sampleTimingArray: &timing, sampleBufferOut: &copy) == noErr, let copy, video.isReadyForMoreMediaData, video.append(copy) { lastTime = stamp }
            }
            if end <= lastTime { end = CMTimeAdd(lastTime, Reel.tick) }
            last = nil
            video.markAsFinished()
            audio?.markAsFinished()
            writer.endSession(atSourceTime: end)
            writer.finishWriting { Film.say(writer.status == .completed ? "done" : "failed can't finish the file"); exit(writer.status == .completed ? 0 : 1) }
        }
    }
}

enum Gif {
    static let mostWide = 900.0, mostSeconds = 90.0
    /// Pictures a second: 12, fewer for a long one, so that there are never more than 600.
    static func rate(_ seconds: Double) -> Double { min(12, 600 / max(1, seconds)) }

    static func make(from: URL, to: URL) async -> Bool {
        let film = AVURLAsset(url: from)
        guard let track = try? await film.loadTracks(withMediaType: .video).first, let long = try? await film.load(.duration).seconds, long > 0, long.isFinite, long <= mostSeconds + 1,
              let size = try? await track.load(.naturalSize), size.width > 0, let reader = try? AVAssetReader(asset: film) else { return false }
        let part = min(1, mostWide / max(size.width, size.height)), wide = max(1, Int(size.width * part)), high = max(1, Int(size.height * part)), step = 1 / rate(long)
        let count = max(1, Int((long / step).rounded(.up)))
        let output = AVAssetReaderTrackOutput(track: track, outputSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA])
        output.alwaysCopiesSampleData = false
        reader.add(output)
        guard reader.startReading(), let gif = Strip(to, wide, high) else { return false }
        // One picture per step: the one that was on the screen at that moment. A still screen has few pictures in the film.
        var shown: CGImage?, next = 0, told = 0
        func put(until time: Double) {
            while next < count, Double(next) * step < time, let image = shown {
                let hundredths = Int((Double(next + 1) * step * 100).rounded()) - told                            // (the format counts in hundredths: what is lost here is made up there)
                told += hundredths
                autoreleasepool { gif.add(image, hundredths) }
                next += 1
            }
        }
        while true {
            let more = autoreleasepool { () -> Bool in
                guard let sample = output.copyNextSampleBuffer() else { return false }
                let time = sample.presentationTimeStamp.seconds
                guard let buffer = CMSampleBufferGetImageBuffer(sample) else { return true }
                if shown != nil { put(until: time) }
                if shown == nil || Double(next) * step < time + step * 2 { shown = picture(buffer, wide, high) ?? shown }
                return true
            }
            if !more { break }
        }
        guard reader.status == .completed, shown != nil else { return false }
        put(until: .infinity)
        return gif.end()
    }

    /// The file itself, picture by picture. (macOS keeps all of them until the end: gigabytes for a minute and a half.) macOS still makes each
    /// picture and picks its colours; of a picture only the part that changed is written, and nothing at all if it is the same one.
    final class Strip {
        private let file: FileHandle, wide: Int, high: Int
        private var before: [UInt8] = [], shown: CGImage?, waiting: Data?, long = 0, good = true

        init?(_ to: URL, _ wide: Int, _ high: Int) {
            guard wide < 65536, high < 65536, FileManager.default.createFile(atPath: to.path, contents: nil), let file = try? FileHandle(forWritingTo: to) else { return nil }
            (self.file, self.wide, self.high) = (file, wide, high)
            write(Data("GIF89a".utf8) + Strip.two(wide) + Strip.two(high) + [0x70, 0, 0])
            write(Data([0x21, 0xFF, 11]) + Data("NETSCAPE2.0".utf8) + [3, 1, 0, 0, 0])                      // again and again
        }
        private static func two(_ n: Int) -> Data { Data([UInt8(n & 255), UInt8(n >> 8 & 255)]) }
        private func write(_ data: Data) { do { try file.write(contentsOf: data) } catch { good = false } }

        /// How long a picture stays is only known when the next one comes.
        private func flush() {
            guard let waiting else { return }
            write(Data([0x21, 0xF9, 4, 4]) + Strip.two(min(long, 65535)) + [0, 0])
            write(waiting)
            (self.waiting, long) = (nil, 0)
        }

        func add(_ image: CGImage, _ hundredths: Int) {
            if image !== shown, let bytes = Bits.bytes(image) {
                if let (x, y) = changed(bytes) {
                    guard let part = image.cropping(to: CGRect(x: x.lowerBound, y: y.lowerBound, width: x.count, height: y.count)), let body = Strip.body(part, x.lowerBound, y.lowerBound) else { good = false; return }
                    flush()
                    (waiting, before) = (body, bytes)
                }
                shown = image
            }
            long += hundredths
        }
        func end() -> Bool {
            flush()
            write(Data([0x3B]))
            try? file.close()
            return good
        }

        private func changed(_ now: [UInt8]) -> (Range<Int>, Range<Int>)? {
            guard before.count == now.count else { return (0..<wide, 0..<high) }
            return before.withUnsafeBytes { a in
                now.withUnsafeBytes { b in
                    let row = wide * 4, (a, b) = (a.baseAddress!, b.baseAddress!)
                    guard let top = (0..<high).first(where: { memcmp(a + $0 * row, b + $0 * row, row) != 0 }), let bottom = (top..<high).last(where: { memcmp(a + $0 * row, b + $0 * row, row) != 0 }) else { return nil }
                    var (left, right) = (wide, 0)
                    for y in top...bottom {
                        let (p, q) = ((a + y * row).assumingMemoryBound(to: UInt32.self), (b + y * row).assumingMemoryBound(to: UInt32.self))
                        var x = 0
                        while x < left { if p[x] != q[x] { left = x }; x += 1 }
                        x = wide - 1
                        while x >= right { if p[x] != q[x] { right = x + 1 }; x -= 1 }
                    }
                    return (left..<right, top..<bottom + 1)
                }
            }
        }

        /// One picture as macOS makes it, taken out of its file: with its own colours, at its own place.
        static func body(_ image: CGImage, _ left: Int, _ top: Int) -> Data? {
            let made = NSMutableData()
            guard let one = CGImageDestinationCreateWithData(made, UTType.gif.identifier as CFString, 1, nil) else { return nil }
            CGImageDestinationAddImage(one, image, nil)
            guard CGImageDestinationFinalize(one) else { return nil }
            let all = [UInt8](made as Data)
            guard all.count > 13, all[0] == 0x47 else { return nil }
            func colours(_ flags: UInt8, _ from: Int) -> ArraySlice<UInt8>? {
                guard flags & 0x80 != 0 else { return [] }
                let end = from + 3 << (Int(flags & 7) + 1)
                return end <= all.count ? all[from..<end] : nil
            }
            func skip(_ from: Int) -> Int? {                                 // over pieces: a length and so many bytes, until a length of nothing
                var at = from
                while at < all.count { if all[at] == 0 { return at + 1 }; at += Int(all[at]) + 1 }
                return nil
            }
            guard var table = colours(all[10], 13) else { return nil }
            var flags = all[10], at = 13 + table.count
            while at < all.count {
                if all[at] == 0x21 { guard let next = skip(at + 2) else { return nil }; at = next; continue }
                guard all[at] == 0x2C, at + 10 < all.count, let own = colours(all[at + 9], at + 10), let end = skip(at + 10 + own.count + 1) else { return nil }
                if !own.isEmpty { (table, flags) = (own, all[at + 9]) }
                guard !table.isEmpty else { return nil }
                var out = Data([0x2C])
                out += two(left) + two(top) + all[at + 5..<at + 9]
                out.append(0x80 | (all[at + 9] & 0x40) | (flags & 7))
                out += table
                out += all[at + 10 + own.count..<end]
                return out
            }
            return nil
        }
    }

    private static func picture(_ buffer: CVImageBuffer, _ wide: Int, _ high: Int) -> CGImage? {
        CVPixelBufferLockBaseAddress(buffer, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(buffer, .readOnly) }
        guard let from = CGContext(data: CVPixelBufferGetBaseAddress(buffer), width: CVPixelBufferGetWidth(buffer), height: CVPixelBufferGetHeight(buffer), bitsPerComponent: 8,
                                   bytesPerRow: CVPixelBufferGetBytesPerRow(buffer), space: Bits.space, bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)?.makeImage(),
              let to = Bits.context(wide, high) else { return nil }
        to.interpolationQuality = .medium
        to.draw(from, in: CGRect(x: 0, y: 0, width: wide, height: high))
        return to.makeImage()
    }
}
