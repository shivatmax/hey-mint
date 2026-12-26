// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Records the screen, the Mac's sound and the microphone, each into a file of its own, and beside them where the pointer was. All of it
// counts from the first picture of the screen; a pause is left out of all of them alike. The files are written in pieces of two
// seconds, so what was recorded is there even if the Mac loses power.

import AppKit
import AVFoundation
import ScreenCaptureKit

struct Ask: Equatable {
    enum What: Equatable { case screen(CGDirectDisplayID), window(CGWindowID), area(CGDirectDisplayID, CGRect) }       // area: points of that screen, from its top left
    var what: What
    var mic: String?                // the microphone's id
    var system = true
    var camera: String?
    var rate = 60.0
    var hidesMint = false
}

/// Host time with the pauses taken out.
final class Watch: @unchecked Sendable {
    private let lock = NSLock()
    private var zero: Double?, pauses: [(from: Double, to: Double)] = [], since: Double?

    static var now: Double { CMClockGetTime(CMClockGetHostTimeClock()).seconds }
    func begin(_ at: Double) { lock.lock(); if zero == nil { zero = at }; lock.unlock() }
    var began: Double? { lock.lock(); defer { lock.unlock() }; return zero }
    var isPaused: Bool { lock.lock(); defer { lock.unlock() }; return since != nil }
    func pause(_ at: Double) { lock.lock(); if since == nil { since = at }; lock.unlock() }
    func resume(_ at: Double) { lock.lock(); if let from = since { pauses.append((from, max(from, at))); since = nil }; lock.unlock() }

    /// How far it was. (Of a pause only what came after the beginning counts: a camera may need longer to begin than the user to press Pause.)
    private func far(_ zero: Double, _ host: Double) -> Double {
        let end = min(host, max(zero, since ?? host))
        return end - zero - pauses.reduce(0) { $0 + max(0, min(end, $1.to) - max(zero, $1.from)) }
    }
    /// nil: not recorded, or before the beginning.
    func time(_ host: Double) -> Double? {
        lock.lock(); defer { lock.unlock() }
        guard let zero, host >= zero else { return nil }
        if let since, host >= since { return nil }
        if pauses.contains(where: { host >= $0.from && host < $0.to }) { return nil }
        return far(zero, host)
    }
    /// Where a moment is, also one in a pause: that is where the pause is.
    func place(_ host: Double) -> Double? { lock.lock(); defer { lock.unlock() }; return zero.map { far($0, host) } }
    var length: Double { lock.lock(); defer { lock.unlock() }; return zero.map { max(0, far($0, Self.now)) } ?? 0 }
}

/// One file with one track.
final class Tape {
    static let rate = 48000.0
    let url: URL
    /// Its first sample is there: how late it is.
    var began: ((Double) -> Void)?
    private let sounds: Bool
    private var wrote = 0                   // sound: how many samples are in the file
    private let writer: AVAssetWriter, input: AVAssetWriterInput
    private(set) var first: Double?, last = -1.0
    private(set) var trouble: Error?

    init(_ url: URL, _ kind: AVMediaType, _ how: [String: Any]?, hint: CMFormatDescription? = nil) throws {
        (self.url, sounds) = (url, kind == .audio)
        writer = try AVAssetWriter(outputURL: url, fileType: .mov)
        writer.movieFragmentInterval = CMTime(seconds: 2, preferredTimescale: 600)
        input = AVAssetWriterInput(mediaType: kind, outputSettings: how, sourceFormatHint: hint)
        input.expectsMediaDataInRealTime = true
        guard writer.canAdd(input) else { throw Trouble("This can't be recorded.") }
        writer.add(input)
        guard writer.startWriting() else { throw writer.error ?? Trouble("The recording can't be written.") }
    }

    /// `at`: in the recording's time. The file itself begins with its first sample.
    @discardableResult
    func add(_ sample: CMSampleBuffer, at: Double) -> Bool {
        guard at > last, trouble == nil else { return false }
        if first == nil { writer.startSession(atSourceTime: .zero); first = at; began?(at) }
        guard input.isReadyForMoreMediaData, let from = first else { return false }
        if sounds { return hear(sample, at: at, from: from) }
        var time = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: CMTime(seconds: at - from, preferredTimescale: 1_000_000), decodeTimeStamp: .invalid), made: CMSampleBuffer?
        if CMSampleBufferGetNumSamples(sample) > 1 {
            var count = 0
            CMSampleBufferGetSampleTimingInfoArray(sample, entryCount: 0, arrayToFill: nil, entriesNeededOut: &count)
            if count == 1 { CMSampleBufferGetSampleTimingInfo(sample, at: 0, timingInfoOut: &time); time.presentationTimeStamp = CMTime(seconds: at - from, preferredTimescale: 1_000_000) }
        }
        CMSampleBufferCreateCopyWithNewTiming(allocator: nil, sampleBuffer: sample, sampleTimingEntryCount: 1, sampleTimingArray: &time, sampleBufferOut: &made)
        guard let made else { return false }
        return append(made, at)
    }

    private func append(_ sample: CMSampleBuffer, _ at: Double) -> Bool {
        if !input.append(sample) { trouble = writer.error ?? Trouble("The recording can't be written. Is the disk full?"); return false }
        last = at
        return true
    }

    /// The file keeps sound one piece after the other, whatever its times say. So a hole is filled with silence, and what comes twice is left out.
    private func hear(_ sample: CMSampleBuffer, at: Double, from: Double) -> Bool {
        let count = CMSampleBufferGetNumSamples(sample), due = Int(((at - from) * Self.rate).rounded())
        guard count > 0, due - wrote > -Int(Self.rate * 0.04) else { return false }
        var hole = due - wrote > Int(Self.rate * 0.04) ? due - wrote : 0
        while hole > 0 {
            guard input.isReadyForMoreMediaData, let quiet = Self.silence(min(hole, 48000), like: sample, at: wrote), append(quiet, at) else { return false }      // (the rest of the hole is filled the next time)
            let some = min(hole, 48000)
            wrote += some
            hole -= some
        }
        guard input.isReadyForMoreMediaData, let made = Self.moved(sample, to: wrote), append(made, at) else { return false }
        wrote += count
        return true
    }

    private static func timing(_ at: Int) -> CMSampleTimingInfo {
        CMSampleTimingInfo(duration: CMTime(value: 1, timescale: Int32(rate)), presentationTimeStamp: CMTime(value: Int64(at), timescale: Int32(rate)), decodeTimeStamp: .invalid)
    }
    private static func moved(_ sample: CMSampleBuffer, to at: Int) -> CMSampleBuffer? {
        var time = timing(at), made: CMSampleBuffer?
        CMSampleBufferCreateCopyWithNewTiming(allocator: nil, sampleBuffer: sample, sampleTimingEntryCount: 1, sampleTimingArray: &time, sampleBufferOut: &made)
        return made
    }
    static func silence(_ count: Int, like sample: CMSampleBuffer, at: Int) -> CMSampleBuffer? {
        guard let kind = CMSampleBufferGetFormatDescription(sample), let about = CMAudioFormatDescriptionGetStreamBasicDescription(kind)?.pointee else { return nil }
        let apart = about.mFormatFlags & kAudioFormatFlagIsNonInterleaved != 0, bytes = count * Int(about.mBytesPerFrame) * (apart ? Int(about.mChannelsPerFrame) : 1)
        var block: CMBlockBuffer?, made: CMSampleBuffer?, time = timing(at)
        guard bytes > 0, CMBlockBufferCreateWithMemoryBlock(allocator: nil, memoryBlock: nil, blockLength: bytes, blockAllocator: nil, customBlockSource: nil, offsetToData: 0, dataLength: bytes, flags: kCMBlockBufferAssureMemoryNowFlag, blockBufferOut: &block) == noErr,
              let block, CMBlockBufferFillDataBytes(with: 0, blockBuffer: block, offsetIntoDestination: 0, dataLength: bytes) == noErr else { return nil }
        let sizes = apart ? [] : [Int(about.mBytesPerFrame)]
        CMSampleBufferCreateReady(allocator: nil, dataBuffer: block, formatDescription: kind, sampleCount: count, sampleTimingEntryCount: 1, sampleTimingArray: &time, sampleSizeEntryCount: sizes.count, sampleSizeArray: sizes, sampleBufferOut: &made)
        return made
    }

    /// Ends the file at this time. nil: nothing was recorded. When it couldn't be written to the end (a full disk), what is in it counts.
    func finish(at end: Double) async -> Side? {
        guard let first else { writer.cancelWriting(); try? FileManager.default.removeItem(at: url); return nil }
        if trouble == nil, writer.status == .writing {
            input.markAsFinished()
            writer.endSession(atSourceTime: CMTime(seconds: max(0.05, end - first), preferredTimescale: 1_000_000))
            await writer.finishWriting()
            if writer.status == .completed { return Side(file: url.lastPathComponent, late: first, length: max(0.05, end - first)) }
            trouble = writer.error ?? Trouble("The recording can't be written. Is the disk full?")
        }
        guard let long = await Self.readable(url) else { return nil }
        return Side(file: url.lastPathComponent, late: first, length: min(long, max(0.05, end - first)))
    }
    /// How much of a file that broke off can be played.
    static func readable(_ url: URL) async -> Double? {
        guard let long = try? await AVURLAsset(url: url).load(.duration).seconds, long.isFinite, long > 0.1 else { return nil }
        return long
    }
}

class Recorder: NSObject, SCStreamOutput, SCStreamDelegate, AVCaptureAudioDataOutputSampleBufferDelegate, @unchecked Sendable {
    let folder: URL, ask: Ask, watch = Watch()
    private(set) var size = CGSize.zero, points = 0.0
    private let queue = DispatchQueue(label: "studio.recorder", qos: .userInteractive)      // everything that is written
    var screen: Tape?
    private var stream: SCStream?, system: Tape?, mic: Tape?, session: AVCaptureSession?
    /// The newest picture there is, also in a pause, and the newest one that belongs in the recording.
    private var last: CMSampleBuffer?, shown: CMSampleBuffer?
    private var beat: DispatchSourceTimer?, place: [Double] = [], log: Log?, isOver = false, hears = 0, heardAny = false, heardLast = 0.0
    private(set) var isBroken = false                     // (a file couldn't be written to its end)
    var broke: (@MainActor (String) -> Void)?, began: (@MainActor () -> Void)?
    /// How loud the microphone is (0…1), and whether it gives anything at all.
    private(set) var level: Float = 0
    var micIsDead: Bool { queue.sync { Self.isDead(hears: hears, heardAny: heardAny, last: heardLast, now: Watch.now) } }
    /// Only zeros, or nothing at all for some seconds: switched off, or pulled out. (Somebody who says nothing isn't silent: a room never is.)
    static func isDead(hears: Int, heardAny: Bool, last: Double, now: Double) -> Bool { hears > 150 && !heardAny || last > 0 && now - last > 5 }

    init(_ ask: Ask, folder: URL) { (self.ask, self.folder) = (ask, folder) }

    func start(ours: [pid_t]) async throws {
        let all: SCShareableContent
        do { all = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true) }
        catch { throw Trouble("Mint may not record the screen yet: System Settings ▸ Privacy & Security ▸ Screen & System Audio Recording.") }
        // (the studio's own windows, and the camera's, are never in the picture)
        let hidden = all.applications.filter { ours.contains($0.processID) || ask.hidesMint && $0.bundleIdentifier.hasPrefix("io.github.shivatmax.heymint") }
        let how = SCStreamConfiguration(), filter: SCContentFilter
        func display(_ id: CGDirectDisplayID) throws -> SCDisplay { if let found = all.displays.first(where: { $0.displayID == id }) { return found }; throw Trouble("This screen isn't there any more.") }
        switch ask.what {
        case .screen(let id): filter = SCContentFilter(display: try display(id), excludingApplications: hidden, exceptingWindows: [])
        case .area(let id, let area):
            filter = SCContentFilter(display: try display(id), excludingApplications: hidden, exceptingWindows: [])
            how.sourceRect = area
        case .window(let id):
            guard let window = all.windows.first(where: { $0.windowID == id }) else { throw Trouble("This window isn't there any more.") }
            filter = SCContentFilter(desktopIndependentWindow: window)
            how.ignoreShadowsSingleWindow = true
        }
        var seen = filter.contentRect
        if case .area(_, let area) = ask.what { seen = CGRect(origin: CGPoint(x: seen.minX + area.minX, y: seen.minY + area.minY), size: area.size) }
        let part = min(CGFloat(filter.pointPixelScale), 7680 / max(seen.width, 1), 4320 / max(seen.height, 1))
        size = CGSize(width: max(2, (seen.width * part / 2).rounded() * 2), height: max(2, (seen.height * part / 2).rounded() * 2))
        points = seen.width
        (how.width, how.height) = (Int(size.width), Int(size.height))
        how.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(ask.rate))
        how.showsCursor = false
        how.pixelFormat = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
        how.colorSpaceName = CGColorSpace.itur_709
        how.colorMatrix = CGDisplayStream.yCbCrMatrix_ITU_R_709_2
        how.queueDepth = 8
        how.scalesToFit = true
        how.capturesAudio = ask.system
        how.excludesCurrentProcessAudio = true
        (how.sampleRate, how.channelCount) = (48000, 2)

        let bits = min(90_000_000, max(8_000_000, size.width * size.height * ask.rate * 0.09))
        let colors = [AVVideoColorPrimariesKey: AVVideoColorPrimaries_ITU_R_709_2, AVVideoTransferFunctionKey: AVVideoTransferFunction_ITU_R_709_2, AVVideoYCbCrMatrixKey: AVVideoYCbCrMatrix_ITU_R_709_2]
        screen = try Tape(folder.appendingPathComponent("screen.mov"), .video, [AVVideoCodecKey: AVVideoCodecType.hevc, AVVideoWidthKey: Int(size.width), AVVideoHeightKey: Int(size.height), AVVideoColorPropertiesKey: colors,
            AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: Int(bits), AVVideoExpectedSourceFrameRateKey: Int(ask.rate), AVVideoMaxKeyFrameIntervalDurationKey: 1, AVVideoAllowFrameReorderingKey: false] as [String: Any]])
        let log = try Log(folder)
        self.log = log
        if case .window = ask.what {} else { place = [0, 0, 1, 1, seen.minX, seen.minY, seen.width, seen.height]; log.write(["p", 0] + place) }

        let stream = SCStream(filter: filter, configuration: how, delegate: self)
        try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
        if ask.system {
            system = try tape("system.mov", Self.voice(2))
            try stream.addStreamOutput(self, type: .audio, sampleHandlerQueue: queue)
        }
        if let id = ask.mic { try listen(id) }
        self.stream = stream
        let beat = DispatchSource.makeTimerSource(queue: queue)
        beat.schedule(deadline: .now() + 1, repeating: 1, leeway: .milliseconds(200))
        beat.setEventHandler { [weak self] in self?.hold() }
        beat.resume()
        queue.sync { self.beat = beat }
        do { try await stream.startCapture() } catch { throw Trouble("The screen can't be recorded: \(error.localizedDescription)") }
        await MainActor.run { log.follow(watch) }
        if mic != nil { queue.sync { heardLast = Watch.now } }
        if let session { DispatchQueue.global(qos: .userInitiated).async { session.startRunning() } }
    }

    /// A sound beside the picture. How late it begins is written down at once, for a recording that breaks off.
    private func tape(_ name: String, _ how: [String: Any]) throws -> Tape {
        let made = try Tape(folder.appendingPathComponent(name), .audio, how)
        made.began = { [weak self] late in self?.log?.write(["b", late, name]) }
        return made
    }

    /// (the camera's program tells when its first picture was)
    func faceBegan(_ host: Double) { if let late = watch.place(host) { log?.write(["b", late, "camera.mov"]) } }

    private static func voice(_ channels: Int) -> [String: Any] { [AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: 48000, AVNumberOfChannelsKey: channels, AVEncoderBitRateKey: channels * 96_000] }

    private func listen(_ id: String) throws {
        guard let device = AVCaptureDevice(uniqueID: id), let input = try? AVCaptureDeviceInput(device: device) else { throw Trouble("This microphone can't be used. Is Mint allowed to use it?") }
        let session = AVCaptureSession(), out = AVCaptureAudioDataOutput()
        guard session.canAddInput(input), session.canAddOutput(out) else { throw Trouble("This microphone can't be used.") }
        session.addInput(input)
        session.addOutput(out)
        out.audioSettings = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 48000, AVNumberOfChannelsKey: 1, AVLinearPCMBitDepthKey: 32, AVLinearPCMIsFloatKey: true, AVLinearPCMIsNonInterleaved: false, AVLinearPCMIsBigEndianKey: false]
        out.setSampleBufferDelegate(self, queue: queue)
        mic = try tape("mic.mov", Self.voice(1))
        self.session = session
    }

    // --- what comes in (on `queue`)

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard !isOver, sample.isValid else { return }
        let host = CMSampleBufferGetPresentationTimeStamp(sample).seconds
        if type == .audio { if let at = watch.time(host) { system?.add(sample, at: at); check(system) }; return }
        guard type == .screen, let about = Self.about(sample),
              let state = (about[.status] as? Int).flatMap(SCFrameStatus.init(rawValue:)), state == .complete, CMSampleBufferGetImageBuffer(sample) != nil else { return }
        guard let at = take(sample, host) else { return }
        if case .window = ask.what { follow(about, at) }
        screen?.add(sample, at: at)
        check(screen)
    }

    private static func about(_ sample: CMSampleBuffer) -> [SCStreamFrameInfo: Any]? { (CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]])?.first }

    /// When it is in the recording. nil: it came in a pause, and isn't in it.
    func take(_ sample: CMSampleBuffer, _ host: Double) -> Double? {
        if watch.began == nil { watch.begin(host); let told = began; DispatchQueue.main.async { MainActor.assumeIsolated { told?() } } }
        last = sample
        guard let at = watch.time(host) else { return nil }
        shown = sample
        return at
    }

    /// Pictures come only when something changes. While nothing does, the last one is written again now and then: else the file on the disk
    /// ends where the screen stood still, and that is all there is left when the power goes. (A little in the past, so the next real one isn't too early.)
    /// Never `last`: right after Pause that is something nobody wanted to show.
    func hold() {
        guard !isOver, let shown, let screen, let at = watch.time(Watch.now - 0.5), at - screen.last > 0.9 else { return }
        screen.add(shown, at: at)
        check(screen)
    }

    /// Better an end that is told than a voice that is missing afterwards.
    private func check(_ tape: Tape?) { if let trouble = tape?.trouble, !isBroken { isBroken = true; fail(trouble.localizedDescription) } }

    /// Where a window's content is in the picture, and where the window is on the screen.
    private func follow(_ about: [SCStreamFrameInfo: Any], _ at: Double, moved: CGPoint? = nil) {
        func box(_ key: SCStreamFrameInfo) -> CGRect? { about[key].flatMap { CGRect(dictionaryRepresentation: $0 as! CFDictionary) } }
        guard var on = box(.screenRect), on.width > 1, on.height > 1 else { return }
        if let moved { on.origin = moved }
        var inside = CGRect(x: 0, y: 0, width: 1, height: 1)
        if let content = box(.contentRect), let part = about[.scaleFactor] as? Double, content.width > 1 {
            inside = CGRect(x: content.minX * part / size.width, y: content.minY * part / size.height, width: min(1, content.width * part / size.width), height: min(1, content.height * part / size.height))
        }
        let now = [inside.minX, inside.minY, inside.width, inside.height, on.minX, on.minY, on.width, on.height].map { Double($0) }
        if zip(now, place).contains(where: { abs($0 - $1) > 0.0005 }) || place.isEmpty { place = now; log?.write(["p", at] + now) }
    }

    /// Where a window is now. (One that is only moved gives no new picture that would tell.)
    private static func origin(_ id: CGWindowID) -> CGPoint? {
        guard let about = (CGWindowListCopyWindowInfo(.optionIncludingWindow, id) as? [[String: Any]])?.first, let box = about[kCGWindowBounds as String] as? NSDictionary else { return nil }
        return CGRect(dictionaryRepresentation: box)?.origin
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sample: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard !isOver else { return }
        var at = CMSampleBufferGetPresentationTimeStamp(sample)
        if let clock = session?.synchronizationClock { at = CMSyncConvertTime(at, from: clock, to: CMClockGetHostTimeClock()) }
        let loud = connection.audioChannels.first?.averagePowerLevel ?? -120
        level = max(0, min(1, (loud + 50) / 45))
        (hears, heardLast) = (hears + 1, Watch.now)
        if loud > -90 { heardAny = true }
        if let time = watch.time(at.seconds) { mic?.add(sample, at: time); check(mic) }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        queue.async { [self] in
            if isOver { return }
            // (the menu bar's own Stop, or the window that was recorded was closed: that is an end, not an error)
            let code = (error as NSError).code
            fail(code == SCStreamError.userStopped.rawValue || code == -3821 || code == -3817 ? "" : error.localizedDescription)
        }
    }

    private func fail(_ words: String) { let told = broke; broke = nil; DispatchQueue.main.async { MainActor.assumeIsolated { told?(words) } } }

    // --- from the user

    func pause(_ now: Double) { queue.async { [self] in watch.pause(now) } }
    func resume(_ now: Double) {
        queue.async { [self] in
            watch.resume(now)
            // (what is on the screen now: the next picture comes only when it changes. A window may have been moved in the pause.)
            guard let last, let at = watch.time(now) else { return }
            shown = last
            if case .window(let id) = ask.what, let about = Self.about(last) { follow(about, at, moved: Self.origin(id)) }
            let log = log
            DispatchQueue.main.async { MainActor.assumeIsolated { log?.goesOn(now) } }
            screen?.add(last, at: at)
        }
    }

    /// The footage, or nil when nothing was recorded.
    func stop() async -> Source? {
        let end: Double = queue.sync { isOver = true; let end = watch.length; beat?.cancel(); if let shown, end > 0 { screen?.add(shown, at: end) }; return end }
        try? await stream?.stopCapture()
        session?.stopRunning()
        await MainActor.run { log?.end() }
        stream = nil
        (last, shown, beat) = (nil, nil, nil)
        guard let picture = await screen?.finish(at: end) else { return nil }
        var out = Source(kind: "screen", name: "Recording", file: picture.file, length: min(end, picture.late + picture.length), wide: size.width, high: size.height, rate: ask.rate)
        out.points = points
        out.pointer = Log.file
        out.system = await system?.finish(at: end)
        out.mic = await mic?.finish(at: end)
        return out
    }

    /// A picture of the same thing instead of a video.
    static func shot(_ ask: Ask, ours: [pid_t]) async throws -> (CGImage, Double) {
        let all: SCShareableContent
        do { all = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true) }
        catch { throw Trouble("Mint may not see the screen yet: System Settings ▸ Privacy & Security ▸ Screen & System Audio Recording.") }
        let hidden = all.applications.filter { ours.contains($0.processID) }, how = SCStreamConfiguration(), filter: SCContentFilter
        func display(_ id: CGDirectDisplayID) throws -> SCDisplay { if let found = all.displays.first(where: { $0.displayID == id }) { return found }; throw Trouble("This screen isn't there any more.") }
        var size = CGSize.zero
        switch ask.what {
        case .screen(let id): filter = SCContentFilter(display: try display(id), excludingApplications: hidden, exceptingWindows: []); size = filter.contentRect.size
        case .area(let id, let area): filter = SCContentFilter(display: try display(id), excludingApplications: hidden, exceptingWindows: []); how.sourceRect = area; size = area.size
        case .window(let id):
            guard let window = all.windows.first(where: { $0.windowID == id }) else { throw Trouble("This window isn't there any more.") }
            filter = SCContentFilter(desktopIndependentWindow: window)
            how.ignoreShadowsSingleWindow = true
            size = filter.contentRect.size
        }
        (how.width, how.height) = (Int(size.width * CGFloat(filter.pointPixelScale)), Int(size.height * CGFloat(filter.pointPixelScale)))
        how.showsCursor = false
        how.colorSpaceName = CGColorSpace.sRGB
        do { return (try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: how), size.width) } catch { throw Trouble("The picture couldn't be taken: \(error.localizedDescription)") }
    }
}

/// Writes down where the pointer is, what shape it has, clicks and shortcuts. (Main thread, except `write`.)
final class Log: @unchecked Sendable {
    static let file = "pointer.jsonl"
    private let folder: URL, out: FileHandle, lock = NSLock()
    private var watch: Watch?, monitors: [Any] = [], timer: Timer?, shapes: [Int: Int] = [:], shape = -1, typed = -1.0

    init(_ folder: URL) throws {
        self.folder = folder
        let url = folder.appendingPathComponent(Self.file)
        guard FileManager.default.createFile(atPath: url.path, contents: nil), let out = try? FileHandle(forWritingTo: url) else { throw Trouble("The recording can't be written.") }
        self.out = out
    }

    func write(_ row: [Any]) {
        let tidy = row.map { ($0 as? Double).map { ($0 * 10000).rounded() / 10000 } ?? $0 }
        guard var line = try? JSONSerialization.data(withJSONObject: tidy) else { return }
        line.append(0x0A)
        lock.lock(); defer { lock.unlock() }
        try? out.write(contentsOf: line)
    }

    @MainActor
    func follow(_ watch: Watch) {
        self.watch = watch
        let what: NSEvent.EventTypeMask = [.mouseMoved, .leftMouseDragged, .rightMouseDragged, .leftMouseDown, .rightMouseDown, .leftMouseUp, .rightMouseUp, .keyDown]
        if let far = NSEvent.addGlobalMonitorForEvents(matching: what, handler: { [weak self] event in MainActor.assumeIsolated { self?.saw(event) } }) { monitors.append(far) }
        if let near = NSEvent.addLocalMonitorForEvents(matching: what, handler: { [weak self] event in
            // (a click on the studio's own Stop button is no part of what is shown)
            MainActor.assumeIsolated { if [.mouseMoved, .leftMouseDragged].contains(event.type) { self?.saw(event) } }
            return event
        }) { monitors.append(near) }
        move(Watch.now)
        look()
        let timer = Timer(timeInterval: 1 / 15, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.look() } }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    @MainActor
    func end() {
        monitors.forEach(NSEvent.removeMonitor)
        monitors = []
        timer?.invalidate()
        timer = nil
        lock.lock(); try? out.close(); lock.unlock()
    }

    @MainActor private static var pointer: CGPoint { let p = NSEvent.mouseLocation; return CGPoint(x: p.x, y: (NSScreen.screens.first?.frame.maxY ?? 0) - p.y) }

    @MainActor
    private func move(_ host: Double) { let p = Self.pointer; write(["m", watch?.time(host) ?? 0, Double(p.x), Double(p.y)]) }

    /// After a pause: the pointer is where it is now, not where it was before.
    @MainActor
    func goesOn(_ host: Double) { if watch?.time(host) != nil { move(host) } }

    @MainActor
    private func saw(_ event: NSEvent) {
        guard let at = watch?.time(event.timestamp) else { return }
        let p = Self.pointer
        switch event.type {
        case .leftMouseDown, .rightMouseDown: write(["d", at, Double(p.x), Double(p.y)])
        case .leftMouseUp, .rightMouseUp: write(["u", at])
        case .keyDown: if !event.isARepeat, let row = Self.key(Self.words(event), at, &typed) { write(row) }
        default: write(["m", at, Double(p.x), Double(p.y)])
        }
    }

    /// Shortcuts with their time. For anything else only that something was typed in this second: not what, how much or how fast.
    static func key(_ words: String, _ at: Double, _ typed: inout Double) -> [Any]? {
        if !words.isEmpty { return ["k", at, words] }
        guard at.rounded(.down) > typed else { return nil }
        typed = at.rounded(.down)
        return ["k", typed, ""]
    }

    /// A shortcut in signs, "" for anything that is typed: that is never written down.
    static func words(_ event: NSEvent) -> String { words(event.modifierFlags, event.charactersIgnoringModifiers ?? "", event.keyCode) }

    static func words(_ flags: NSEvent.ModifierFlags, _ typed: String, _ code: UInt16) -> String {
        guard flags.contains(.command) || flags.contains(.control) else { return "" }
        let named: [UInt16: String] = [36: "↩", 48: "⇥", 49: "Space", 51: "⌫", 53: "esc", 117: "⌦", 123: "←", 124: "→", 125: "↓", 126: "↑", 76: "⌅", 115: "↖", 119: "↘", 116: "⇞", 121: "⇟"]
        guard let key = named[code] ?? typed.first.flatMap({ $0.isLetter || $0.isNumber || $0.isPunctuation || $0.isSymbol ? String($0).uppercased() : nil }) else { return "" }
        return [(NSEvent.ModifierFlags.control, "⌃"), (.option, "⌥"), (.shift, "⇧"), (.command, "⌘")].compactMap { flags.contains($0.0) ? $0.1 : nil }.joined(separator: " ") + " " + key
    }

    /// The pointer's shape: its picture is kept once.
    @MainActor
    private func look() {
        // (not while it is paused: that has no time in the video. The next look after it finds the shape of then)
        guard let watch, let at = watch.began == nil ? 0 : watch.time(Watch.now), let now = NSCursor.currentSystem, let small = now.image.representations.min(by: { $0.pixelsWide < $1.pixelsWide }) else { return }
        var hash = Hasher()
        if let bits = small as? NSBitmapImageRep, let bytes = bits.bitmapData { hash.combine(bytes: UnsafeRawBufferPointer(start: bytes, count: min(bits.bytesPerPlane, 65536))) }
        else if let image = small.cgImage(forProposedRect: nil, context: nil, hints: nil), let data = image.dataProvider?.data as Data? { hash.combine(data) }
        hash.combine(now.hotSpot.x); hash.combine(now.hotSpot.y); hash.combine(now.image.size.width)
        let stamp = hash.finalize()
        if shapes[stamp] == nil {
            guard shapes.count < 200 else { return }
            let id = shapes.count, name = "pointer-\(id).png"
            shapes[stamp] = id
            var whole = CGRect(origin: .zero, size: CGSize(width: now.image.size.width * 8, height: now.image.size.height * 8))
            guard let large = now.image.cgImage(forProposedRect: &whole, context: nil, hints: nil), let png = NSBitmapImageRep(cgImage: large).representation(using: .png, properties: [:]) else { return }
            try? png.write(to: folder.appendingPathComponent(name))
            write(["s", at, id, name, Double(now.image.size.width), Double(now.image.size.height), Double(now.hotSpot.x), Double(now.hotSpot.y)])
        }
        if let id = shapes[stamp], id != shape { shape = id; write(["l", at, id]) }
    }
}
