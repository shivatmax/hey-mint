// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Mint Keyboard: every key you press sounds like a real keyboard, or like something nicer.

import AppKit

@MainActor
final class Keyboard: MintApp {
    private(set) var state = State()
    private weak var mint: Mint?
    private var settings = Settings(), file = URL(fileURLWithPath: "/dev/null"), folder = URL(fileURLWithPath: "/dev/null")
    nonisolated private let engine = Engine()
    private lazy var listener = Listener { [weak self] in self?.heard($0) }
    nonisolated(unsafe) private var hush: Hush?                                   // (made once, before the first key is heard)
    private var seen = Hush.Seen(), window: Other?, opening: String?
    private let making = DispatchQueue(label: "keyboard.making", qos: .userInitiated)
    private var made = 0, turn = 0, again: Timer?, saving: DispatchWorkItem?

    /// What the listening thread needs to know.
    private struct Now { var plays = false, wide = true, up = true, volume = 0.6, watched = false, minds = false }
    private let lock = NSLock()
    nonisolated(unsafe) private var now = Now()

    var packs: URL { folder.appendingPathComponent("packs") }
    var sounds: URL { folder.appendingPathComponent("sounds") }

    func start(_ mint: Mint) {
        (self.mint, settings, folder) = (mint, mint.settings, mint.data)
        file = folder.appendingPathComponent("keyboard.json")
        state = State.read(file)
        hush = Hush { [weak self] in self?.seen = $0; self?.settle() }
        let center = NSWorkspace.shared.notificationCenter
        center.addObserver(forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main) { [weak self] _ in MainActor.assumeIsolated { self?.settle() } }
        center.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { [weak self] _ in MainActor.assumeIsolated { self?.engine.reset(); self?.settle() } }
        make()
        settle()
        let greeted = folder.appendingPathComponent("greeted")
        if !FileManager.default.fileExists(atPath: greeted.path) {              // the first time: show what there is
            try? Data().write(to: greeted)
            open()
        }
    }
    func changed(_ settings: Settings) {
        let clicks = self.settings.on("clicks")
        self.settings = settings
        if settings.on("clicks") != clicks { make() }
        settle()
    }
    func stop() {
        saving?.perform()
        window?.hangUp()
        listener.stop()
        engine.reset(wait: true)
    }

    // --- what it can be asked

    func run(_ command: String, keys: String) {
        switch command {
        case "toggle": change { $0.silent.toggle() }
        case "next": change { $0.next(); $0.silent = false }; demo()
        case "louder": change { $0.level = Self.step($0.level, 0.1); $0.silent = false }; demo(short: true)
        case "quieter": change { $0.level = Self.step($0.level, -0.1) }; demo(short: true)
        default: open()
        }
    }
    nonisolated static func step(_ level: Double, _ by: Double) -> Double { min(1, max(0.05, ((level + by) * 20).rounded() / 20)) }

    func asked(_ command: String, words: String) -> String? {
        guard command == "set" else { return nil }
        guard let wish = Wish(words, state.all) else { return "FAILED: there is no keyboard called “\(words)”. There are: \(state.all.map(\.name).joined(separator: ", "))." }
        switch wish {
        case .board(let board): change { $0.board = board.id; $0.silent = false }; demo(); return "The keyboard sounds like \(board.name) now." + (quiet.map { " \($0)." } ?? "")
        case .level(let level): change { if level > 0 { $0.level = max(0.05, level) }; $0.silent = level == 0 }; demo(short: true); return level == 0 ? "The keyboard is silent now." : "The keyboard is at \(Int((level * 100).rounded())) % now."
        case .by(let by): change { $0.level = Self.step($0.level, by); $0.silent = false }; demo(short: true); return "The keyboard is at \(Int((state.level * 100).rounded())) % now."
        case .mouse: return "FAILED: the clicks of the mouse have a switch of their own, “Clicks of the mouse and trackpad” on Mint Keyboard's page in Settings ▸ Mint apps, and in its widget."
        case .silent(let on): change { $0.silent = on }; return on ? "The keyboard is silent now." : "The keyboard sounds again."
        }
    }

    // --- its state

    /// A change that didn't come from the window: the window is told.
    private func change(_ how: (inout State) -> Void) {
        let before = state
        how(&state)
        guard state != before else { return }
        turn += 1
        took(before)
        tellWindow()
    }
    private func took(_ before: State) {
        if before.board != state.board || before.own != state.own || before.keys != state.keys { make() }
        save()
        settle()
    }
    private func save() {
        saving?.cancel()
        let job = DispatchWorkItem { [weak self] in
            guard let self else { return }
            saving = nil
            do { try state.write(file) } catch { mint?.log("the keyboard could not be written: \(error.localizedDescription)") }
        }
        saving = job
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4, execute: job)
    }

    /// The sounds, made aside: while a slider moves, only the last wish is made.
    private func make() {
        made += 1
        let mine = made, state = state, packs = packs, sounds = sounds, clicks = settings.on("clicks")
        making.async { [weak self, engine] in
            guard DispatchQueue.main.sync(execute: { self?.made == mine }) else { return }
            defer { Thread.sleep(forTimeInterval: 0.06) }                           // (at most some ten times a second, however fast a slider moves)
            engine.use(Bank(state, packs: packs, sounds: sounds, clicks: clicks))
        }
    }

    /// Why nothing sounds although it is on.
    private var quiet: String? {
        if !AXIsProcessTrusted() && !listener.hears { return "Mint needs Accessibility to hear the keys" }
        if settings.on("calls"), !seen.talker.isEmpty { return "Silent while \(seen.talker) uses the microphone" }
        if settings.choice("where") == "phones", !seen.phones { return "Silent until you use headphones" }
        if let front = NSWorkspace.shared.frontmostApplication, let bundle = front.bundleIdentifier, settings.apps("skip").contains(bundle) { return "Silent in \(front.localizedName ?? "this app")" }
        return nil
    }

    private func settle() {
        let wanted = !state.silent || window != nil
        if wanted {
            if !listener.start(clicks: settings.on("clicks")), again == nil {        // (as soon as Mint may, without being asked)
                again = Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { [weak self] timer in
                    MainActor.assumeIsolated { guard let self, self.wantsKeys, !self.listener.start(clicks: self.settings.on("clicks")) else { timer.invalidate(); self?.again = nil; self?.settle(); return } }
                }
            }
        } else { listener.stop() }
        hush?.minds(phones: settings.choice("where") == "phones")
        if now.minds != (!state.silent && settings.on("calls")) { hush?.glance() }
        let why = quiet
        lock.withLock { now = Now(plays: !state.silent && why == nil, wide: settings.on("wide"), up: settings.on("up"), volume: state.level, watched: window != nil, minds: !state.silent && settings.on("calls")) }
        let words = state.silent ? "Sounds are off" : why ?? "\(state.now.name), at \(Int((state.level * 100).rounded())) %"
        mint?.status(words, needs: AXIsProcessTrusted() || listener.hears ? [] : ["accessibility"])
        window?.say(["quiet": state.silent ? "" : why ?? ""])
    }
    private var wantsKeys: Bool { !state.silent || window != nil }

    // --- keys (on the listening thread)

    nonisolated private func heard(_ heard: Listener.Heard) {
        let now = lock.withLock { self.now }
        if now.minds { hush?.glance() }
        switch heard {
        case .key(let code, let down):
            if now.plays, down || now.up { engine.key(code, down: down, wide: now.wide, volume: now.volume) }
            if now.watched { DispatchQueue.main.async { MainActor.assumeIsolated { self.window?.say(["key": code, "down": down]) } } }
        case .mouse(let down): if now.plays { engine.mouse(down: down, volume: now.volume) }
        }
    }

    /// A few keys, so that a new keyboard is heard at once.
    private func demo(short: Bool = false) { sample(short ? [38] : [17, 4, 34, 1, 49]) }
    private var sampled: Set<Int> = []
    private func sample(_ codes: [Int]) {
        let mine = made
        making.async { [weak self] in                                               // (behind the new sounds)
            DispatchQueue.main.async { MainActor.assumeIsolated {
                for (n, code) in codes.enumerated() {
                    for down in [true, false] {
                        DispatchQueue.main.asyncAfter(deadline: .now() + Double(n) * 0.12 + (down ? 0 : 0.07)) { [weak self] in
                            guard let self, down ? self.made == mine : self.sampled.remove(code) != nil else { return }     // (what went down comes up in any case, and nothing else)
                            if down { self.sampled.insert(code) }
                            self.touch(code, down)
                            self.window?.say(["key": code, "down": down])
                        }
                    }
                }
            } }
        }
    }
    /// Clicks in the window and samples keep to the rules of the keys: not when it is off, not in a call, and only in headphones if so wished.
    private var isSkipped: Bool { NSWorkspace.shared.frontmostApplication?.bundleIdentifier.map(settings.apps("skip").contains) ?? false }
    private var maySound: Bool { !state.silent && !isSkipped && !(settings.on("calls") && !seen.talker.isEmpty) && !(settings.choice("where") == "phones" && !seen.phones) }
    private func touch(_ code: Int, _ down: Bool) {
        hush?.glance()
        guard down || settings.on("up"), maySound else { return }
        engine.key(code, down: down, wide: settings.on("wide"), volume: state.level)
    }

    // --- the window

    private func open() {
        if let window { return window.say(["show": true]) }
        window = Other(["--window", folder.path], heard: { [weak self] in self?.said($0) }, ended: { [weak self] in self?.window = nil; self?.settle() })
        if window == nil { mint?.log("the window could not be opened") }
        tellWindow()
        settle()
    }
    private func tellWindow() { window?.say(["state": state.said, "turn": turn]) }

    private func said(_ said: [String: Any]) {
        if let new = State(said: said["state"]) {
            // something was chosen by voice or a shortcut that the window didn't know yet: the later one counts, and both know it
            guard said["turn"] as? Int ?? turn == turn else { return tellWindow() }
            let before = state
            state = new
            if before != new { took(before) }
        }
        if let code = said["key"] as? Int, let down = said["down"] as? Bool { touch(code, down) }
        if said["demo"] as? Bool == true { demo() }
        if let code = said["ring"] as? Int { sample([code]) }
        if said["settings"] as? Bool == true { mint?.openSettings() }
    }
}
