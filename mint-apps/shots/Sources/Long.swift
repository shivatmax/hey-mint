// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// A long page: the user scrolls, or lets Mint scroll, and the pictures become one (Stitch.swift).

import AppKit
import Carbon.HIToolbox
@preconcurrency import ScreenCaptureKit

/// Pictures of a part of the screen whenever something changes there. Only the newest one counts: older ones that wait are left out.
final class Watching: NSObject, SCStreamOutput, SCStreamDelegate, @unchecked Sendable {
    private let queue = DispatchQueue(label: "mint.shots.watch"), work = DispatchQueue(label: "mint.shots.join", qos: .userInitiated), lock = NSLock()
    private var stream: SCStream?, newest: CMSampleBuffer?, waits = false, ended = false
    var onFrame: ((Frame) -> Void)?, onEnd: (() -> Void)?

    func start(display: CGDirectDisplayID, area: CGRect, hiding: [Int]) async -> Bool {
        guard let content = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true), let display = content.displays.first(where: { $0.displayID == display }) else { return false }
        let filter = SCContentFilter(display: display, excludingWindows: content.windows.filter { hiding.contains(Int($0.windowID)) }), config = SCStreamConfiguration(), scale = CGFloat(filter.pointPixelScale)
        (config.width, config.height, config.sourceRect) = (Int((area.width * scale).rounded()), Int((area.height * scale).rounded()), area)
        (config.pixelFormat, config.colorSpaceName, config.showsCursor) = (kCVPixelFormatType_32BGRA, CGColorSpace.sRGB, false)
        (config.queueDepth, config.minimumFrameInterval) = (5, CMTime(value: 1, timescale: 30))
        let stream = SCStream(filter: filter, configuration: config, delegate: self)
        do {
            try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
            try await stream.startCapture()
        } catch { return false }
        lock.withLock { self.stream = stream }
        if lock.withLock({ ended }) { stop() }
        return true
    }

    func stop() {
        let stream = lock.withLock { () -> SCStream? in defer { (ended, self.stream, newest) = (true, nil, nil) }; return self.stream }
        stream?.stopCapture { _ in }
    }
    /// After every picture that came so far.
    func settle(_ then: @escaping () -> Void) { queue.async { self.work.async(execute: then) } }

    func stream(_ stream: SCStream, didStopWithError error: Error) { onEnd?() }
    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, let about = (CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]])?.first,
              let state = about[.status] as? Int, SCFrameStatus(rawValue: state) == .complete else { return }
        let begin = lock.withLock { () -> Bool in
            guard !ended else { return false }
            newest = sample
            defer { waits = true }
            return !waits
        }
        if begin { work.async { self.next() } }
    }

    private func next() {
        while let sample = lock.withLock({ () -> CMSampleBuffer? in defer { newest = nil; if newest == nil { waits = false } }; return newest }) {
            autoreleasepool { if let frame = Watching.frame(sample) { onFrame?(frame) } }
        }
    }

    static func frame(_ sample: CMSampleBuffer) -> Frame? {
        guard let buffer = CMSampleBufferGetImageBuffer(sample) else { return nil }
        CVPixelBufferLockBaseAddress(buffer, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(buffer, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddress(buffer) else { return nil }
        let wide = CVPixelBufferGetWidth(buffer), high = CVPixelBufferGetHeight(buffer), step = CVPixelBufferGetBytesPerRow(buffer)
        let bytes = [UInt8](unsafeUninitializedCapacity: wide * high * 4) { to, count in
            for y in 0..<high { memcpy(to.baseAddress! + y * wide * 4, base + y * step, wide * 4) }
            count = wide * high * 4
        }
        return Frame(wide: wide, high: high, bytes: bytes)
    }
}

@MainActor
final class Long {
    private let screen: NSScreen, area: CGRect, unit: CGFloat, outline: Outline, panel = GlassPanel(), watching = Watching()
    private var keys: Held?, done: ((CGImage?, String) -> Void)?, tall = 0, place = 0, lost = false, isOver = false
    private let words = label("", size: 12, weight: .medium), preview = CALayer(), go: Soft, stop: Soft, scroll: Soft
    private var auto: Auto?, byHand = Date.distantPast
    private static let wide: CGFloat = 216, high: CGFloat = 352

    init(_ picked: Picked) {
        (screen, area, unit) = (picked.still.screen, picked.area, CGFloat(picked.still.image.width) / picked.still.screen.frame.width)
        outline = Outline(screen.place(area), color: Look.mint)
        var finish: () -> Void = {}, cancel: () -> Void = {}, scrolls: () -> Void = {}
        go = Soft.make("Done", .main, hint: "Done (Return)") { finish() }
        stop = Soft.make("Cancel", hint: "Cancel (Esc)") { cancel() }
        scroll = Soft.make("Scroll for me", symbol: "arrow.down", hint: "Mint scrolls down until the page ends") { scrolls() }
        (finish, cancel, scrolls) = ({ [weak self] in self?.finish() }, { [weak self] in self?.end(nil, "") }, { [weak self] in self?.scrollForMe() })
    }

    func start(_ done: @escaping (CGImage?, String) -> Void) {
        self.done = done
        layOut()
        outline.orderFrontRegardless()
        keys = Held([kVK_Return: { [weak self] in self?.finish() }, kVK_Escape: { [weak self] in self?.end(nil, "") }])
        watching.onFrame = { [weak self] frame in self?.took(frame) }
        watching.onEnd = { [weak self] in DispatchQueue.main.async { MainActor.assumeIsolated { self?.finish() } } }
        let hiding = Grab.ours, display = screen.display, area = area
        Task { if await !watching.start(display: display, area: area, hiding: hiding) { end(nil, "The screen couldn't be read") } }
    }

    var view: NSView { panel.glass }             // (for the checks)
    func layOut(show: Bool = true) {
        let glass = panel.glass, place = screen.place(area), room = screen.visibleFrame, (wide, high) = (Self.wide, Self.high)
        words.maximumNumberOfLines = 3
        words.lineBreakMode = .byWordWrapping
        words.stringValue = "Scroll down through the page."
        words.frame = NSRect(x: 14, y: high - 62, width: wide - 28, height: 50)
        let box = NSView(frame: NSRect(x: 14, y: 88, width: wide - 28, height: high - 88 - 70))
        box.wantsLayer = true
        (box.layer!.backgroundColor, box.layer!.cornerRadius, box.layer!.masksToBounds) = (CGColor(gray: 1, alpha: 0.06), 8, true)
        preview.contentsGravity = .resizeAspect
        preview.frame = box.bounds
        box.layer?.addSublayer(preview)
        scroll.setFrameOrigin(NSPoint(x: ((wide - scroll.frame.width) / 2).rounded(), y: 50))
        scroll.isEnabled = AXIsProcessTrusted()
        if !scroll.isEnabled { scroll.toolTip = "Mint needs Accessibility for this, in System Settings, Privacy & Security" }
        stop.setFrameOrigin(NSPoint(x: 14, y: 14))
        go.setFrameOrigin(NSPoint(x: wide - 14 - go.frame.width, y: 14))
        for view in [words, box, scroll, stop, go] as [NSView] { glass.addSubview(view) }
        // Beside the page if there is room, or over its corner: it isn't in the picture either way.
        let x = place.maxX + 14 + wide <= room.maxX ? place.maxX + 14 : place.minX - 14 - wide >= room.minX ? place.minX - 14 - wide : place.maxX - wide - 14
        let frame = NSRect(x: x, y: min(max(place.midY - high / 2, room.minY + 10), room.maxY - high - 10), width: wide, height: high)
        show ? panel.show(frame) : panel.setFrame(frame, display: false)
    }

    /// On the queue that joins them.
    nonisolated private func took(_ frame: Frame) {
        let (step, tall, small) = joined(frame), place = joining?.place ?? 0
        DispatchQueue.main.async { MainActor.assumeIsolated { self.show(step, tall, small, place) } }
    }
    nonisolated(unsafe) private var joining: Roll?, drawn = Date.distantPast, newest = Roll.Step.same, isClosed = false
    nonisolated private func joined(_ frame: Frame) -> (Roll.Step, Int, CGImage?) {
        guard !isClosed else { return (newest, joining?.high ?? 0, nil) }             // (the picture that was handed over reads from the roll)
        if joining == nil { joining = Roll(wide: frame.wide) }
        guard let roll = joining else { return (.lost, 0, nil) }
        let step = roll.add(frame)
        newest = step
        guard step == .grew, Date().timeIntervalSince(drawn) > 0.25 || roll.high == frame.high else { return (step, roll.high, nil) }
        drawn = Date()
        let rows = min(roll.high, frame.wide * 6 / 4)                    // the end of it, as much as the small picture shows
        return (step, roll.high, roll.image(rows: roll.high - rows..<roll.high).flatMap { Keep.small($0, most: 520) })
    }

    private func show(_ step: Roll.Step, _ tall: Int, _ small: CGImage?, _ place: Int) {
        guard !isOver else { return }
        if let small { CATransaction.begin(); CATransaction.setDisableActions(true); preview.contents = small; CATransaction.commit() }
        let more = place - self.place                     // (also over what is there already, after scrolling up)
        (self.tall, self.place) = (tall, place)
        lost = step == .lost
        auto?.moved(CGFloat(more) / unit)
        switch step {
        case .lost: words.stringValue = auto == nil ? "Too fast. Scroll back up a little, then go on slowly." : words.stringValue
        case .full: finish(); return
        default:
            let screens = Double(tall) / unit / area.height
            words.stringValue = screens < 1.05 ? "Scroll down through the page." : String(format: "%.1f screens so far.", screens) + (auto == nil ? " Go on, or click Done." : "")
        }
        words.textColor = lost && auto == nil ? Look.warm : Look.ink
    }

    private func scrollForMe() {
        guard auto == nil else { auto?.stop(); auto = nil; return scroll.dress("Scroll for me", "arrow.down") }
        guard !Long.isLate(byHand) else { return }
        let place = CGDisplayBounds(screen.display)
        auto = Auto(at: CGPoint(x: place.minX + area.midX, y: place.minY + area.midY), area: area.offsetBy(dx: place.minX, dy: place.minY)) { [weak self] why in
            guard let self else { return }
            self.auto = nil
            self.scroll.dress("Scroll for me", "arrow.down")
            switch why {
            case .end: self.finish()
            case .stuck: self.words.stringValue = "This doesn't scroll by itself. Scroll by hand."
            case .hand:
                self.byHand = Date()
                self.words.stringValue = "Stopped, because you moved the pointer. Go on by hand, or click Done."
            }
        }
        scroll.dress("Stop scrolling", "pause.fill")
        words.stringValue = "Scrolling…"
    }

    /// On its way to "Stop scrolling" the pointer has stopped it already: that click doesn't start it again.
    static func isLate(_ stopped: Date, now: Date = Date()) -> Bool { now.timeIntervalSince(stopped) < 1.5 }

    func finish() {
        guard !isOver else { return }
        auto?.stop()
        auto = nil
        words.stringValue = "Putting it together…"
        for button in [go, stop, scroll] { button.isEnabled = false }
        // One last picture may be on its way.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { [weak self] in
            guard let self else { return }
            self.watching.settle {
                self.isClosed = true
                let image = self.joining?.image(), words = Long.told(self.newest)
                DispatchQueue.main.async { MainActor.assumeIsolated { self.end(image, words) } }
            }
        }
    }

    nonisolated static func told(_ last: Roll.Step) -> String {
        switch last {
        case .lost: "The last part is missing: it went by too fast"
        case .full: "This is as long as a picture can be. The rest isn't in it"
        default: ""
        }
    }

    func end(_ image: CGImage?, _ words: String) {
        guard !isOver else { return }
        isOver = true
        auto?.stop()
        auto = nil
        watching.stop()
        keys?.end()
        outline.orderOut(nil)
        panel.hide()
        panel.contentView = nil
        let done = done
        self.done = nil
        done?(image, words)
    }
}

/// Scrolls for the user: small steps, never further ahead than what was understood, until nothing more comes.
@MainActor
final class Auto {
    enum Why { case end, stuck, hand }
    private let spot: CGPoint, area: CGRect, back: CGPoint?, onEnd: (Why) -> Void
    private var timer: Timer?, ahead: CGFloat = 0, seen: CGFloat = 0, last = Date(), began = Date()
    static let speed: CGFloat = 640                       // points a second

    init(at spot: CGPoint, area: CGRect, _ onEnd: @escaping (Why) -> Void) {
        (self.spot, self.area, self.onEnd) = (spot, area, onEnd)
        back = CGEvent(source: nil)?.location
        CGWarpMouseCursorPosition(spot)                   // (macOS scrolls what is under the pointer)
        CGAssociateMouseAndMouseCursorPosition(1)
        let timer = Timer(timeInterval: 1 / 60, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.step() } }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }
    /// The page went down by so much. Some apps scroll less than they are told: what was sent long ago and never came is forgotten.
    func moved(_ by: CGFloat) {
        guard by > 0 else { return }
        seen += by
        last = Date()
        ahead = min(max(0, ahead - by), area.height * 0.15)
    }
    func stop() {
        guard timer != nil else { return }
        timer?.invalidate()
        timer = nil
        if let back, area.contains(CGEvent(source: nil)?.location ?? .zero) { CGWarpMouseCursorPosition(back) }
    }
    private func finish(_ why: Why) { stop(); onEnd(why) }

    private func step() {
        if Date().timeIntervalSince(began) > 0.3, let at = CGEvent(source: nil)?.location, hypot(at.x - spot.x, at.y - spot.y) > 40 { return finish(.hand) }
        if Date().timeIntervalSince(last) > 1.3 { return finish(seen < 8 ? .stuck : .end) }
        guard ahead < area.height * 0.35 else { return }
        let by = Self.speed / 60
        ahead += by
        guard let event = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1, wheel1: Int32(-by.rounded()), wheel2: 0, wheel3: 0) else { return }
        event.location = spot
        event.post(tap: .cgSessionEventTap)
    }
}
