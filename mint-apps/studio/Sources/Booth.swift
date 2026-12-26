// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Where a recording begins and ends: a bar to choose what is recorded, a countdown, a small pill while it runs. None of its windows is
// ever in the picture.

import AppKit
import AVFoundation
import SwiftUI

@MainActor
final class Booth: ObservableObject {
    enum Phase { case closed, choosing, counting(Int), starting, running, ending }
    @Published private(set) var state = Phase.closed
    @Published private(set) var video = true
    @Published var what = "screen" { didSet { if what != oldValue { window = nil; veil() } } }          // screen | window | area
    @Published var mic = "" { didSet { if mic != oldValue { askMic() } } }                              // an id; "": none
    @Published var camera = "" { didSet { if camera != oldValue { showCamera() } } }
    @Published var system = true
    @Published private(set) var note = ""
    @Published private(set) var needsScreen = false
    @Published private(set) var time = 0.0
    @Published private(set) var level: Float = 0
    @Published private(set) var isPaused = false
    @Published private(set) var sure = false                    // Discard was pressed once
    @Published private(set) var window: Target?
    @Published var area: CGRect?                                // points of `screen`, from its top left

    struct Target: Equatable { var id: CGWindowID, box: CGRect, name: String }

    private unowned let studio: Studio
    private(set) var screen: NSScreen?
    private var bar: GlassPanel?, veils: [Veil] = [], keys: [Any] = [], timer: Timer?, wasShown = false, going: Task<Void, Never>?
    private var recorder: Recorder?, folder: URL?, lens: Other?, films = false, closed: ((([String: Any])?) -> Void)?, awake: NSObjectProtocol?
    private var noCamera = false, isLit = false, quits = false, early: String?, hint = (words: "", until: Date.distantPast), room = 0
    /// (the checks put one in its place that records nothing)
    var makes: (Ask, URL) -> Recorder = { Recorder($0, folder: $1) }

    init(_ studio: Studio) { self.studio = studio }
    var isOpen: Bool { if case .closed = state { return false }; return true }
    var isRunning: Bool { if case .running = state { return true }; return false }

    // --- choosing

    func open(video: Bool) {
        if isRunning { if video { stop() } else { hint = ("Pictures can be taken when this recording has ended", Date().addingTimeInterval(4)) }; return }      // (the same shortcut again ends it)
        if case .counting = state { return close() }
        if case .starting = state { return close() }
        if case .choosing = state { if self.video == video { return close() }; self.video = video; showCamera(); veil(); layout(); return }
        guard !isOpen else { return }
        self.video = video
        (note, window) = ("", nil)
        restore()
        wasShown = studio.window?.isVisible == true
        studio.window?.orderOut(nil)
        screen = NSScreen.screens.first { $0.frame.contains(NSEvent.mouseLocation) } ?? NSScreen.main
        needsScreen = !Self.isPlain && !CGPreflightScreenCaptureAccess()
        if needsScreen { CGRequestScreenCaptureAccess(); tell() }
        state = .choosing
        showCamera()
        veil()
        layout()
        listen()
    }

    var status: String { !isRunning ? "Ready" : isPaused ? "Paused" : "Recording" }
    /// Mint shows it on the app's page, with the way to System Settings when macOS said no.
    private func tell() { Line.say(["status": status, "needs": (needsScreen ? ["screen"] : []) + (noCamera ? ["camera"] : [])]) }

    /// Nothing was recorded: everything as it was.
    func close() {
        switch state {
        case .ending: return                                    // (what was recorded is being put away)
        case .starting: quits = true; return                    // (macOS is switching the recording on: `start` sees it)
        default: shut()
        }
    }

    private func shut() {
        going?.cancel()
        going = nil
        end()
        if wasShown { studio.show() } else { studio.rest() }
    }

    private func end() {
        state = .closed
        (quits, early) = (false, nil)
        timer?.invalidate()
        timer = nil
        keys.forEach(NSEvent.removeMonitor)
        keys = []
        veils.forEach { $0.orderOut(nil) }
        veils = []
        bar?.orderOut(nil)
        (bar, face, stands) = (nil, nil, "")
        lens?.hangUp()
        lens = nil
        (recorder, folder) = (nil, nil)
        (time, level, isPaused, sure) = (0, 0, false, false)
        if let awake { ProcessInfo.processInfo.endActivity(awake) }
        awake = nil
        tell()
    }

    /// The checks: no window is shown and nothing is asked.
    static var isPlain: Bool { ProcessInfo.processInfo.environment["MINT_STUDIO_PLAIN"] != nil }

    static func mics() -> [(String, String)] {
        AVCaptureDevice.DiscoverySession(deviceTypes: [.microphone, .external], mediaType: .audio, position: .unspecified).devices.map { ($0.uniqueID, $0.localizedName) }
    }
    static func cameras() -> [(String, String)] { Lens.devices.map { ($0.uniqueID, $0.localizedName) } }

    /// What was chosen the last time. The very first time: the voice, if Mint may already hear it; nothing is asked before it is needed.
    private func restore() {
        guard let kept = studio.kept else {
            if AVCaptureDevice.authorizationStatus(for: .audio) == .authorized { mic = AVCaptureDevice.default(for: .audio)?.uniqueID ?? "" }
            return
        }
        what = kept["what"] as? String ?? "screen"
        system = kept["system"] as? Bool ?? true
        let id = kept["mic"] as? String ?? "", eye = kept["camera"] as? String ?? ""
        mic = id.isEmpty ? "" : Self.mics().contains { $0.0 == id } ? id : AVCaptureDevice.default(for: .audio)?.uniqueID ?? ""
        camera = eye.isEmpty ? "" : Self.cameras().contains { $0.0 == eye } ? eye : AVCaptureDevice.default(for: .video)?.uniqueID ?? ""
        if let box = kept["area"] as? [Double], box.count == 4 { area = CGRect(x: box[0], y: box[1], width: box[2], height: box[3]) }
    }
    private func keep() { studio.kept = ["what": what, "system": system, "mic": mic, "camera": camera, "area": area.map { [$0.minX, $0.minY, $0.width, $0.height].map { Double($0) } } ?? []] }

    private func askMic() {
        guard !mic.isEmpty, AVCaptureDevice.authorizationStatus(for: .audio) != .authorized else { return }
        AVCaptureDevice.requestAccess(for: .audio) { yes in
            DispatchQueue.main.async { MainActor.assumeIsolated { self.answered(); if !yes { self.mic = ""; self.note = "Mint may not use the microphone: System Settings ▸ Privacy & Security ▸ Microphone." } } }
        }
    }

    /// (what the bar said about a question of macOS is done with)
    private func answered() { if note.hasPrefix("macOS asks") { note = "" } }

    private func showCamera() {
        guard case .choosing = state, video, !camera.isEmpty else { if !isRunning { lens?.hangUp(); lens = nil }; return }
        let on = screen?.visibleFrame ?? .zero, wish: [String: Any] = ["do": "show", "camera": camera, "screen": [on.minX, on.minY, on.width, on.height].map { Double($0) }]
        if let lens { lens.say(wish); return }
        isLit = false
        lens = Other(["--camera"], own: true, heard: { [weak self] said in
            guard let self else { return }
            if said["ready"] != nil { (self.noCamera, self.isLit) = (false, true); self.answered() }
            if said["refused"] != nil { self.noCamera = true; self.tell(); self.camera = ""; self.note = "Mint Studio may not use the camera: System Settings ▸ Privacy & Security ▸ Camera." }
            if said["missing"] != nil { self.camera = ""; self.note = "This camera can't be used now." }
            if let words = said["broke"] as? String { Line.say(["log": "camera: \(words)"]) }
            if let at = said["started"] as? Double { self.recorder?.faceBegan(at) }
            if said["done"] != nil { let told = self.closed; self.closed = nil; told?(said) }
        }, ended: { [weak self] in
            guard let self else { return }
            self.lens = nil
            let told = self.closed
            self.closed = nil
            told?(nil)
        })
        lens?.say(wish)
    }

    // --- windows of its own

    private var face: NSView?, stands = ""

    private func layout() {
        guard let screen else { return }
        let panel = bar ?? { let made = GlassPanel(keys: true, level: .screenSaver); made.isMovableByWindowBackground = true; return made }()
        let view = face.flatMap { $0.superview === panel.glass ? $0 : nil } ?? {
            let made = NSHostingView(rootView: BoothView(booth: self).environment(\.colorScheme, .dark))
            made.frame = panel.glass.bounds
            made.autoresizingMask = [.width, .height]
            panel.glass.addSubview(made)
            return made
        }()
        (bar, face) = (panel, view)
        view.layoutSubtreeIfNeeded()
        let size = view.fittingSize, on = screen.visibleFrame, phase = isRunning ? "running" : "bar", place = "\(phase) \(screen.frame)"
        var spot = NSPoint(x: on.midX - size.width / 2, y: on.minY + (isRunning ? 14 : 34))
        // (where the user moved it to, it stays)
        if stands == place, panel.isVisible { spot = NSPoint(x: panel.frame.midX - size.width / 2, y: panel.frame.minY) }
        stands = place
        guard !Self.isPlain else { panel.setFrame(NSRect(origin: spot, size: size), display: false); return }
        panel.show(NSRect(origin: spot, size: size))
        if case .choosing = state { panel.makeKeyAndOrderFront(nil) }
    }

    /// The bar as big as what is in it.
    func fits() { DispatchQueue.main.async { [weak self] in MainActor.assumeIsolated { if let self, self.isOpen { self.layout() } } } }

    private func veil() {
        guard case .choosing = state else { return }
        let needs = what != "screen" || NSScreen.screens.count > 1
        if !needs { veils.forEach { $0.orderOut(nil) }; veils = []; return }
        if veils.isEmpty { veils = NSScreen.screens.map { Veil($0, self) } }
        if what == "area", area == nil, let screen { let size = screen.frame.size; area = CGRect(x: size.width * 0.2, y: size.height * 0.17, width: size.width * 0.6, height: size.height * 0.6).integral }
        if what == "area", let on = screen?.frame.size, let box = area {
            let inside = box.intersection(CGRect(origin: .zero, size: on))
            if inside.isNull || inside.width < 80 || inside.height < 60 { area = CGRect(x: on.width * 0.2, y: on.height * 0.17, width: on.width * 0.6, height: on.height * 0.6).integral } else { area = inside }
        }
        for veil in veils { veil.look(); if !Self.isPlain { veil.orderFrontRegardless() } }
        if !Self.isPlain { bar?.orderFrontRegardless(); bar?.makeKey() }
    }

    func chose(_ screen: NSScreen) { guard screen != self.screen else { return }; self.screen = screen; veil(); layout(); showCamera() }
    func chose(_ window: Target) { self.window = window; veils.forEach { $0.look() }; if !video { go() } }

    /// The windows under the pointer, the one in front first. (From the top left of the main screen.)
    static func target(at point: CGPoint, not: Set<pid_t>) -> Target? {
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        for one in list {
            guard let layer = one[kCGWindowLayer as String] as? Int, layer == 0, let pid = one[kCGWindowOwnerPID as String] as? Int32, !not.contains(pid), (one[kCGWindowAlpha as String] as? Double ?? 1) > 0.05,
                  let id = one[kCGWindowNumber as String] as? UInt32, let bounds = one[kCGWindowBounds as String] as? NSDictionary, let box = CGRect(dictionaryRepresentation: bounds), box.width > 60, box.height > 40, box.contains(point) else { continue }
            return Target(id: id, box: box, name: one[kCGWindowOwnerName as String] as? String ?? "")
        }
        return nil
    }

    var ours: [pid_t] { [getpid()] + (lens.map { [$0.pid] } ?? []) }

    private func listen() {
        guard !Self.isPlain else { return }
        if let near = NSEvent.addLocalMonitorForEvents(matching: .keyDown, handler: { [weak self] event in
            guard let self else { return event }
            if event.keyCode == 53 { if self.isRunning { return event }; self.close(); return nil }
            if [36, 76].contains(event.keyCode), case .choosing = self.state { self.go(); return nil }
            return event
        }) { keys.append(near) }
    }

    // --- recording

    private var ask: Ask? {
        guard let screen, let number = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? CGDirectDisplayID else { return nil }
        let picked: Ask.What
        switch what {
        case "window": guard let window else { return nil }; picked = .window(window.id)
        case "area": guard let area else { return nil }; picked = .area(number, area)
        default: picked = .screen(number)
        }
        return Ask(what: picked, mic: mic.isEmpty ? nil : mic, system: system, camera: camera.isEmpty ? nil : camera, rate: studio.options["rate"] as? Double ?? 60, hidesMint: studio.options["hide"] as? Bool ?? false)
    }

    func go() {
        guard case .choosing = state else { return }
        if needsScreen { needsScreen = !CGPreflightScreenCaptureAccess(); if needsScreen { note = "Mint may not see the screen yet. Switch it on, then start Mint again."; return } }
        // (its window would come in the middle of the recording, and be seen in it)
        if video, lens != nil, !camera.isEmpty, !isLit, AVCaptureDevice.authorizationStatus(for: .video) == .notDetermined { note = "macOS asks about the camera. Answer that first."; return }
        if video, !mic.isEmpty, !Self.isPlain, AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined { note = "macOS asks about the microphone. Answer that first."; return }
        guard let ask else { note = what == "window" ? "Click the window first" : "Choose what is recorded"; return }
        let free = (try? URL(fileURLWithPath: NSHomeDirectory()).resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]))?.volumeAvailableCapacityForImportantUsage ?? .max
        guard free > 1_000_000_000 else { note = "There is less than 1 GB free on this Mac. Make some room first."; return }
        keep()
        note = ""
        for veil in veils { if video, what == "area" { veil.ignoresMouseEvents = true; veil.look() } else { veil.orderOut(nil) } }
        going = Task {
            if video {
                var left = Int(studio.options["count"] as? Double ?? 3)
                while left > 0 { state = .counting(left); layout(); try? await Task.sleep(nanoseconds: 1_000_000_000); if Task.isCancelled { return }; left -= 1 }
            }
            (state, quits, early) = (.starting, false, nil)
            if video { layout(); await start(ask) } else { bar?.orderOut(nil); await shoot(ask) }
        }
    }

    private func shoot(_ ask: Ask) async {
        do {
            let (image, points) = try await Recorder.shot(ask, ours: ours), folder = try Works.folder("Picture"), url = folder.appendingPathComponent("picture.png")
            guard let to = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil) else { throw Trouble("The picture can't be saved.") }
            CGImageDestinationAddImage(to, image, nil)
            guard CGImageDestinationFinalize(to) else { throw Trouble("The picture can't be saved.") }
            var source = Source(kind: "image", name: "Picture", file: url.lastPathComponent)
            (source.wide, source.high, source.points) = (Double(image.width), Double(image.height), points)
            if quits { try? FileManager.default.removeItem(at: folder); return shut() }
            end()
            studio.recorded(source, folder)
        } catch { back(error.localizedDescription) }
    }

    /// Something was in the way: the bar comes back and says what.
    private func back(_ words: String) {
        if let folder { try? FileManager.default.removeItem(at: folder) }       // (made a moment ago, with nothing in it)
        if quits { return shut() }                              // (nobody waits for it any more)
        (recorder, folder) = (nil, nil)
        guard isOpen else { return }
        state = .choosing
        (note, window) = (words, nil)
        veils.forEach { $0.ignoresMouseEvents = false }
        veil()
        layout()
    }

    private func start(_ ask: Ask) async {
        do {
            let folder = try Works.folder("Recording")
            self.folder = folder
            try Data("\(getpid())".utf8).write(to: folder.appendingPathComponent(Works.busy))
            let recorder = makes(ask, folder)
            self.recorder = recorder
            films = lens != nil && ask.camera != nil
            // (the camera's window has to be there, to be left out of the picture)
            for _ in 0..<30 where films && lens != nil && !isLit && !quits { try await Task.sleep(nanoseconds: 100_000_000) }
            recorder.broke = { [weak self] words in if !words.isEmpty { Line.say(["log": "recording: \(words)"]) }; if let self { if case .starting = self.state { self.early = words } else { self.stop(because: words) } } }
            // (the camera is on already; its file begins with the first picture of the screen)
            recorder.began = { [weak self] in if self?.films == true { self?.lens?.say(["do": "record", "file": folder.appendingPathComponent("camera.mov").path]) } }
            try await recorder.start(ours: ours)
            if quits { return await drop(recorder, folder) }
            var take = Source(kind: "screen", name: "Recording", file: "screen.mov", wide: recorder.size.width, high: recorder.size.height, rate: ask.rate)
            (take.points, take.pointer) = (recorder.points, Log.file)
            try? JSONEncoder().encode(take).write(to: folder.appendingPathComponent("take.json"))
            awake = ProcessInfo.processInfo.beginActivity(options: [.userInitiated, .idleSystemSleepDisabled, .idleDisplaySleepDisabled], reason: "Recording the screen")
            state = .running
            tell()
            layout()
            let timer = Timer(timeInterval: 0.2, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.tick() } }
            RunLoop.main.add(timer, forMode: .common)
            self.timer = timer
            if let early { stop(because: early) }
        } catch {
            _ = await recorder?.stop()
            back(error.localizedDescription)
        }
    }

    /// Esc, before it had begun: nothing of it is kept.
    private func drop(_ recorder: Recorder, _ folder: URL) async {
        _ = await recorder.stop()
        try? FileManager.default.removeItem(at: folder)
        shut()
    }

    private func tick() {
        guard let recorder else { return }
        time = recorder.watch.length
        level = recorder.level
        let quiet = !mic.isEmpty && recorder.micIsDead ? "The microphone gives no sound" : Date() < hint.until ? hint.words : ""
        room += 1
        if room % 25 == 0, Self.isFull(recorder.folder) { stop(because: "The disk is nearly full.") }
        if quiet != note { note = quiet; layout() }
    }

    /// (a little is left, so that the recording can be put away)
    static func isFull(_ folder: URL) -> Bool {
        guard let free = (try? URL(fileURLWithPath: folder.path).resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]))?.volumeAvailableCapacityForImportantUsage else { return false }
        return free > 0 && free < 300_000_000
    }

    func pause() {
        guard isRunning, let recorder else { return }
        let now = Watch.now
        isPaused.toggle()
        if isPaused { recorder.pause(now) } else { recorder.resume(now) }
        lens?.say(["do": isPaused ? "pause" : "resume", "at": now])
        tell()
    }

    func stop() { stop(because: "") }

    private func stop(because words: String) {
        switch state {
        case .running: going = Task { await finish(words) }
        case .counting, .choosing: close()
        default: break
        }
    }

    private func finish(_ words: String) async {
        guard isRunning, let recorder, let folder else { return }
        state = .ending
        timer?.invalidate()
        timer = nil
        layout()
        var face: [String: Any]?
        if films, let lens {
            face = await withCheckedContinuation { (done: CheckedContinuation<[String: Any]?, Never>) in
                closed = { done.resume(returning: $0) }
                lens.say(["do": "stop"])
                DispatchQueue.main.asyncAfter(deadline: .now() + 8) { [weak self] in MainActor.assumeIsolated { let told = self?.closed; self?.closed = nil; told?(nil) } }
            }
        }
        let made = await recorder.stop()
        try? FileManager.default.removeItem(at: folder.appendingPathComponent(Works.busy))
        guard var source = made else {
            try? Works.trash(folder)
            end()
            studio.show()
            studio.trouble = words.isEmpty ? "Nothing was recorded." : words
            return
        }
        var place: [Double]?
        if let face, let began = face["began"] as? Double, let length = face["length"] as? Double, let late = recorder.watch.place(began) {
            source.camera = Side(file: "camera.mov", late: late, length: length)
            if let box = face["box"] as? [Double], box.count == 4, let seen { place = Self.place(CGRect(x: box[0], y: box[1], width: box[2], height: box[3]), in: seen) }
        }
        end()
        studio.recorded(source, folder, box: place)
        if !words.isEmpty { studio.editor?.say("It stopped early: \(words)", bad: true) }
    }

    /// What was recorded, in the screens' own coordinates (from the bottom left). nil for a window: it may have moved.
    private var seen: CGRect? {
        guard let screen, what != "window" else { return nil }
        guard what == "area", let area else { return screen.frame }
        return CGRect(x: screen.frame.minX + area.minX, y: screen.frame.maxY - area.maxY, width: area.width, height: area.height)
    }

    /// Where the round window was is where the bubble is.
    static func place(_ box: CGRect, in seen: CGRect) -> [Double]? {
        guard seen.width > 10, seen.height > 10, box.width > 10 else { return nil }
        let x = (box.midX - seen.minX) / seen.width, y = 1 - (box.midY - seen.minY) / seen.height
        return (-0.05...1.05).contains(x) && (-0.05...1.05).contains(y) ? [min(0.95, max(0.05, Double(x))), min(0.95, max(0.05, Double(y)))] : nil
    }

    func discard() {
        guard isRunning else { return }
        if !sure {
            sure = true
            layout()
            DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [weak self] in MainActor.assumeIsolated { if self?.sure == true { self?.sure = false; self?.fits() } } }
            return
        }
        guard let recorder, let folder else { return }
        state = .ending
        Task {
            _ = await recorder.stop()
            lens?.hangUp()
            try? FileManager.default.removeItem(at: folder.appendingPathComponent("take.json"))      // (or it would be found again)
            try? FileManager.default.removeItem(at: folder.appendingPathComponent(Works.busy))
            try? Works.trash(folder)                          // (the Trash, not gone: a slip can be undone)
            shut()
        }
    }

    /// Mint ends: what is there is kept.
    func finishNow() async {
        switch state {
        case .running: await finish("")
        case .ending, .starting: for _ in 0..<600 where isOpen { try? await Task.sleep(nanoseconds: 100_000_000); if isRunning { await finish("") } }
        case .choosing, .counting: going?.cancel(); end()
        case .closed: break
        }
    }
}

/// Lies over a screen while something on it is chosen.
@MainActor
final class Veil: NSPanel {
    let on: NSScreen
    init(_ screen: NSScreen, _ booth: Booth) {
        on = screen
        super.init(contentRect: screen.frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        level = NSWindow.Level(rawValue: NSWindow.Level.screenSaver.rawValue - 1)
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        hidesOnDeactivate = false
        isReleasedWhenClosed = false
        acceptsMouseMovedEvents = true
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        contentView = VeilView(booth, screen)
        setFrame(screen.frame, display: false)
    }
    override var canBecomeKey: Bool { false }
    func look() { contentView?.needsDisplay = true; contentView?.window?.invalidateCursorRects(for: contentView!) }
}

@MainActor
final class VeilView: NSView {
    private weak var booth: Booth?
    private let screen: NSScreen
    private var over: Booth.Target?, hold: (CGPoint, CGRect, (CGFloat, CGFloat)?)?
    init(_ booth: Booth, _ screen: NSScreen) {
        (self.booth, self.screen) = (booth, screen)
        super.init(frame: NSRect(origin: .zero, size: screen.frame.size))
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseMoved, .mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self))
        setAccessibilityLabel("Choose what is recorded")
    }
    required init?(coder: NSCoder) { nil }
    override var isFlipped: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    /// Of this screen, in the coordinates windows are listed in.
    private var corner: CGPoint { CGPoint(x: screen.frame.minX, y: (NSScreen.screens.first?.frame.maxY ?? 0) - screen.frame.maxY) }
    private func at(_ event: NSEvent) -> CGPoint { convert(event.locationInWindow, from: nil) }

    override func draw(_ dirty: NSRect) {
        guard let booth, let context = NSGraphicsContext.current?.cgContext else { return }
        let mint = Look.mint.cgColor
        var open: CGRect?
        switch booth.what {
        case "window": open = (booth.window ?? over)?.box.offsetBy(dx: -corner.x, dy: -corner.y)
        case "area": open = booth.screen == screen ? booth.area : nil
        default: open = booth.screen == screen ? bounds : nil
        }
        if !(window?.ignoresMouseEvents ?? false) {
            context.setFillColor(NSColor.black.withAlphaComponent(booth.what == "area" ? 0.5 : 0.32).cgColor)
            context.addRect(bounds)
            if let open { context.addRect(open) }
            context.fillPath(using: .evenOdd)
            // (a window nobody can see through gets no clicks: almost nothing is enough)
            if let open { context.setFillColor(NSColor.black.withAlphaComponent(0.01).cgColor); context.fill(open) }
        }
        guard let open else { return }
        let line = open == bounds ? open.insetBy(dx: 2, dy: 2) : open.insetBy(dx: -1.5, dy: -1.5)
        context.setStrokeColor(mint)
        context.setLineWidth(open == bounds ? 4 : 2)
        context.stroke(line)
        guard !(window?.ignoresMouseEvents ?? false) else { return }
        if booth.what == "area" {
            context.setFillColor(mint)
            for x in [open.minX, open.midX, open.maxX] { for y in [open.minY, open.midY, open.maxY] where x != open.midX || y != open.midY { context.fillEllipse(in: CGRect(x: x - 5, y: y - 5, width: 10, height: 10)) } }
            chip("\(Int(open.width)) × \(Int(open.height))", CGPoint(x: open.midX, y: open.minY > 34 ? open.minY - 20 : open.minY + 20), context)
        } else if booth.what == "window", let target = booth.window ?? over { chip(target.name, CGPoint(x: open.midX, y: open.midY), context) }
    }

    private func chip(_ words: String, _ middle: CGPoint, _ context: CGContext) {
        let text = NSAttributedString(string: words, attributes: [.font: NSFont.systemFont(ofSize: 13, weight: .semibold), .foregroundColor: NSColor.white]), size = text.size()
        let box = CGRect(x: middle.x - size.width / 2 - 11, y: middle.y - 13, width: size.width + 22, height: 26)
        context.addPath(CGPath(roundedRect: box, cornerWidth: 13, cornerHeight: 13, transform: nil))
        context.setFillColor(NSColor.black.withAlphaComponent(0.75).cgColor)
        context.fillPath()
        text.draw(at: CGPoint(x: box.minX + 11, y: middle.y - size.height / 2))
    }

    /// Which corner or edge of the area this is: -1, 0, 1 each way. nil: none.
    static func grip(_ p: CGPoint, _ box: CGRect) -> (CGFloat, CGFloat)? {
        guard box.insetBy(dx: -10, dy: -10).contains(p) else { return nil }
        let x: CGFloat = abs(p.x - box.minX) < 10 ? -1 : abs(p.x - box.maxX) < 10 ? 1 : 0, y: CGFloat = abs(p.y - box.minY) < 10 ? -1 : abs(p.y - box.maxY) < 10 ? 1 : 0
        return x == 0 && y == 0 ? nil : (x, y)
    }

    /// The area after a drag from `a` to `b`, never outside of the screen or too small.
    static func dragged(_ box: CGRect, _ grip: (CGFloat, CGFloat)?, _ a: CGPoint, _ b: CGPoint, in all: CGRect) -> CGRect {
        let (dx, dy) = (b.x - a.x, b.y - a.y)
        guard let grip else {
            if box.contains(a) { return CGRect(x: min(max(0, box.minX + dx), all.width - box.width), y: min(max(0, box.minY + dy), all.height - box.height), width: box.width, height: box.height).integral }
            let made = CGRect(x: min(a.x, b.x), y: min(a.y, b.y), width: abs(dx), height: abs(dy)).intersection(all)
            return made.width < 80 || made.height < 60 ? box : made.integral
        }
        var (l, r, t, d) = (box.minX, box.maxX, box.minY, box.maxY)
        if grip.0 < 0 { l = min(max(0, l + dx), r - 80) } else if grip.0 > 0 { r = max(min(all.width, r + dx), l + 80) }
        if grip.1 < 0 { t = min(max(0, t + dy), d - 60) } else if grip.1 > 0 { d = max(min(all.height, d + dy), t + 60) }
        return CGRect(x: l, y: t, width: r - l, height: d - t).integral
    }

    override func mouseMoved(with event: NSEvent) {
        guard let booth else { return }
        let p = at(event)
        if booth.what == "window", booth.window == nil {
            let found = Booth.target(at: CGPoint(x: p.x + corner.x, y: p.y + corner.y), not: Set(booth.ours))
            if found != over { over = found; needsDisplay = true }
        } else if booth.what == "area", let area = booth.area, booth.screen == screen {
            if let grip = Self.grip(p, area) { (grip.0 == 0 ? NSCursor.resizeUpDown : grip.1 == 0 ? .resizeLeftRight : .crosshair).set() } else { (area.contains(p) ? NSCursor.openHand : .crosshair).set() }
        }
    }
    override func mouseExited(with event: NSEvent) { if over != nil { over = nil; needsDisplay = true } }

    override func mouseDown(with event: NSEvent) {
        guard let booth else { return }
        let p = at(event)
        switch booth.what {
        case "window":
            if booth.screen != screen { booth.chose(screen) }
            if let found = Booth.target(at: CGPoint(x: p.x + corner.x, y: p.y + corner.y), not: Set(booth.ours)) { booth.chose(found) }
        case "area":
            if booth.screen != screen { booth.chose(screen) }
            let box = booth.area ?? .zero
            hold = (p, box, Self.grip(p, box))
        default: booth.chose(screen)
        }
    }
    override func mouseDragged(with event: NSEvent) {
        guard let booth, let hold else { return }
        booth.area = Self.dragged(hold.1, hold.2, hold.0, at(event), in: bounds)
        needsDisplay = true
    }
    override func mouseUp(with event: NSEvent) { hold = nil }
}

// --- the bar

struct BoothView: View {
    @ObservedObject var booth: Booth
    var body: some View {
        Group {
            switch booth.state {
            case .choosing: choosing
            case .counting(let n): counting(n)
            case .starting: row { ProgressView().controlSize(.small); Text("Starting…") }
            case .running: running
            case .ending: row { ProgressView().controlSize(.small); Text("One moment…") }
            case .closed: EmptyView()
            }
        }
        .font(.system(size: 12.5, weight: .medium)).foregroundColor(Ink.text).fixedSize()
    }

    private func row<V: View>(@ViewBuilder _ content: () -> V) -> some View { HStack(spacing: 10) { content() }.padding(.horizontal, 16).frame(height: 46) }

    private var choosing: some View {
        VStack(spacing: 10) {
            if booth.needsScreen {
                HStack(spacing: 10) {
                    Image(systemName: "rectangle.badge.xmark").foregroundColor(Color(nsColor: Look.mark))
                    Text("Mint may not see the screen yet.")
                    Button("Open System Settings") { if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture") { NSWorkspace.shared.open(url) } }.buttonStyle(Soften(kind: .main, small: true))
                }
            } else if !booth.note.isEmpty {
                Text(booth.note).font(.system(size: 12)).foregroundColor(Color(nsColor: Look.mark)).frame(maxWidth: 560).fixedSize(horizontal: false, vertical: true)
            } else if booth.what == "window" { Text(booth.window == nil ? "Click the window" : booth.window!.name).font(.system(size: 12)).foregroundColor(Ink.soft) }
            HStack(spacing: 6) {
                kind("screen", "display", "Screen")
                kind("window", "macwindow", "Window")
                kind("area", "rectangle.dashed", "Area")
                if booth.video {
                    split
                    device($booth.mic, "mic.fill", "mic.slash", "No microphone", Booth.mics())
                    device($booth.camera, "video.fill", "video.slash", "No camera", Booth.cameras())
                    Button { booth.system.toggle() } label: { Image(systemName: booth.system ? "speaker.wave.2.fill" : "speaker.slash").foregroundColor(booth.system ? Ink.mint : Ink.soft).frame(width: 20) }
                        .buttonStyle(Soften(kind: .plain)).help(booth.system ? "The Mac's sound is recorded too" : "The Mac's sound isn't recorded").accessibilityLabel("The Mac's sound")
                }
                split
                Button { booth.go() } label: { HStack(spacing: 7) { Circle().fill(Color(red: 0.88, green: 0.2, blue: 0.2)).frame(width: 9, height: 9); Text(booth.video ? "Record" : "Take the picture") } }
                    .buttonStyle(Soften(kind: .main)).disabled(booth.needsScreen).help("↩")
                Button { booth.close() } label: { Image(systemName: "xmark") }.buttonStyle(Soften(kind: .plain)).help("esc").accessibilityLabel("Close")
            }
        }
        .padding(.horizontal, 12).padding(.vertical, 10)
        .onChange(of: booth.note) { booth.fits() }
        .onChange(of: booth.what) { booth.fits() }
        .onChange(of: booth.window) { booth.fits() }
        .onChange(of: booth.mic) { booth.fits() }
        .onChange(of: booth.camera) { booth.fits() }
    }

    private var split: some View { Rectangle().fill(Ink.line).frame(width: 1, height: 24).padding(.horizontal, 5) }

    private func kind(_ id: String, _ symbol: String, _ words: String) -> some View {
        let on = booth.what == id
        return Button { booth.what = id } label: {
            VStack(spacing: 3) { Image(systemName: symbol).font(.system(size: 16)); Text(words).font(.system(size: 10.5, weight: .medium)) }
                .foregroundColor(on ? Ink.mint : Ink.text).frame(width: 62, height: 46)
                .background(RoundedRectangle(cornerRadius: 11, style: .continuous).fill(Color.white.opacity(on ? 0.12 : 0))).contentShape(Rectangle())
        }
        .buttonStyle(.plain).accessibilityAddTraits(on ? .isSelected : [])
    }

    private func device(_ pick: Binding<String>, _ on: String, _ off: String, _ none: String, _ all: [(String, String)]) -> some View {
        Menu {
            Button(none) { pick.wrappedValue = "" }
            if !all.isEmpty { Divider() }
            ForEach(all, id: \.0) { one in Button { pick.wrappedValue = one.0 } label: { if one.0 == pick.wrappedValue { Label(one.1, systemImage: "checkmark") } else { Text(one.1) } } }
        } label: {
            let name = all.first { $0.0 == pick.wrappedValue }?.1
            HStack(spacing: 6) {
                Image(systemName: name == nil ? off : on).foregroundColor(name == nil ? Ink.soft : Ink.mint)
                Text(name.map(Self.short) ?? none).foregroundColor(name == nil ? Ink.soft : Ink.text)
            }
        }
        .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize().padding(.horizontal, 8)
    }

    static func short(_ given: String) -> String {
        let name = given.replacingOccurrences(of: #" (Microphone|Camera)$"#, with: "", options: .regularExpression)
        return name.count > 20 ? name.prefix(19).trimmingCharacters(in: .whitespaces) + "…" : name
    }

    private func counting(_ n: Int) -> some View {
        row { Text("\(n)").font(.system(size: 24, weight: .bold).monospacedDigit()).foregroundColor(Ink.mint).frame(width: 26); Text("Get ready"); Button("Cancel") { booth.close() }.buttonStyle(Soften(small: true)) }
    }

    private var running: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Circle().fill(booth.isPaused ? Ink.soft : Color(red: 1, green: 0.32, blue: 0.3)).frame(width: 10, height: 10)
                Text(Clock.words(booth.time)).font(.system(size: 14, weight: .semibold).monospacedDigit()).frame(width: 54, alignment: .leading)
                if !booth.mic.isEmpty { Meter(level: booth.isPaused ? 0 : booth.level) }
                Button { booth.pause() } label: { Image(systemName: booth.isPaused ? "play.fill" : "pause.fill").frame(width: 14) }.buttonStyle(Soften(small: true)).help(booth.isPaused ? "Go on" : "Pause").accessibilityLabel(booth.isPaused ? "Go on" : "Pause")
                Button { booth.stop() } label: { Label("Done", systemImage: "stop.fill") }.buttonStyle(Soften(kind: .main, small: true))
                Button { booth.discard() } label: { if booth.sure { Text("Throw it away?") } else { Image(systemName: "trash") } }.buttonStyle(Soften(kind: .plain, small: true)).help("Throw it away").accessibilityLabel("Throw it away")
            }
            .padding(.horizontal, 14).frame(height: 42)
            if !booth.note.isEmpty { Text(booth.note).font(.system(size: 11)).foregroundColor(Color(nsColor: Look.mark)).padding(.bottom, 9) }
        }
    }
}

struct Meter: View {
    let level: Float
    var body: some View {
        HStack(alignment: .center, spacing: 2) { ForEach(0..<5, id: \.self) { n in Capsule().fill(level > Float(n) * 0.18 + 0.04 ? Ink.mint : Color.white.opacity(0.18)).frame(width: 3, height: 6 + CGFloat(n) * 2) } }
            .frame(width: 26, height: 16).accessibilityHidden(true)
    }
}
