// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Mint Touch: slides along the trackpad's edges, two taps in its corners, and taps on the frame of the screen, each doing what you chose.

import AppKit

@MainActor
final class Touch: MintApp {
    private(set) var plan = Plan()
    private(set) var ear: Ear?
    private(set) var score: (right: Int, of: Int)?
    private(set) var lesson: Lesson?
    private var settings = Settings()
    private weak var mint: Mint?
    private var planFile = URL(fileURLWithPath: "/dev/null"), earFile = URL(fileURLWithPath: "/dev/null")
    private let pad = Pad(), hold = Hold()
    private lazy var motion = Motion { [weak self] in self?.felt($0) }
    private lazy var pill = Pill()
    private(set) lazy var window = Window(self)
    private var pairs = Pairs()
    private var padOn = false, feeling = false, locked = false, asleep = false, away = false, onSince = Date.distantFuture
    private(set) var lidShut = false
    /// For checks: the settings that are on. Then nothing on this Mac is listened to.
    var pretend: Set<String>?
    /// Only show what would happen (the switch in the window).
    var trying = false { didSet { if trying { hold.letGo() } } }

    // What the trackpad's and the sensor's own threads need.
    private struct Shared { var strokes: [UnsafeMutableRawPointer: Strokes] = [:]; var spots: [UnsafeMutableRawPointer: CGPoint] = [:]; var form = Strokes(); var on = false
                            var show = false; var touched = -10.0; var fingers: [UnsafeMutableRawPointer: Int] = [:]; var heard = -10.0; var knocks = Knocks() }
    private let lock = NSLock()
    nonisolated(unsafe) private var shared = Shared()

    // --- what Mint says

    func start(_ mint: Mint) {
        (self.mint, settings) = (mint, mint.settings)
        hold.touching = { [weak self] in self.map { me in me.lock.withLock { me.shared.fingers.values.contains { $0 > 0 } && Motion.now() - me.shared.heard < 1 } } ?? false }
        pad.closed = { [weak self] in self?.lifted() }
        planFile = mint.data.appendingPathComponent("plan.json")
        earFile = mint.data.appendingPathComponent("taps.json")
        plan = Plan.read(planFile)
        learn(Taught.read(earFile))
        let center = NSWorkspace.shared.notificationCenter
        for (name, asleep) in [(NSWorkspace.screensDidSleepNotification, true), (NSWorkspace.screensDidWakeNotification, false)] {
            center.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in MainActor.assumeIsolated { self?.set(asleep: asleep) } }
        }
        for (name, away) in [(NSWorkspace.sessionDidResignActiveNotification, true), (NSWorkspace.sessionDidBecomeActiveNotification, false)] {      // another user
            center.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in MainActor.assumeIsolated { self?.away = away; self?.settle() } }
        }
        center.addObserver(forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main) { [weak self] _ in MainActor.assumeIsolated { self?.settle() } }
        for (name, act) in [("com.apple.screenIsLocked", #selector(isLocked)), ("com.apple.screenIsUnlocked", #selector(isUnlocked))] {       // (at once, though this app is behind others)
            DistributedNotificationCenter.default().addObserver(self, selector: act, name: Notification.Name(name), object: nil, suspensionBehavior: .deliverImmediately)
        }
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.settle(); if self?.lesson != nil { self?.window.refresh() } }
        }
        settle()
        let greeted = mint.data.appendingPathComponent("greeted")
        if !FileManager.default.fileExists(atPath: greeted.path) {                  // the first time: show what there is
            try? Data().write(to: greeted)
            window.show()
        }
    }
    func changed(_ settings: Settings) { self.settings = settings; settle(); window.refresh() }
    func run(_ command: String, keys: String) {
        window.show()
        if command == "teach" { window.choose(.frameTop) }
    }
    func stop() {
        hold.stop()
        pad.stop()
        motion.stop(wait: true)
    }

    /// What is taught now is really heard.
    var hears: Bool { pretend.map { $0.contains("sensor") } ?? (feeling && deaf == nil) }

    // --- what runs when

    var padIsOn: Bool { pretend?.contains("pad") ?? settings.on("pad") }
    var knocksAreOn: Bool { pretend?.contains("knocks") ?? settings.on("knocks") }
    var hasPad: Bool { pad.count > 0 }
    var sheet: Pad.Sheet { pad.sheet }
    var hasSensor: Bool { pretend != nil || Motion.isHere }
    var trusted: Bool { AXIsProcessTrusted() }

    private func set(asleep: Bool) {
        self.asleep = asleep
        if !asleep { pad.again() }
        settle()
    }
    @objc private func isLocked() { locked = true; settle() }
    @objc private func isUnlocked() { locked = false; settle() }

    /// Why no tap can be heard while it is being taught.
    var deaf: String? {
        guard pretend == nil else { return nil }
        if lidShut { return "Your Mac's lid is shut. Open it: only then can it feel taps on its screen." }
        return feeling && -onSince.timeIntervalSinceNow > 1.5 && !motion.speaks ? "The motion sensor doesn't answer. Restart your Mac, then teach it again." : nil
    }

    /// Everything that isn't needed now is off.
    func settle() {
        guard pretend == nil else { return }
        let front = NSWorkspace.shared.frontmostApplication?.bundleIdentifier
        let skipped = front.map { settings.apps("skip").contains($0) } ?? false
        let awake = !asleep && !away && !locked, open = window.isOpen
        var screens = [CGDirectDisplayID](repeating: 0, count: 16), many: UInt32 = 0
        CGGetOnlineDisplayList(16, &screens, &many)                                 // (also one that shows the same as another)
        lidShut = !screens.prefix(Int(many)).contains { CGDisplayIsBuiltin($0) != 0 }
        let slides = awake && padIsOn && !skipped && !(plan.slides.isEmpty && plan.corners.isEmpty)
        let feels = awake && !lidShut && hasSensor && (lesson != nil || (ear != nil && (open || (knocksAreOn && !skipped && plan.wantsKnocks))))
        var form = Strokes()
        (form.slides, form.corners) = (plan.slides, plan.corners)
        form.strip = ["narrow": 6.0, "wide": 11.0][settings.choice("width")] ?? 8.0
        form.hold = ["no": 0, "short": 0.3, "long": 1][settings.choice("rest")] ?? 0.5
        let hard = ["light": 0.65, "firm": 1.7][settings.choice("hard")] ?? 1.0
        var ended: [Strokes.Event] = []
        lock.withLock {
            let same = shared.on == slides && shared.form.slides == form.slides && shared.form.corners == form.corners && shared.form.strip == form.strip && shared.form.hold == form.hold
            if !same {
                for key in shared.strokes.keys { ended += shared.strokes[key]!.stop() }
                shared.strokes = [:]
            }
            (shared.form, shared.on, shared.show) = (form, slides, open)
            shared.knocks.hard = hard
        }
        ended.forEach { self.did($0, nil, pad.sheet) }
        let wants = awake && (slides || open || feels)                              // (touches tell a tap on the frame from one on the trackpad)
        if wants != padOn {
            padOn = wants
            if wants { pad.start { [weak self] in self?.touched($0, $1, $2, $3) } } else { pad.stop() }
        }
        if feels, !feeling {
            lock.withLock { shared.knocks.clear() }
            pairs.clear()
            onSince = Date()
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in if self?.lesson != nil, self?.deaf != nil { self?.window.refresh() } }
        }
        let new = feels != feeling
        feeling = feels
        if new, lesson != nil { DispatchQueue.main.async { [weak self] in self?.window.refresh() } }
        if feels { motion.start() } else { motion.stop() }                          // (`start` also when it is just ending)
        tell()
    }

    private func tell() {
        let needs = trusted ? [] : ["accessibility"]
        var words = "On"
        if !padIsOn, !knocksAreOn { words = "Off: both ways are switched off below" }
        else if padIsOn, !hasPad, padOn { words = "No trackpad found" }
        else if knocksAreOn, hasSensor, ear == nil { words = "On. Taps on the screen's frame wait to be taught" }
        mint?.status(words, needs: needs)
    }

    // --- changing it

    func set(_ place: Place, _ glide: Glide) { plan.set(place, glide); save() }
    func set(_ place: Place, _ way: Way, _ deed: Deed) { plan.set(place, way, deed); save() }
    private func save() {
        do { try plan.write(planFile) } catch { mint?.log("the plan could not be written: \(error.localizedDescription)") }
        settle()
    }

    func learn(_ ear: Ear?) {
        self.ear = ear
        score = ear.map { ear in ear.score().values.reduce((0, 0)) { ($0.0 + $1.right, $0.1 + $1.of) } }
    }
    func teach(more: Bool) {
        lesson = Lesson(adding: more ? ear?.samples ?? [] : [])
        pairs.clear()
        settle()
    }
    func leaveLesson() { lesson = nil; settle() }
    func undoTap() { lesson?.undo() }
    func beginBumps() { lesson?.bumps() }
    func againBumps() { lesson?.again() }
    func finishLesson() {
        guard var done = lesson else { return }
        done.finish()
        let all = done.all
        lesson = nil
        if let ear = Ear(all) {
            do { try Taught.write(all, earFile) } catch { mint?.log("the taps could not be written: \(error.localizedDescription)") }
            learn(ear)
        }
        settle()
    }
    func forgetTaps() {
        try? FileManager.default.removeItem(at: earFile)
        learn(nil)
        settle()
    }

    // --- the trackpad (on its own thread)

    private func lifted() {
        var ended: [Strokes.Event] = []
        lock.withLock {
            for key in shared.strokes.keys { ended += shared.strokes[key]!.stop() }
            (shared.strokes, shared.spots, shared.fingers) = ([:], [:], [:])
        }
        ended.forEach { did($0, nil, pad.sheet) }
    }

    nonisolated private func touched(_ device: UnsafeMutableRawPointer, _ sheet: Pad.Sheet, _ fingers: [Finger], _ at: Double) {
        var events: [Strokes.Event] = [], spot: CGPoint?, show = false, lifted = false
        lock.lock()
        shared.heard = Motion.now()                     // (a finger that lies still is told again and again)
        if fingers.count != shared.fingers[device] ?? 0 {
            lifted = fingers.isEmpty
            shared.fingers[device] = fingers.count
            shared.touched = Motion.now()
        }
        if shared.on {
            var strokes = shared.strokes[device] ?? shared.form
            (strokes.width, strokes.height) = (sheet.width, sheet.height)
            let over = strokes.wake(at)
            let was = strokes.isOpen
            events = over + strokes.see(fingers, at: at,
                                 typed: { CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: .keyDown) < 0.5 },
                                 pressed: { CGEventSource.buttonState(.combinedSessionState, button: .left) })
            if !was, strokes.isOpen { shared.spots[device] = CGEvent(source: nil)?.location }       // here the pointer was before the finger moved it
            shared.strokes[device] = strokes
            spot = shared.spots[device]
        }
        show = shared.show
        lock.unlock()
        guard !events.isEmpty || show || lifted else { return }
        let from = spot
        DispatchQueue.main.async { MainActor.assumeIsolated {
            for event in events { self.did(event, from, sheet) }
            if lifted, !events.contains(where: { if case .tapped = $0 { return true } else { return false } }) { self.hold.other() }
            if show { self.window.touches(fingers, sheet) }
        } }
    }

    private var level: (kind: any Level, glide: Glide, value: Double, gone: Double, span: Double, said: Double)?
    private var steps = 0

    private func did(_ event: Strokes.Event, _ spot: CGPoint?, _ sheet: Pad.Sheet) {
        switch event {
        case .ready(let place):
            settings.on("tick") ? tick() : now(plan.glide(place))
            window.happened("\(place.name): now slide", at: place)
        case .missed(let place):
            window.happened("\(place.name): rested, but it didn't slide", at: place)
        case .began(let place):
            let glide = plan.glide(place)
            (level, steps) = (nil, 0)
            if !glide.isLevel, !trusted, !trying {
                pill.say("exclamationmark.triangle.fill", "Mint needs Accessibility for this", for: 3)
                return tell()
            }
            if !trying { hold.pointer(spot) }
            if glide.isLevel {
                let kind = Self.kind(glide)
                guard let now = kind.get() else {
                    let words = glide == .volume ? "This speaker has no volume to change" : glide == .brightness ? "This screen can't be dimmed from here" : "This keyboard has no light"
                    pill.say(glide.symbol, words, for: 2)
                    return window.happened(words)
                }
                var span = 60.0
                lock.withLock { var form = shared.form; (form.width, form.height) = (sheet.width, sheet.height); span = form.span(place) }
                level = (kind, glide, now, 0, span, now)
                show(glide, now)            // (at once, and also when it is at its end already and nothing will change)
            }
            window.happened("\(place.name): \(glide.title(upright: place.upright).lowercased())", at: place)
        case .moved(let place, let gone):
            hold.still()
            slide(place, gone)
        case .ended:
            hold.letGo()
            level = nil
        case .landed: if !trying { hold.landed() }
        case .tapped(let place):
            hold.tapped()
            window.happened("\(place.name): one tap. Tap again right away", at: place)
        case .twice(let place):
            hold.twice()
            act(place, .twice)
        case .ignored(let place, let why):
            window.happened(why == .palm ? "\(place.name): that felt like a palm" : why == .typing ? "\(place.name): you were just typing" : "\(place.name): pressed down, so it's a drag", at: place)
        }
    }

    private func slide(_ place: Place, _ gone: Double) {
        guard var now = level else {
            let glide = plan.glide(place), every = glide == .tracks ? 14.0 : 24.0
            guard glide == .tracks || glide == .desktops, trusted || trying, abs(gone - Double(steps) * every) >= every else { return }
            if glide == .tracks, steps != 0 { return }                              // one track a slide
            let on = gone > Double(steps) * every
            steps += on ? 1 : -1
            let deed = Deed(glide == .tracks ? (on ? .next : .previous) : (on ? .after : .before))
            window.happened("\(place.name): \(deed.words.lowercased())", at: place)
            tick()
            if !trying { Doing.run(deed) { [weak self] in self?.pill.say("exclamationmark.triangle.fill", $0, for: 2.5) } }
            return
        }
        // step by step, so that turning round at the end works at once
        let before = now.value, up = gone > now.gone
        now.value = min(1, max(0, before + (gone - now.gone) / now.span))
        now.gone = gone
        let changed = now.value != now.said && (abs(now.value - now.said) >= 0.004 || now.value == 0 || now.value == 1)
        if changed || (!trying && Self.speaksAgain(now.glide, now.value, up: up) && Volume().muted == true) {
            now.said = now.value
            if !trying { now.kind.set(now.value) }
            show(now.glide, now.value)
            window.happened("\(place.name): \(now.glide.title(upright: place.upright).lowercased()) \(Int((now.value * 100).rounded())) %", at: place)
        }
        if Int(before * 16) != Int(now.value * 16) || (before != now.value && (now.value == 0 || now.value == 1)) { tick() }
        level = now
    }

    /// A finger has to rest on an edge first.
    var rests: Bool { pretend == nil && settings.choice("rest") != "no" }
    var ticks: Bool { settings.on("tick") }
    var shows: Bool { settings.on("pill") }
    private static func kind(_ glide: Glide) -> any Level {
        switch glide {
        case .brightness: return Brightness()
        case .keys: return KeyLight()
        default: return Volume()
        }
    }
    private func show(_ glide: Glide, _ value: Double) {
        guard shows || trying else { return }
        pill.level(Self.sign(glide, value, muted: glide == .volume && Volume().muted == true), value)
    }
    nonisolated static func sign(_ glide: Glide, _ value: Double, muted: Bool) -> String { glide == .volume && (value == 0 || muted) ? "speaker.slash.fill" : glide.symbol }
    /// Silenced at the loudest: sliding on up changes no number, but brings the sound back, as the volume key does.
    nonisolated static func speaksAgain(_ glide: Glide, _ value: Double, up: Bool) -> Bool { glide == .volume && value == 1 && up }
    /// Without the tick the screen says that it may slide now.
    private func now(_ glide: Glide) {
        guard shows || trying else { return }
        if !glide.isLevel { pill.say(glide.symbol, "Now slide", for: 1) } else if let value = Self.kind(glide).get() { show(glide, value) }
    }

    /// A small tick under the finger.
    private func tick() { if settings.on("tick") { NSHapticFeedbackManager.defaultPerformer.perform(.alignment, performanceTime: .now) } }

    private func act(_ place: Place, _ way: Way) {
        let deed = plan.deed(place, way)
        window.happened("\(place.name), \(way.name.lowercased()): \(deed.words)", at: place)
        guard deed.isReady, !trying, !locked, !asleep, place.isFrame ? knocksAreOn : padIsOn else { return }
        if place.isCorner { tick() }
        if deed.kind.pressesKeys, !trusted {
            pill.say("exclamationmark.triangle.fill", "Mint needs Accessibility for this", for: 3)
            return tell()
        }
        Doing.run(deed) { [weak self] in self?.pill.say("exclamationmark.triangle.fill", $0, for: 2.5) }
        if deed.kind == .mute, settings.on("pill"), let muted = Volume().muted { pill.say(muted ? "speaker.slash.fill" : "speaker.wave.2.fill", muted ? "Sound off" : "Sound on") }
    }

    // --- the frame (on the sensor's thread)

    nonisolated private func felt(_ readings: [Reading]) {
        var heard: [(Knocks.Knock, Bool)] = []
        lock.lock()
        for reading in readings { if let knock = shared.knocks.feel(reading) { heard.append((knock, abs(shared.touched - knock.at) < 0.13)) } }
        lock.unlock()
        guard !heard.isEmpty else { return }
        let all = heard.map { ($0.0, $0.1 || Self.used($0.0.at)) }
        DispatchQueue.main.async { MainActor.assumeIsolated { all.forEach { self.knocked($0.0, busy: $0.1) } } }
    }

    /// A key, a click or a scroll around that time: that shook the Mac.
    nonisolated private static func used(_ at: Double) -> Bool {
        let now = Motion.now()
        return [CGEventType.keyDown, .keyUp, .flagsChanged, .leftMouseDown, .leftMouseUp, .rightMouseDown, .rightMouseUp, .scrollWheel].contains {
            now - CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: $0) > at - 0.25
        }
    }

    func knocked(_ knock: Knocks.Knock, busy: Bool) {
        if lesson != nil {
            let counts = lesson!.hear(knock, busy: busy)
            return window.learned(counts, busy: busy)
        }
        guard let ear, feeling else { return }
        guard !busy else { return pairs.clear() }
        let on = knocksAreOn || window.isOpen
        let once = on ? plan.taps(.once) : [], twice = on ? plan.taps(.twice) : []
        if window.isOpen { window.happened(ear.place(knock).map { "\($0.name): felt a tap" } ?? "Felt something, but not one of your taps", at: ear.place(knock)) }
        pairs.hear(knock, ear, once: once, twice: twice).forEach { act($0.0, $0.1) }
        DispatchQueue.main.asyncAfter(deadline: .now() + Pairs.longest + 0.2) { [weak self] in
            guard let self, let ear = self.ear, self.feeling, self.lesson == nil else { return }
            if let (place, way) = self.pairs.wait(Motion.now(), ear, once: self.plan.taps(.once)) { self.act(place, way) }
        }
    }
}
