// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The camera: on for a look, off right after. Only a real one: a program that pretends to be a camera could play a film of you.

import AVFoundation
import VideoToolbox

final class Camera: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate, @unchecked Sendable {
    /// How a camera is connected (IOKit's names): in the Mac, by USB, by Thunderbolt or PCI. Virtual ones say "virt".
    static let wires: Set<String> = ["bltn", "usb ", "pci ", "thun", "dprt"]

    let session = AVCaptureSession()
    private let queue = DispatchQueue(label: "mint.face.camera")
    private let looking = DispatchQueue(label: "mint.face.look", qos: .userInteractive)
    private var busy = false                        // (on `queue`) a picture is being looked at: the ones in between are skipped
    private var stopped = false
    private(set) var model = ""
    /// Every picture, on a queue of its own: the time in seconds and the picture.
    var each: ((Double, CGImage) -> Void)?
    /// It stopped working (unplugged, taken by macOS).
    var broke: ((String) -> Void)?

    static func wire(_ code: Int32) -> String {
        String(bytes: [24, 16, 8, 0].map { UInt8(truncatingIfNeeded: code >> $0) }, encoding: .ascii) ?? ""
    }

    /// The Mac's own; else one of these models, or any with nil. (A box that plays a film into the Mac looks like a camera too, but is another
    /// model than the one a face was learned with.)
    static func best(_ models: [String]?) -> AVCaptureDevice? {
        let all = AVCaptureDevice.DiscoverySession(deviceTypes: [.builtInWideAngleCamera, .external], mediaType: .video, position: .unspecified).devices
            .filter { wires.contains(wire($0.transportType)) && $0.isConnected && !$0.isSuspended }
        return all.first { wire($0.transportType) == "bltn" } ?? all.first { models?.contains($0.modelID) ?? true }
    }

    static var allowed: AVAuthorizationStatus { AVCaptureDevice.authorizationStatus(for: .video) }

    /// false: there is none to use. Slow (it opens the device), so not on the main thread.
    func start(_ models: [String]?) -> Bool {
        guard let device = Self.best(models), let input = try? AVCaptureDeviceInput(device: device) else { return false }
        session.beginConfiguration()
        session.sessionPreset = session.canSetSessionPreset(.hd1280x720) ? .hd1280x720 : .high
        guard session.canAddInput(input) else { session.commitConfiguration(); return false }
        session.addInput(input)
        let output = AVCaptureVideoDataOutput()
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        output.alwaysDiscardsLateVideoFrames = true
        output.setSampleBufferDelegate(self, queue: queue)
        guard session.canAddOutput(output) else { session.commitConfiguration(); return false }
        session.addOutput(output)
        session.commitConfiguration()
        for name in [AVCaptureSession.runtimeErrorNotification, AVCaptureSession.wasInterruptedNotification] {
            NotificationCenter.default.addObserver(forName: name, object: session, queue: nil) { [weak self] _ in self?.broke?("The camera stopped") }
        }
        NotificationCenter.default.addObserver(forName: AVCaptureDevice.wasDisconnectedNotification, object: device, queue: nil) { [weak self] _ in self?.broke?("The camera is gone") }
        model = device.modelID
        session.startRunning()
        return session.isRunning
    }

    func stop() {
        queue.sync { stopped = true }
        session.stopRunning()
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sample: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard !busy, !stopped, let buffer = CMSampleBufferGetImageBuffer(sample) else { return }
        var picture: CGImage?
        VTCreateCGImageFromCVPixelBuffer(buffer, options: nil, imageOut: &picture)
        guard let picture else { return }
        let at = CMSampleBufferGetPresentationTimeStamp(sample).seconds
        busy = true
        looking.async { [weak self] in
            autoreleasepool { self?.each?(at, picture) }
            self?.queue.async { self?.busy = false }
        }
    }
}

/// Makes a glimpse of a picture: one per process, used from one queue.
final class Eyes {
    private let finder = Finder()
    private let who: Who

    init(_ models: URL, app: URL? = nil, right: @escaping () -> Bool = { true }) throws { who = try Who(models, app: app, right: right) }
    var isSame: Bool { who.isSame() }

    static var models: URL { Bundle.main.resourceURL ?? Bundle.main.bundleURL }

    func look(_ at: Double, _ picture: CGImage) -> (glimpse: Glimpse, faces: Int) {
        let size = CGSize(width: picture.width, height: picture.height)
        let faces = finder.faces(in: picture).map { $0.scaled(to: size) }
        guard let face = faces.first else { return (Glimpse(at: at), 0) }
        guard face.share >= Judge.share, abs(face.yaw) < 50, abs(face.pitch) < 50 else { return (Glimpse(at: at, face: face), faces.count) }
        let two = who.two(face, in: picture)
        return (Glimpse(at: at, face: face, print: who.print(of: face, in: picture), near: two.first, far: two.count == 2 ? two[1] : nil), faces.count)
    }
}
