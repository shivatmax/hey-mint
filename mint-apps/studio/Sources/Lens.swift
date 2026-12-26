// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The program that has the camera: a round window with your face that you can move, and a file of what it sees. The camera is off as
// soon as it ends, and it ends when the studio does.

import AppKit
import AVFoundation

@MainActor
final class Lens: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    private let session = AVCaptureSession(), queue = DispatchQueue(label: "studio.lens", qos: .userInteractive)
    private var panel: NSPanel?
    nonisolated(unsafe) private var tape: Tape?, url: URL?, watch: Watch?, zero: Double?           // (on `queue`)
    private var side: CGFloat = 190

    nonisolated static func run() -> Never {
        MainActor.assumeIsolated {
            let application = NSApplication.shared, lens = Lens()
            application.setActivationPolicy(.accessory)
            Line.listen({ lens.heard($0) }, gone: { exit(0) })
            application.run()
        }
        exit(0)
    }

    static var devices: [AVCaptureDevice] {
        AVCaptureDevice.DiscoverySession(deviceTypes: [.builtInWideAngleCamera, .external, .continuityCamera], mediaType: .video, position: .unspecified).devices
    }

    private func heard(_ said: [String: Any]) {
        switch said["do"] as? String {
        case "show": show(said["camera"] as? String ?? "", said["screen"] as? [Double] ?? [])
        case "record": if let path = said["file"] as? String { queue.async { [self] in (url, watch) = (URL(fileURLWithPath: path), Watch()) } }
        case "pause": let at = said["at"] as? Double ?? Watch.now; queue.async { [self] in watch?.pause(at) }
        case "resume": let at = said["at"] as? Double ?? Watch.now; queue.async { [self] in watch?.resume(at) }
        case "stop": stop()
        case "quit": exit(0)
        default: break
        }
    }

    private func show(_ id: String, _ screen: [Double]) {
        AVCaptureDevice.requestAccess(for: .video) { yes in
            DispatchQueue.main.async { MainActor.assumeIsolated {
                guard yes else { Line.say(["refused": true]); return }
                guard let device = AVCaptureDevice(uniqueID: id) ?? AVCaptureDevice.default(for: .video), let input = try? AVCaptureDeviceInput(device: device) else { Line.say(["missing": true]); return }
                self.open(device, input, screen)
            } }
        }
    }

    private func open(_ device: AVCaptureDevice, _ input: AVCaptureDeviceInput, _ screen: [Double]) {
        session.beginConfiguration()
        session.inputs.forEach(session.removeInput)
        if session.canAddInput(input) { session.addInput(input) }
        if session.outputs.isEmpty {
            let out = AVCaptureVideoDataOutput()
            out.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange]
            out.alwaysDiscardsLateVideoFrames = true
            out.setSampleBufferDelegate(self, queue: queue)
            if session.canAddOutput(out) { session.addOutput(out) }
        }
        session.sessionPreset = session.canSetSessionPreset(.hd1920x1080) ? .hd1920x1080 : .high
        session.commitConfiguration()
        let session = session
        DispatchQueue.global(qos: .userInitiated).async { session.startRunning() }
        guard panel == nil else { return }
        let made = NSPanel(contentRect: NSRect(x: 0, y: 0, width: side, height: side), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        made.level = .statusBar
        made.isOpaque = false
        made.backgroundColor = .clear
        made.hasShadow = true
        made.isMovableByWindowBackground = true
        made.hidesOnDeactivate = false
        made.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        let view = NSView(frame: NSRect(x: 0, y: 0, width: side, height: side)), layer = AVCaptureVideoPreviewLayer(session: session)
        view.wantsLayer = true
        view.layer?.cornerRadius = side / 2
        view.layer?.masksToBounds = true
        layer.videoGravity = .resizeAspectFill
        layer.frame = view.bounds
        if let line = layer.connection, line.isVideoMirroringSupported { line.automaticallyAdjustsVideoMirroring = false; line.isVideoMirrored = true }
        view.layer?.addSublayer(layer)
        view.setAccessibilityLabel("Your camera")
        made.contentView = view
        let on = screen.count == 4 ? NSRect(x: screen[0], y: screen[1], width: screen[2], height: screen[3]) : NSScreen.main?.visibleFrame ?? .zero
        made.setFrameOrigin(NSPoint(x: on.maxX - side - 36, y: on.minY + 36))
        made.orderFrontRegardless()
        panel = made
        Line.say(["ready": true])
    }

    nonisolated func captureOutput(_ output: AVCaptureOutput, didOutput sample: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard let url, let watch, let buffer = CMSampleBufferGetImageBuffer(sample) else { return }
        var at = CMSampleBufferGetPresentationTimeStamp(sample)
        if let clock = connection.inputPorts.first?.clock { at = CMSyncConvertTime(at, from: clock, to: CMClockGetHostTimeClock()) }
        if tape == nil {
            let w = CVPixelBufferGetWidth(buffer), h = CVPixelBufferGetHeight(buffer)
            do { tape = try Tape(url, .video, [AVVideoCodecKey: AVVideoCodecType.hevc, AVVideoWidthKey: w, AVVideoHeightKey: h, AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 9_000_000, AVVideoMaxKeyFrameIntervalDurationKey: 1, AVVideoAllowFrameReorderingKey: false] as [String: Any]]) }
            catch { self.url = nil; Line.say(["broke": error.localizedDescription]); return }
        }
        if zero == nil { zero = at.seconds; watch.begin(at.seconds); Line.say(["started": at.seconds]) }
        if let time = watch.time(at.seconds) { tape?.add(sample, at: time) }
    }

    /// Tells when its file began (host time) and how long it is.
    private func stop() {
        let box = panel?.frame ?? .zero
        queue.async { [self] in
            guard let tape, let watch, let zero else { Line.say(["done": true]); return }
            let end = watch.length
            (url, self.tape) = (nil, nil)
            Task {
                let side = await tape.finish(at: end)
                Line.say(side == nil ? ["done": true] : ["done": true, "began": zero, "length": end, "box": [box.minX, box.minY, box.width, box.height].map { Double($0) }])
            }
        }
    }
}
