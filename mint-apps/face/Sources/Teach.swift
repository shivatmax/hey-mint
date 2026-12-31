// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window that learns a face: a round mirror, and a ring that fills while the head goes round. No picture is kept.

import AppKit
import AVFoundation

@MainActor
final class TeachWindow: NSObject, NSWindowDelegate {
    private static var shown: TeachWindow?
    static let size = NSSize(width: 420, height: 470), mirror: CGFloat = 236

    private let ask: Ask
    private let window: NSWindow
    private let camera = Camera()
    private let ring = Ring(frame: NSRect(x: 0, y: 0, width: mirror + 56, height: mirror + 56))
    private let title: NSTextField, words: NSTextField
    private var finished = false

    static func run(_ ask: Ask) -> Never {
        let application = NSApplication.shared
        application.setActivationPolicy(.accessory)
        shown = TeachWindow(ask)
        shown?.begin()
        application.run()
        exit(0)
    }

    private init(_ ask: Ask) {
        self.ask = ask
        window = NSWindow(contentRect: NSRect(origin: .zero, size: Self.size), styleMask: [.titled, .closable, .fullSizeContentView], backing: .buffered, defer: true)
        title = label("Look at the camera", size: 20, weight: .semibold)
        words = label("", size: 13, color: Look.soft)
        super.init()
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.title = "Mint Face ID"
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = FaceWindow.ground
        window.isMovableByWindowBackground = true
        window.isReleasedWhenClosed = false
        window.delegate = self
        let page = NSView(frame: NSRect(origin: .zero, size: Self.size))
        ring.frame.origin = NSPoint(x: (Self.size.width - ring.frame.width) / 2, y: 134)
        for field in [title, words] {
            field.alignment = .center
            field.maximumNumberOfLines = 0
            field.lineBreakMode = .byWordWrapping
            page.addSubview(field)
        }
        page.addSubview(ring)
        window.contentView = page
    }

    /// Under the mirror, over as many lines as they need.
    private func place() {
        var top = ring.frame.minY - 8
        for field in [title, words] {
            let wide = Self.size.width - 60, high = ceil(field.sizeThatFits(NSSize(width: wide, height: 1000)).height)
            top -= high
            field.frame = NSRect(x: 30, y: top, width: wide, height: high)
            top -= 6
        }
    }

    private func say(_ big: String, _ small: String) {
        guard title.stringValue != big || words.stringValue != small else { return }
        title.stringValue = big
        words.stringValue = small
        place()
        NSAccessibility.post(element: window, notification: .announcementRequested, userInfo: [.announcement: "\(big). \(small)", .priority: NSAccessibilityPriorityLevel.high.rawValue])
    }

    private func begin() {
        window.center()
        window.level = .floating
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        say("One moment", "macOS asks once if Mint Face ID may use the camera.")
        AVCaptureDevice.requestAccess(for: .video) { allowed in
            DispatchQueue.main.async { MainActor.assumeIsolated { allowed ? self.look() : self.leave(Answer(kind: .no, why: .denied)) } }
        }
    }

    private func look() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 120) { MainActor.assumeIsolated { self.leave(Answer(kind: .no, why: .time)) } }      // (nobody is there any more)
        say("Look at the camera", "Your face goes in the circle.")
        ring.show(camera.session)
        var course = Course(), eyes: Eyes?
        camera.broke = { _ in DispatchQueue.main.async { MainActor.assumeIsolated { self.leave(Answer(kind: .no, why: .camera)) } } }
        camera.each = { at, picture in
            if eyes == nil { eyes = Eye.eyes() }
            guard let eyes else {
                DispatchQueue.main.async { MainActor.assumeIsolated { self.leave(Answer(kind: .no, why: Answer.Why.none)) } }
                return
            }
            let (glimpse, faces) = eyes.look(at, picture)
            let says = course.see(glimpse, faces: faces)
            if says == .done, !eyes.isSame {                    // (others would have put another face in its place)
                DispatchQueue.main.async { MainActor.assumeIsolated { self.leave(Answer(kind: .no, why: Answer.Why.none)) } }
                return
            }
            let sides = Set(course.side.keys), front = course.front.count, prints = course.prints
            DispatchQueue.main.async { MainActor.assumeIsolated { self.show(says, front, sides, prints) } }
        }
        DispatchQueue.global(qos: .userInitiated).async { [camera] in
            if !camera.start(nil) { DispatchQueue.main.async { MainActor.assumeIsolated { self.leave(Answer(kind: .no, why: .camera)) } } }
        }
    }

    private func show(_ says: Course.Say, _ front: Int, _ sides: Set<Int>, _ prints: [Print]) {
        guard !finished else { return }
        ring.fill(front: front, sides: sides)
        switch says {
        case .comeIntoView: say("Look at the camera", "Your face goes in the circle.")
        case .closer: say("A little closer", "Your face should fill about half of the circle.")
        case .onlyYou: say("Only you, please", "There is more than one face in the picture.")
        case .straight: say("Look straight ahead", "Hold still for a second.")
        case .round: say("Turn your head in a circle", "Slowly, until the ring is full. Keep your eyes on the screen.")
        case .someoneElse: say("That is another face", "Let the one who began finish, or close this window and start again.")
        case .notReal: say("I can't see you well", "Turn towards a window or a lamp. It has to be you, not a picture.")
        case .done:
            finished = true
            camera.stop()
            say("Done", "Mint knows this face now.")
            ring.finish()
            Eye.say(Answer(kind: .taught, prints: prints, camera: camera.model))
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.1) { exit(0) }
        }
    }

    private func leave(_ answer: Answer) {
        guard !finished else { return }
        finished = true
        Eye.say(answer)
        camera.stop()
        exit(0)
    }

    func windowWillClose(_ notification: Notification) { leave(Answer(kind: .cancelled)) }
}


/// The round mirror with its ring of marks: those towards which the head was turned are green.
@MainActor
final class Ring: NSView {
    private static let marks = 48
    private let mirror = CALayer()
    private var lines: [CAShapeLayer] = []
    private var preview: AVCaptureVideoPreviewLayer?

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        let middle = CGPoint(x: frame.width / 2, y: frame.height / 2), radius = TeachWindow.mirror / 2
        mirror.frame = CGRect(x: middle.x - radius, y: middle.y - radius, width: radius * 2, height: radius * 2)
        mirror.cornerRadius = radius
        mirror.masksToBounds = true
        mirror.backgroundColor = NSColor.white.withAlphaComponent(0.05).cgColor
        layer?.addSublayer(mirror)
        for n in 0..<Self.marks {
            let turn = CGFloat(n) / CGFloat(Self.marks) * 2 * .pi, line = CAShapeLayer(), path = CGMutablePath()
            path.move(to: CGPoint(x: middle.x + cos(turn) * (radius + 10), y: middle.y + sin(turn) * (radius + 10)))
            path.addLine(to: CGPoint(x: middle.x + cos(turn) * (radius + 24), y: middle.y + sin(turn) * (radius + 24)))
            line.path = path
            line.lineWidth = 3
            line.lineCap = .round
            line.strokeColor = NSColor.white.withAlphaComponent(0.16).cgColor
            layer?.addSublayer(line)
            lines.append(line)
        }
        setAccessibilityElement(true)
        setAccessibilityRole(.progressIndicator)
        setAccessibilityLabel("How much of your face Mint has learned")
    }
    required init?(coder: NSCoder) { nil }

    func show(_ session: AVCaptureSession) {
        let film = AVCaptureVideoPreviewLayer(session: session)
        film.frame = mirror.bounds
        film.videoGravity = .resizeAspectFill
        mirror.addSublayer(film)
        preview = film
    }

    func fill(front: Int, sides: Set<Int>) {
        if let link = preview?.connection, link.isVideoMirroringSupported, !link.isVideoMirrored {
            link.automaticallyAdjustsVideoMirroring = false
            link.isVideoMirrored = true
        }
        for (n, line) in lines.enumerated() {
            // directions go clockwise from the right (y down); the marks go the other way round (y up)
            let turn = Double(Self.marks - n) / Double(Self.marks) * Double(Course.sides), side = Int(turn.rounded()) % Course.sides
            line.strokeColor = (sides.contains(side) ? Look.mint : NSColor.white.withAlphaComponent(0.16)).cgColor
        }
        setAccessibilityValue("\(sides.count) of \(Course.sides)")
    }

    func finish() { lines.forEach { $0.strokeColor = Look.mint.cgColor } }
}
