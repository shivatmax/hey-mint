// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Mint Face ID: waits for the lock screen, has the eye look (Eye.swift), and types the password when it says yes (Lock.swift).
//
// The idea, and much of what is known about doing it on a Mac, is from Glance (https://github.com/jonnyoo/glance),
// Copyright (c) 2026 Jonathan Zhou, MIT.

import AppKit
@preconcurrency import LocalAuthentication
import OpenDirectory

@MainActor
final class FaceID: MintApp {
    enum State { case new, closed, opening, open, broken, stale, noChip }     // stale: the password in the safe is not this Mac's

    private(set) var state = State.new
    private(set) var contents = Contents()
    private(set) var camera: Answer.Why?        // .ask (macOS hasn't asked yet), .denied, .camera (there is none): what is in the way
    private var mint: Mint!
    private var safe: Safe!
    private var rules = Rules(now: Date().timeIntervalSince1970)
    private(set) var unsure = false              // the safe was opened, but macOS could not check the password in it
    private(set) var locked = false              // the keychain is, which has half of the key
    static let unsaved = "It couldn't be saved on this Mac", unsavedLocked = "It couldn't be saved: your keychain is locked"
    static let olderLocked = "Still saved the older way: your keychain was locked", olderUnsure = "Still saved the older way: it tries again at the next start"
    static let aboutSaving = [unsaved, unsavedLocked, olderLocked, olderUnsure]
    /// What went wrong last; else that the safe is still the older one.
    var note: String? { said ?? safe?.notMoved.map { $0 == .locked ? Self.olderLocked : Self.olderUnsure } }
    private var said: String?                   // why the last face could not be learned, or the last change not be saved
    private var gaze: Gaze?
    private var teaching: String?               // the id of the person who gets another look now
    private var trying: (@MainActor (String, Bool?) -> Void)?
    private var sawFace = false                 // in this look on the lock screen
    private var ownerAt = -1e9                  // when the password was given in the window
    private var checking: Gaze?, allowing: Gaze?, allowingSince = -1e9
    private var asks = Asks()
    private var window: FaceWindow?
    private lazy var pill = Pill()
    private var watch: Timer?
    private var keysBefore: UInt32 = 0
    private var busy: NSObjectProtocol?
    private var typing = false

    private var now: Double { Date().timeIntervalSince1970 }

    func start(_ mint: Mint) {
        self.mint = mint
        var none = rlimit(rlim_cur: 0, rlim_max: 0)
        setrlimit(RLIMIT_CORE, &none)               // (a crash leaves no copy of the memory)
        blinked = mint.settings.on("blink")
        safe = Safe(mint.data, halves: Kept(mint.data)) { Self.isPassword(String(decoding: $0, as: UTF8.self)) }
        listen()
        if safe.exists {
            state = .closed
            open()
        } else {
            let greeted = mint.data.appendingPathComponent("greeted")
            if !FileManager.default.fileExists(atPath: greeted.path) {
                try? Data().write(to: greeted)
                showWindow()
            }
        }
        tell()
        checkCamera(anew: true)
    }

    func changed(_ settings: Settings) {
        if settings.on("blink") != blinked { askForSpeed() }
        blinked = settings.on("blink")
        if rules.locked, !settings.on("unlock") { endLook(); pill.hide() }
        watchKeys()
        tell()
    }

    func run(_ command: String, keys: String) {
        switch command {
        case "window": showWindow()
        case "camera": allowCamera()
        case "lock":
            rules.askForPassword()
            endLook()
            LockScreen.lockNow()
        default: break
        }
    }

    func stop() {
        endLook()
        pill.hide()
        window?.close()
    }

    // --- what the page in Settings says

    var ready: Bool { state == .open && !contents.people.isEmpty && contents.password != nil }

    var words: String {
        if camera == .ask, ![.noChip, .broken, .stale].contains(state) { return "macOS has to ask you first if it may use the camera: press Allow below." }
        switch state {
        case .noChip: return "This Mac has no Secure Enclave to keep your password in."
        case .broken: return "What was saved can't be read. Start again in its window."
        case .stale: return "Your Mac's password has changed. Set it up again in its window."
        case .new: return "Not set up yet: open its window."
        case .closed where locked: return "Your keychain is locked. Wake Mint Face ID up in its window."
        case .closed where unsure: return "It couldn't be opened just now. Wake it up again in its window."
        case .closed: return "Asleep until you say it is you: open its window."
        case .opening: return "Waiting for Touch ID or your password."
        case .open:
            if contents.people.isEmpty { return "Add your face to begin." }
            if !mint.settings.on("unlock") { return "Unlocking is off." }
            if !AXIsProcessTrusted() { return "\(mint.name) may not type for you yet: allow Accessibility." }
            if !mint.settings.on("blink"), !contents.fast { return "It still waits for a blink, until you say in its window that it's you." }
            if rules.rest == .wrongPassword { return "Your Mac's password has changed: type it again in its window." }
            if camera == .denied { return "Mint Face ID may not use the camera: allow it in System Settings." }
            return "Knows \(contents.people.count == 1 ? contents.people[0].name : "\(contents.people.count) faces"). The camera is off until your Mac is locked and awake."
        }
    }

    private func tell() {
        var needs: [String] = []
        if !AXIsProcessTrusted() { needs.append("accessibility") }
        if camera == .denied { needs.append("camera") }
        mint.status(words, needs: needs)
        window?.refresh()
    }

    // --- the safe

    /// macOS asks for the person: once after each start. `asking`: the user pressed a button for it.
    func open(asking: Bool = false) {
        guard state == .closed || state == .stale || state == .broken else { return }
        guard !LockScreen.isUp() else { openLater = true; return }          // (when it is unlocked)
        openLater = false
        state = .opening
        tell()
        let context = LAContext(), safe = safe!
        context.localizedReason = "unlock this Mac with your face until you log out"
        context.touchIDAuthenticationAllowableReuseDuration = 30            // (just unlocked with a finger: no second time)
        DispatchQueue.global(qos: .userInitiated).async {
            let result = Result { try safe.open(context, asking: asking) }
            DispatchQueue.main.async { MainActor.assumeIsolated {
                guard self.state == .opening else { return }
                switch result {
                case .success(let contents):
                    (self.contents, self.state) = (contents, .open)
                    self.rules.proved(self.now)
                    if contents.fast, self.mint.settings.on("blink") { self.slowDown(asking: false) }       // (switched on meanwhile)
                case .failure(let error): self.state = [.damaged, .lost].contains(error as? SafeError) ? .broken : error as? SafeError == .notOurs ? .stale : .closed
                    self.unsure = error as? SafeError == .unsure
                    self.locked = error as? SafeError == .locked
                    self.openLater = error as? SafeError == .interrupted        // (started while nobody was here: at the next unlocking)
                }
                self.tell()
            } }
        }
    }

    private(set) var unsaved = FaceID.unsaved          // why the last change couldn't be

    @discardableResult
    private func keep(asking: Bool = true, _ change: (inout Contents) -> Void) -> Bool {
        var next = contents
        change(&next)
        do { try safe.save(next, asking: asking) } catch {
            if error as? SafeError == .noChip { state = .noChip }
            unsaved = error as? SafeError == .locked ? Self.unsavedLocked : Self.unsaved
            tell()
            return false
        }
        (contents, state) = (next, .open)
        if said.map(Self.aboutSaving.contains) == true { said = nil }
        tell()
        return true
    }

    /// Who was to go and is still there can still unlock this Mac: the window says so.
    private func keepOrSay(_ change: (inout Contents) -> Void) {
        said = keep(change) ? nil : unsaved
        tell()
    }

    /// It waits for a blink again: from now on, also if that can't be saved.
    private func slowDown(asking: Bool) {
        guard !keep(asking: asking, { $0.fast = false }) else { return }
        contents.fast = false
        said = unsaved
        tell()
    }

    /// Whoever adds a face can open this Mac from then on: so it has to be the owner. (Who just gave the password is.)
    private func owner(_ why: String, then: @escaping @MainActor () -> Void) {
        if now - ownerAt < 60 { return then() }
        guard !asking else { return }
        asking = true
        let context = LAContext()
        context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: why) { yes, _ in
            DispatchQueue.main.async { withExtendedLifetime(context) { MainActor.assumeIsolated {
                self.asking = false
                if yes { then() }
            } } }
        }
    }

    var unlocks: Bool { mint.settings.on("unlock") }
    var waitsForBlink: Bool { mint.settings.on("blink") || !contents.fast }
    var passwordIsOld: Bool { rules.rest == .wrongPassword }
    var wantsSpeed: Bool { state == .open && contents.password != nil && !mint.settings.on("blink") && !contents.fast }
    private var asking = false
    private var blinked = true                  // how the switch was

    /// Without the blink a photo gets in far more easily: so only the owner may switch it off. On again is free.
    func askForSpeed() {
        guard state == .open, contents.password != nil else { return }
        let wanted = !mint.settings.on("blink")
        if !wanted, contents.fast { slowDown(asking: true) }
        guard wanted, !contents.fast, !LockScreen.isUp() else { return }
        owner("unlock this Mac without waiting for a blink") { [weak self] in
            guard let self, state == .open, !mint.settings.on("blink") else { return }
            keepOrSay { $0.fast = true }
        }
    }

    // --- faces (the window's buttons)

    func addFace(to person: Person? = nil) {
        guard state == .open, contents.password != nil else { return }
        said = nil
        owner(person == nil ? "add a face that can unlock this Mac" : "teach Mint another look of \(person!.name)") { [weak self] in
            guard let self, state == .open, !LockScreen.isUp() else { return }
            endLook()
            teaching = person?.id
            gaze = Gaze(Ask(kind: .teach)) { answer in
                switch answer.kind {
                case .taught where answer.prints?.isEmpty == false:
                    let prints = answer.prints!
                    self.camera = nil
                    let isKept = self.keep { contents in
                        if let model = answer.camera, !contents.cameras.contains(model) { contents.cameras.append(model) }
                        if let person {
                            guard let at = contents.people.firstIndex(where: { $0.id == person.id }) else { return }       // (removed meanwhile)
                            contents.people[at].learn(prints)
                        } else {
                            contents.people.append(Person(id: UUID().uuidString, name: self.freeName(contents.people), prints: prints))
                        }
                    }
                    if !isKept { self.said = self.unsaved }
                case .no:
                    self.camera = answer.why
                    self.said = Self.inWords(answer.why)
                default: break
                }
                if [.taught, .no, .cancelled].contains(answer.kind) {
                    if answer.kind == .taught, let last = self.gaze {       // (it says "Done" for a moment; its camera is off)
                        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { withExtendedLifetime(last) {} }
                    }
                    self.gaze = nil
                    self.teaching = nil
                    self.tell()
                    self.showWindow()
                }
            }
        }
    }

    private func freeName(_ people: [Person]) -> String {
        let own = NSFullUserName().split(separator: " ").first.map { String($0.prefix(24)) } ?? "Me"
        if people.isEmpty { return own }
        return (2...).lazy.map { "Face \($0)" }.first { name in !people.contains { $0.name == name } }!
    }

    /// A name is shown, also on the lock screen: never the password, typed into the wrong box.
    nonisolated static func mayBeName(_ name: String, _ password: Data?) -> Bool {
        !name.isEmpty && password.map { String(decoding: $0, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines).prefix(24) != name } ?? true
    }

    func rename(_ person: Person, _ name: String) {
        let name = String(name.trimmingCharacters(in: .whitespacesAndNewlines).prefix(24))
        guard !name.isEmpty, name != person.name else { return }
        guard Self.mayBeName(name, contents.password) else { return }
        keepOrSay { contents in contents.people.firstIndex { $0.id == person.id }.map { contents.people[$0].name = name } }
    }

    func remove(_ person: Person) {
        if teaching == person.id { endLook() }
        keepOrSay { $0.people.removeAll { $0.id == person.id } }
    }

    private var forgets = 0
    func forgetAll() {
        forgets += 1
        endLook()
        safe.destroy()
        contents = Contents()
        said = nil
        state = .new
        tell()
    }

    /// Checked with macOS before it is kept: a wrong one would be typed into the lock screen.
    /// `done` gets what went wrong.
    func setPassword(_ words: String, done: @escaping @MainActor (String?) -> Void) {
        let before = forgets
        DispatchQueue.global(qos: .userInitiated).async {
            let right = Self.isPassword(words)
            DispatchQueue.main.async { MainActor.assumeIsolated {
                guard self.forgets == before else { return done(nil) }        // (all was forgotten while macOS was looking)
                guard let right else { return done("macOS couldn't check it just now. Try again in a moment.") }
                guard right else { return done("That isn't this Mac's password. Nothing was saved.") }
                guard self.state == .open || self.state == .new else { return done(nil) }
                guard self.keep({ $0.password = Data(words.utf8) }) else { return done(self.unsaved + ".") }
                self.rules.newPassword()
                self.rules.proved(self.now)
                self.ownerAt = self.now
                self.tell()
                done(nil)
            } }
        }
    }

    /// nil: macOS could not say (the account is locked for a while, or its directory is not there).
    nonisolated static func isPassword(_ words: String) -> Bool? {
        guard !words.isEmpty else { return false }
        guard let node = try? ODNode(session: ODSession.default(), type: ODNodeType(kODNodeTypeAuthentication)),
              let me = try? node.record(withRecordType: kODRecordTypeUsers, name: NSUserName(), attributes: nil) else { return nil }
        do { try me.verifyPassword(words) } catch let error as NSError { return Safe.meansWrong(error) }
        return true
    }

    /// Looks as on the lock screen, and unlocks nothing.
    func tryIt(_ say: @escaping @MainActor (String, Bool?) -> Void) {
        guard gaze == nil, !contents.people.isEmpty else { return }
        say("Look at the camera", nil)
        trying = say
        let from = now
        gaze = Gaze(question) { answer in
            switch answer.kind {
            case .seeing: say(answer.why == .blink ? "It's you. Now blink" : answer.why == .nobody ? "I don't see anyone" : "Looking for you", nil)
            case .yes:
                let name = self.contents.people.first { $0.id == answer.id }?.name ?? ""
                self.camera = nil
                say("That's \(name). \((self.now - from).formatted(.number.precision(.fractionLength(1)))) seconds", true)
            case .no:
                self.camera = answer.why
                say(Self.inWords(answer.why), false)
            default: break
            }
            if answer.kind == .yes || answer.kind == .no { self.gaze = nil; self.trying = nil; self.tell() }
        }
        if gaze == nil { trying = nil; say(Self.inWords(nil), false) }
    }

    private var question: Ask { Ask(kind: .look, people: contents.people, blink: mint.settings.on("blink") || !contents.fast, cameras: contents.cameras) }

    private var trusted = AXIsProcessTrusted()

    /// When to look whether macOS lets it use the camera.
    struct Asks {
        private(set) var owed = false           // it was wanted while the Mac was locked: at the next chance
        mutating func now(anew: Bool, known: Bool, free: Bool) -> Bool {
            guard anew || owed || known else { return false }
            owed = !free
            return free
        }
    }
    /// May it use the camera? (Looks at nothing, and asks nobody.) `anew`: also when nothing is known to be in the way.
    /// `often`: another app came to the front, maybe System Settings. (Before macOS has asked, that one has no switch for it.)
    func checkCamera(anew: Bool = false, often: Bool = false) {
        if trusted != AXIsProcessTrusted() { trusted.toggle(); tell() }
        let free = gaze == nil && checking == nil && !rules.locked && !LockScreen.isUp()
        guard asks.now(anew: anew, known: camera != nil && !(often && camera == .ask), free: free) else { return }
        checking = Gaze(Ask(kind: .may)) { answer in
            self.checking = nil
            self.found(Self.inTheWay(answer, before: self.camera))
        }
    }
    private func found(_ new: Answer.Why?) {
        guard new != camera else { return }
        camera = new
        said = nil
        tell()
    }
    /// What an answer about the camera means. (With none at all nobody has to be told, unless one was looked for: a Mac may be closed on a desk.)
    nonisolated static func inTheWay(_ answer: Answer, before: Answer.Why?) -> Answer.Why? {
        switch answer.why {
        case .ask: return .ask
        case .denied, .refused: return .denied
        case .camera: return before == nil || before == .camera ? before : nil
        default: return answer.kind == .yes ? nil : before
        }
    }

    /// The button: macOS asks, in the name of Mint Face ID. Once it has been refused macOS asks no more, and System Settings has the switch.
    func allowCamera() {
        guard !rules.locked, !LockScreen.isUp() else { return }
        guard gaze == nil else { return pill.show("faceid", "It's looking right now", for: 2.5) }
        if allowing != nil {
            guard now - allowingSince > 60 else { return pill.show("faceid", "macOS is asking already: look for its question", for: 3) }
            allowing?.stop()                    // (its question is gone, and nobody answered it)
        }
        allowingSince = now
        allowing = Gaze(Ask(kind: .allow)) { answer in
            self.allowing = nil
            self.found(Self.inTheWay(answer, before: self.camera))
            switch answer.why {
            case .denied: NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Camera")!)
            case .refused, .ask: break
            case .camera: self.pill.show("faceid", "No camera found", for: 2.5)
            default: self.pill.show("faceid", answer.kind == .yes ? "The camera is allowed" : "That didn't work. Try again", for: 2.5)
            }
        }
        if allowing == nil { pill.show("faceid", "That didn't work. Try again", for: 2.5) }
    }

    static func inWords(_ why: Answer.Why?) -> String {
        switch why {
        case .stranger: return "I don't know this face"
        case .flat: return "That looks like a picture. More light helps"
        case .nobody: return "I didn't see a face"
        case .time: return "I'm not sure. Try more light, or add a look"
        case .denied, .refused, .ask: return "I may not use the camera yet"
        case .camera: return "No camera, or a new one: add a look with it"
        default: return "That didn't work. Try again"
        }
    }

    func windowClosed() { if !rules.locked { endLook() } }

    func showWindow() {
        guard !LockScreen.isUp() else { return }
        if window == nil { window = FaceWindow(self) }
        window?.show()
        if state == .closed { open() }
    }

    // --- the lock screen

    private func listen() {
        let everyone = DistributedNotificationCenter.default(), workspace = NSWorkspace.shared.notificationCenter
        func hear(_ center: NotificationCenter, _ name: String, _ job: @escaping @MainActor () -> Void) {
            center.addObserver(forName: Notification.Name(name), object: nil, queue: .main) { _ in MainActor.assumeIsolated { job() } }
        }
        hear(everyone, "com.apple.screenIsLocked") { [weak self] in self?.locked() }
        hear(everyone, "com.apple.screenIsUnlocked") { [weak self] in LockScreen.going(); self?.unlocked() }
        for name in ["com.apple.screenLockUIIsHidden", "com.apple.shieldWindowLowered"] {      // (they only ever stop the typing)
            everyone.addObserver(forName: Notification.Name(name), object: nil, queue: nil) { _ in LockScreen.going() }
        }
        hear(everyone, "com.apple.screensaver.didstop") { [weak self] in self?.woke() }
        hear(workspace, NSWorkspace.screensDidWakeNotification.rawValue) { [weak self] in self?.woke() }
        hear(workspace, NSWorkspace.screensDidSleepNotification.rawValue) { [weak self] in self?.slept() }
        hear(workspace, NSWorkspace.willSleepNotification.rawValue) { [weak self] in self?.slept() }
        hear(workspace, NSWorkspace.sessionDidResignActiveNotification.rawValue) { [weak self] in self?.slept() }     // (another user's turn)
        hear(workspace, NSWorkspace.sessionDidBecomeActiveNotification.rawValue) { [weak self] in
            self?.rules.back()
            self?.watchKeys()
            if LockScreen.isUp() { self?.locked() } else { self?.unlocked() }
        }
        hear(workspace, NSWorkspace.didActivateApplicationNotification.rawValue) { [weak self] in       // (back from System Settings)
            self?.checkCamera(often: true)
        }
        if LockScreen.isUp() { locked() }
    }

    private var armed: Bool { ready && mint.settings.on("unlock") && AXIsProcessTrusted() }

    private func locked(_ more: Int = 10) {
        guard LockScreen.isUp() else {          // it is said a moment before it is so
            if more > 0 { DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak self] in MainActor.assumeIsolated { self?.locked(more - 1) } } }
            return
        }
        window?.close()
        if !rules.locked { endLook() }          // (a face that is being added)
        let look = rules.lock(now)
        watchKeys()
        if look { begin() }
    }

    private func unlocked(_ more: Int = 15) {
        guard LockScreen.isOpen() else {
            if more > 0 { DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { [weak self] in MainActor.assumeIsolated { self?.unlocked(more - 1) } } }
            return
        }
        rules.unlock(now, byKeys: LockScreen.sinceKey < 5)
        if rules.doubtsPassword, let password = contents.password {
            DispatchQueue.global(qos: .utility).async {
                guard let right = Self.isPassword(String(decoding: password, as: UTF8.self)) else { return }
                DispatchQueue.main.async { MainActor.assumeIsolated {
                    guard self.contents.password == password else { return }         // (there is a new one by now)
                    self.rules.passwordIs(right)
                    self.watchKeys()                // (it may be locked again)
                    self.tell()
                } }
            }
        }
        endLook()
        watchKeys()
        pill.hide()
        tell()
        checkCamera()
        if openLater { open() }                 // the app was started while the Mac was locked, or its question went away
    }
    private var openLater = false

    private func woke() {
        let look = rules.wake(now)
        watchKeys()
        if look, LockScreen.isUp() { begin() }
    }

    private func slept() {
        rules.sleep()
        watchKeys()
        giveUp()
        pill.hide()
    }

    /// While the lock screen is lit and nobody is being looked at: has a key been pressed? (macOS sends no word of it.)
    private func watchKeys() {
        let wanted = armed && rules.locked && rules.awake && rules.rest == nil
        guard wanted != (watch != nil) else { return }
        watch?.invalidate()
        watch = nil
        guard wanted else { return }
        let timer = Timer(timeInterval: 0.4, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                if self.gaze != nil { return self.stepAside() }
                guard !self.typing, self.rules.touched(self.now, ago: LockScreen.sinceTouched), LockScreen.isUp() else { return }
                self.begin()
            }
        }
        timer.tolerance = 0.1
        RunLoop.main.add(timer, forMode: .common)
        watch = timer
    }

    private func begin() {
        guard armed, gaze == nil, !typing else { return }
        keysBefore = LockScreen.keysPressed
        sawFace = false
        busy = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "Looking for a face")
        gaze = Gaze(question) { [weak self] in self?.saw($0) }
        if gaze == nil { rest() }
    }

    /// The password is being typed by hand: stay out of it.
    private func stepAside() {
        guard LockScreen.keysPressed &- keysBefore > 2 else { return }
        giveUp()
        pill.hide()
    }

    /// Ends a look on the lock screen before it was over. It counts if there was a face: else one could try for ever, a key at a time.
    private func giveUp() {
        let began = gaze != nil && rules.locked
        endLook()
        if began { rules.looked(now, sawFace ? .time : nil) }
    }

    private func saw(_ answer: Answer) {
        stepAside()
        guard gaze != nil else { return }
        switch answer.kind {
        case .camera: pill.show("faceid", "Looking for you")
        case .seeing:
            if answer.why != .nobody { sawFace = true }
            if answer.why == .blink { pill.show("eye", "Blink to unlock") } else { pill.show("faceid", "Looking for you") }
        case .yes:
            gaze = nil
            camera = nil
            rules.looked(now, nil)
            unlock(contents.people.first { $0.id == answer.id })
        case .no:
            endLook()
            let before = camera
            camera = [.denied, .ask, .camera].contains(answer.why) ? answer.why : nil
            rules.looked(now, answer.why)
            watchKeys()
            if rules.rest == .tooManyTries { pill.show("lock.fill", "Use your password this time", for: 4) }
            else if answer.why == .nobody || answer.why == Answer.Why.none { pill.hide() }
            else { pill.show("faceid", Self.inWords(answer.why), for: 3) }
            if camera != before || rules.rest != nil { tell() }
        default: break
        }
    }

    private func unlock(_ person: Person?) {
        guard let person, let password = contents.password, rules.mayType(now), LockScreen.isUp() else { return rest() }
        pill.show("checkmark.circle.fill", "Hello, \(person.name)", Look.mint)
        typing = true
        rules.typing(now)
        let settled = max(0, 0.35 - (now - rules.wokeAt))       // the lock screen needs a moment before it takes keys
        DispatchQueue.global(qos: .userInteractive).asyncAfter(deadline: .now() + settled) {
            let typed = Typist.unlock(password)
            DispatchQueue.main.async { MainActor.assumeIsolated {
                if typed == .notAllowed || typed == .failed { self.mint.log("the password couldn't be typed: \(typed)") }
                if typed == .done { return self.waitForDoor(12) }
                self.rules.notTyped()
                self.typing = false                     // (nothing was typed, so nothing was wrong with the password)
                self.pill.hide()
                self.rules.looked(self.now, nil)
                self.watchKeys()
                self.rest()
                self.tell()
            } }
        }
    }

    /// It opens within a moment, or the password was not right.
    private func waitForDoor(_ left: Int) {
        if !LockScreen.isUp() { typing = false; return rest() }         // (unlocked() does the rest)
        if left > 0 {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { MainActor.assumeIsolated { self.waitForDoor(left - 1) } }
            return
        }
        typing = false
        rules.inVain()
        rules.looked(now, nil)
        watchKeys()
        pill.show("lock.fill", "Use your password this time", for: 4)
        rest()
        tell()
    }

    private func rest() {
        busy.map { ProcessInfo.processInfo.endActivity($0) }
        busy = nil
    }

    private func endLook() {
        gaze?.stop()
        gaze = nil
        teaching = nil
        rest()
        let say = trying
        trying = nil
        say?("", nil)
    }
}
