// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
// Mint.app: the launcher, and Mint Ear.
//
// Mint (the Python app, ~260 MB) runs as a CHILD of this process, so macOS
// attributes its privacy requests (microphone, Accessibility, Calendars) to
// Mint.app. When Mint has been asleep and idle for a while it unloads itself
// (exit code 75, mint/app/ear.py). Mint Ear then stands in for it:
//
// * this process (~8 MB): the same menu-bar glyph, the orb as Mint left it, ⌘J,
//   and `mint --say`; any of them starts Mint again;
// * the listener, `Mint --ear-helper` (Listener.swift, ~22 MB): the microphone
//   and the same "Hey Mint" detector. It hands the words heard to the new Mint
//   over a local socket, and exits once Mint's microphone has taken over - so
//   while Mint runs, the Ear costs ~8 MB, as the plain launcher did.
//
// Exit codes from Mint: 0 = quit (the Ear quits too), 75 = unloaded (the Ear
// takes over), 76 = restart now (the display mode changed: orb <-> notch, or
// Restart Mint), anything else = it crashed (logged; the Ear takes over, so the
// next "Hey Mint" starts it fresh).
//
// While Mint runs, the Ear also watches its heartbeat (Watchdog.swift): a Mint
// whose main thread stopped responding gets a menu-bar item to restart it, its
// stacks logged, and after ~40 s it is stopped and started again. ⌃⌥⌘M restarts
// Mint from here at any time.

import AppKit
import Foundation

enum Bundled {
    static let info = Bundle.main.infoDictionary ?? [:]
    /// install.sh writes MintProjectRoot; a downloaded release works it out itself (Packaged.swift).
    static let root: String = {
        if let root = info["MintProjectRoot"] as? String, !root.isEmpty { return root }
        return Packaged.isPackaged ? Packaged.root : ""
    }()
    static let arguments = info["MintArguments"] as? [String] ?? ["--hands-free"]
}
let unloadedCode: Int32 = 75
let unloadedHoveredCode: Int32 = 77       // unloaded while the pointer moved on the notch: start Mint again at once

/// What the Ear does when Mint exits with `status`: 75 = unloaded, listen; 77 = unloaded while the pointer moved on the
/// notch (mint/app/ear.py unload_code): listen, and start Mint again once. Pure, for checking.
func unloadOutcome(status: Int32) -> (unloaded: Bool, wakeAgain: Bool) {
    (status == unloadedCode || status == unloadedHoveredCode, status == unloadedHoveredCode)
}
let restartCode: Int32 = 76
let switchedCode: Int32 = 79              // "Notch and chat" was switched on or off: start again, onto Settings

final class Controller: NSObject, NSApplicationDelegate {
    lazy var ui = EarUI(root: Bundled.root)
    var child: Process?
    var listener: Process?
    var listenerInput: FileHandle?
    var listening = false             // Mint is not loaded: the Ear stands in
    var launching = false
    var opensUp = false               // Mint says its local.mint.open observers exist (mint/app/main.py); until then asks are queued
    var quitting = false
    var pendingSay: [String] = []
    var prefsStamp: Date?
    var prefsWatcher: FileWatcher?    // settings.json, by kernel events (no polling)
    var listenerFailures = 0
    var restarts: [Date] = []
    var automationTimer: Timer?
    var automationTried: (due: Double, at: Date)?
    let watchdog = Watchdog()
    let lite = LiteSupervisor()       // Mint Lite (dictation, clipboard): always running, whether or not Mint is loaded
    var unloadedBefore = false        // the Mint that ran last unloaded itself (idle): the next start is a reload, not news
    var restartAsked = false          // the user asked (menu, ⌃⌥⌘M): start Mint again whatever its exit
    var onlySettings = false          // the child is Settings on its own ("Notch and chat" is off)
    var hangStopped = false           // the watchdog stopped a hung Mint: start it again (with the crash cap)

    func applicationDidFinishLaunching(_ notification: Notification) {
        signal(SIGPIPE, SIG_IGN)
        ui.onOpen = { [weak self] what in self?.launch(reason: what) }
        ui.onQuit = { [weak self] in self?.quitAll() }
        watchdog.onRestart = { [weak self] reason in self?.askRestart(reason: reason) }
        watchdog.onQuit = { [weak self] in self?.quitAll("the watchdog's menu") }
        watchdog.onHung = { [weak self] _ in self?.stopHung() }
        watchdog.registerHotKey()
        // `mint --say "…"` posts this. Unloaded (or still starting), Mint cannot
        // hear it: keep the text, start Mint, and post it again once Mint is up.
        DistributedNotificationCenter.default().addObserver(forName: Notification.Name("local.mint.say"), object: nil,
                                                            queue: .main) { [weak self] note in
            guard let self, let text = note.object as? String, !text.isEmpty else { return }
            if !Settings.talk() {
                Log.write("[ear] a request came, but Notch and chat is off")
            } else if self.child == nil {
                self.pendingSay.append(text)
                self.launch(reason: "say")
            } else if self.launching {
                self.pendingSay.append(text)
            }
        }
        // The same as ⌘J / the orb / "Open Mint" (object: "console" or "settings"): for tests
        // and scripts, like `mint --say`.
        DistributedNotificationCenter.default().addObserver(forName: Notification.Name("local.mint.open"), object: nil,
                                                            queue: .main) { [weak self] note in
            guard let self else { return }
            let asked = note.object as? String ?? ""
            // Not for the Ear: pause / resume (Mint Lite writes the flag itself while Mint rests; a loaded Mint answers) and
            // sleep (only a loaded Mint can).
            if asked == "pause" || asked == "resume" || asked == "sleep" { return }
            if self.child != nil {
                // Mint is still loading and cannot hear it yet: keep it, Mint answers when it is up (pending-open). Once
                // Mint said its observers are up (opens-ready) nothing is queued: they answer it themselves.
                if !self.opensUp { self.queueOpen(asked) }
                return
            }
            // "files": Finder's Quick Action (mint/tools/file_ops.py) left a request - Mint opens File Actions, not the chat.
            // "talk": the menu bar icon's Talk to Mint - start Mint, then wake it (queued).
            if !Settings.talk() {
                // Mint Lite answers "files" itself then; a request to stop or answer something has nobody to go to.
                if ["settings", "talk", "console", ""].contains(asked) { self.launch(reason: "settings") }
                return
            }
            if asked == "talk" { self.queueOpen("talk") }
            self.launch(reason: asked == "settings" ? "settings" : asked == "files" ? "files" : asked == "talk" ? "launch" : "console")
        }
        // Restart Mint from a script or a test, like ⌃⌥⌘M but without asking.
        DistributedNotificationCenter.default().addObserver(forName: Notification.Name("local.mint.restart"), object: nil,
                                                            queue: .main) { [weak self] _ in
            guard let self, let child = self.child, child.isRunning else { return }
            self.restartMint(child, reason: "local.mint.restart")
        }
        // Mint's observers for local.mint.open exist (it posts this after "ready", once it has answered what was queued).
        DistributedNotificationCenter.default().addObserver(forName: Notification.Name("local.mint.opens-ready"), object: nil,
                                                            queue: .main) { [weak self] _ in
            guard let self else { return }
            self.opensUp = true
            // Mint answers what was queued right after this note; anything left two seconds on is stale: gone.
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in self?.clearQueued() }
        }
        // Mint Lite shows (and owns) the menu bar icon: the Ear's small one goes; when Lite stops it may come back.
        DistributedNotificationCenter.default().addObserver(forName: Notification.Name("local.mint.lite-owns-menubar"), object: nil,
                                                            queue: .main) { [weak self] _ in self?.syncItem() }
        lite.onChange = { [weak self] in self?.syncItem() }
        // Mint's own "ready" (it posts it whether or not a listener handed over).
        DistributedNotificationCenter.default().addObserver(forName: Notification.Name("local.mint.ready"), object: nil,
                                                            queue: .main) { [weak self] _ in self?.fromListener("READY") }
        // The Ear's own small icon only if Lite has not taken the icon within a few seconds (a start, not a poll).
        DispatchQueue.main.asyncAfter(deadline: .now() + 6) { [weak self] in self?.syncItem() }
        lite.start()                      // before Mint: fn works while Mint is still loading, and when it is unloaded
        launch(reason: "launch")          // opening Mint.app opens Mint, as always
        // Automations (mint/tools/automations.py): Mint writes when the next one is due (`automations-next`); the Ear
        // sleeps until then (scheduleAutomations, from listen()) instead of looking every 30 s.
    }

    /// The app icon clicked while Hey Mint already runs (Dock, Launchpad, Spotlight, Finder, `open`). Not running Mint:
    /// start it, onto Settings (the one window that always shows, even for a Mint that stays hidden). Running: Mint shows
    /// setup again if unfinished, else Settings.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if child == nil {
            launch(reason: "settings")
        } else if !opensUp {
            queueOpen("settings")                       // still loading: Mint opens Settings when it is up (pending-open)
        } else {
            DistributedNotificationCenter.default().postNotificationName(
                Notification.Name("local.mint.reopen"), object: nil, userInfo: nil, deliverImmediately: true)
        }
        return false
    }

    /// What was asked while Mint is not up yet: "<epoch> <what>" lines in pending-open, which Mint reads and answers at
    /// start (mint/app/main.py run_pending_opens; lines older than two minutes are dropped).
    func queueOpen(_ what: String) {
        guard ["settings", "talk", "console"].contains(what) else { return }    // only what Mint can answer; never the raw string
        let folder = Bundled.root
        let millis = Int(Date().timeIntervalSince1970 * 1000)
        // One small file per ask, "<epoch ms> <what>": written aside under a name the pending-open.* glob cannot match, then
        // renamed into place - Mint never reads half a line, and nothing is rewritten, so Mint removing the queue can never
        // bring an old line back (a note is read once or lost).
        let name = "pending-open.\(String(format: "%013d", millis)).\(what)"
        let temp = folder + "/.tmp-pending-open-\(millis)"
        guard (try? "\(millis) \(what)".write(toFile: temp, atomically: false, encoding: .utf8)) != nil else { return }
        if rename(temp, folder + "/" + name) != 0 { try? FileManager.default.removeItem(atPath: temp) }
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? []).filter { $0.hasPrefix("pending-open.") }.sorted()
        for old in files.dropLast(20) { try? FileManager.default.removeItem(atPath: folder + "/" + old) }   // at most 20
    }

    func clearQueued() {
        let folder = Bundled.root
        for name in ((try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? []) where name.hasPrefix("pending-open.") {
            try? FileManager.default.removeItem(atPath: folder + "/" + name)
        }
    }

    /// Does a live Lite own the menu bar icon (lite.pid names a living process and lists "menubar")? The Ear's small icon
    /// and Lite's are mutually exclusive by this one check.
    func liteOwnsMenubar() -> Bool {
        guard let data = try? Data(contentsOf: URL(fileURLWithPath: Bundled.root + "/lite.pid")),
              let row = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let pid = row["pid"] as? Int, kill(Int32(pid), 0) == 0,
              let owns = row["owns"] as? [String], owns.contains("menubar") else { return false }
        return true
    }

    func syncItem() {
        let prefs = Settings.read()
        let wanted = (prefs["menubar_icon"] as? Bool ?? true) && !liteOwnsMenubar() && !quitting
        ui.syncItem(wanted: wanted, name: Settings.name(prefs))
    }

    /// The next due time Mint wrote, or nil (no automation, or no file).
    func automationDue() -> Double? {
        let path = Bundled.root + "/automations-next"
        guard let text = try? String(contentsOfFile: path, encoding: .utf8) else { return nil }
        return Double(text.trimmingCharacters(in: .whitespacesAndNewlines))
    }

    /// One timer, for the moment the next automation is due (45 s early); none when nothing is due. A start that
    /// failed is tried again after 15 minutes. Called whenever the Ear takes over (listen()).
    func scheduleAutomations() {
        automationTimer?.invalidate()
        automationTimer = nil
        guard child == nil, !launching, !quitting, Settings.talk(), let due = automationDue() else { return }
        let now = Date().timeIntervalSince1970
        var at = due - 45
        if let tried = automationTried, tried.due == due {
            if now - due > 3600 { return }
            at = max(at, tried.at.timeIntervalSince1970 + 900)
        }
        let timer = Timer(fire: Date(timeIntervalSince1970: max(at, now + 1)), interval: 0, repeats: false) { [weak self] _ in
            self?.checkAutomations()
        }
        timer.tolerance = 5
        RunLoop.main.add(timer, forMode: .common)
        automationTimer = timer
    }

    func checkAutomations() {
        automationTimer = nil
        guard child == nil, !launching, !quitting else { return }
        guard let due = automationDue(), Date().timeIntervalSince1970 >= due - 45 else {
            scheduleAutomations()         // the file changed meanwhile
            return
        }
        // Mint rewrites the file once it has run what was due. The same time still there
        // means that start failed (a crash): try again at most every 15 minutes, and give
        // up on it after an hour, rather than starting Mint every 30 seconds.
        if let tried = automationTried, tried.due == due {
            let since = Date().timeIntervalSince(tried.at)
            if since < 900 || Date().timeIntervalSince1970 - due > 3600 { scheduleAutomations(); return }
        }
        automationTried = (due, Date())
        Log.write("[ear] an automation is due; starting Mint")
        launch(reason: "automation")
    }

    // --- Mint, the child ------------------------------------------------------------

    func launch(reason: String) {
        guard child == nil else { return }
        let start = Start.plan(talk: Settings.talk(), reason: reason)
        if start == .nothing { rest(); return }
        onlySettings = start == .settings
        launching = true
        opensUp = false
        ui.unregister()                   // Mint registers ⌘J itself
        if reason != "wake", reason != "launch" { tellListener("ARM \(reason)") }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: Bundled.root + "/.venv/bin/python")
        process.arguments = onlySettings ? ["-m", "mint.app.desk"]
            : ["-m", "mint"] + Bundled.arguments + CommandLine.arguments.dropFirst()
        process.currentDirectoryURL = URL(fileURLWithPath: Bundled.root)
        var environment = ProcessInfo.processInfo.environment
        environment["PYTHONUNBUFFERED"] = "1"
        environment["MINT_EAR_SOCKET"] = Bundled.root + "/ear.sock"
        environment["MINT_EAR_REASON"] = reason
        environment["MINT_APP_PATH"] = Bundle.main.bundlePath      // for "start at login"
        environment["MINT_HEARTBEAT"] = Watchdog.path              // mint/app/ear.py beats here (Watchdog.swift)
        if unloadedBefore { environment["MINT_EAR_RELOAD"] = "unload" }   // mint.log: a quiet "reloaded" line, not a "started" banner
        unloadedBefore = false
        environment["MINT_EAR_NOTCH"] = "1"        // this Ear stands in for the notch too: Mint may unload in notch mode
        process.environment = environment
        process.standardInput = FileHandle.nullDevice
        process.terminationHandler = { [weak self] done in
            DispatchQueue.main.async { self?.exited(done.terminationStatus, done.terminationReason) }
        }
        do {
            try process.run()
        } catch {
            Log.write("[ear] could not start Mint: \(error)")
            launching = false
            ui.clearSign()
            return
        }
        child = process
        watchdog.watch(pid: process.processIdentifier)
        prefsWatcher?.stop()
        prefsWatcher = nil
        automationTimer?.invalidate()
        automationTimer = nil
        if onlySettings {
            Log.write("[ear] opening Settings (Notch and chat is off)")
        } else if reason != "launch" {
            Log.write("[ear] starting Mint (\(reason))")
        }
    }

    func exited(_ status: Int32, _ reason: Process.TerminationReason) {
        child = nil
        launching = false
        let hadOnlySettings = onlySettings
        onlySettings = false
        watchdog.stop()
        if restartAsked && !quitting {
            restartAsked = false
            hangStopped = false
            Log.write("[ear] Mint stopped (\(reason == .uncaughtSignal ? "signal" : "code") \(status)); starting it again")
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in
                self?.launch(reason: hadOnlySettings ? "settings" : "launch")
            }
            return
        }
        if hangStopped && !quitting {
            // Stopped by the watchdog: start it again like after a crash, whatever the unload
            // setting - a few times, then stop rather than loop.
            hangStopped = false
            restarts = restarts.filter { Date().timeIntervalSince($0) < 300 } + [Date()]
            if restarts.count <= 3 {
                Log.write("[ear] Mint was not responding; starting it again")
                DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in self?.launch(reason: "launch") }
                return
            }
            Log.write("[ear] Mint keeps hanging; waiting for the wake word, ⌘J or the menu")
            stopListener()
            listen()
            return
        }
        if quitting || (status == 0 && reason == .exit) {
            stopListener()
            NSApp.terminate(nil)
            return
        }
        if status == switchedCode && reason == .exit {
            Log.write("[ear] Notch and chat is \(Settings.talk() ? "on" : "off")")
            stopListener()
            // Settings says it was switched on, and it reads as off here: a file nobody understands. Never a loop.
            if hadOnlySettings && !Settings.talk() { rest(); return }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { [weak self] in self?.launch(reason: "settings") }
            return
        }
        if hadOnlySettings {
            // Its window was closed, or it broke: nothing to bring back (unless Notch and chat was switched on meanwhile).
            if !(status == unloadedCode && reason == .exit) {
                Log.write("[ear] Settings stopped (\(reason == .uncaughtSignal ? "signal" : "code") \(status))")
            }
            launch(reason: status == restartCode && reason == .exit ? "settings" : "launch")
            return
        }
        if status == restartCode && reason == .exit {
            // Asked for: the display mode changed (orb <-> notch). Straight back, whatever the unload setting.
            Log.write("[ear] Mint restarting (it asked: display mode changed, or Restart)")
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in self?.launch(reason: "launch") }
            return
        }
        let unloading = ((Settings.read()["unload_after_minutes"] as? NSNumber)?.doubleValue ?? 0) > 0
        let outcome = unloadOutcome(status: status)
        if outcome.unloaded {
            unloadedBefore = true
            Log.write("[ear] Mint unloaded; listening for the wake word (Mint Ear)")
            if outcome.wakeAgain {
                Log.write("[ear] the pointer moved on the notch while Mint unloaded; starting it again")
                stopListener()
                listen()
                DispatchQueue.main.async { [weak self] in
                    if self?.child == nil { self?.launch(reason: "notch") }
                }
                return
            }
        } else if !unloading {
            // Staying loaded is the setting: bring Mint straight back, as the user
            // left it - a few times, then stop rather than loop.
            restarts = restarts.filter { Date().timeIntervalSince($0) < 300 } + [Date()]
            if restarts.count <= 3 {
                Log.write("[ear] Mint stopped unexpectedly (\(reason == .uncaughtSignal ? "signal" : "code") \(status)); "
                          + "restarting it")
                DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in self?.launch(reason: "launch") }
                return
            }
            Log.write("[ear] Mint keeps stopping; waiting for the wake word, ⌘J or the menu")
        } else {
            Log.write("[ear] Mint stopped unexpectedly (\(reason == .uncaughtSignal ? "signal" : "code") \(status)); "
                      + "listening - the next wake starts it fresh")
        }
        stopListener()                    // a stale one from before (a crash mid-hand-over)
        listen()
    }

    /// `why` is written to mint.log first, so a stop on purpose (the menu, an install's SIGTERM, a logout) can be told from a crash.
    func quitAll(_ why: String = "asked from the menu") {
        if !quitting { Log.write("[ear] quitting: \(why)") }
        quitting = true
        lite.stop()
        stopListener()
        guard let child, child.isRunning else { NSApp.terminate(nil); return }
        let hung = watchdog.quietFor != nil
        watchdog.stop()
        child.terminate()
        // A Mint that doesn't respond never gets to its SIGTERM handler: stop it for good. A healthy
        // one is given time to fold the conversation into memory (it gives itself 15 s).
        let pid = child.processIdentifier
        DispatchQueue.main.asyncAfter(deadline: .now() + (hung ? 3 : 25)) {
            if child.isRunning, child.processIdentifier == pid {
                Log.write("[ear] Mint did not quit; stopping it (SIGKILL)")
                kill(pid, SIGKILL)
            }
        }
    }

    /// Restart Mint (the watchdog's menu-bar item, ⌃⌥⌘M). Not running: start it. Responding: ask first.
    func askRestart(reason: String) {
        guard let child, child.isRunning else {
            if !quitting { launch(reason: "console") }
            return
        }
        let quiet = watchdog.quietFor
        if quiet == nil || reason == "⌃⌥⌘M" {
            NSApp.activate(ignoringOtherApps: true)
            let alert = NSAlert()
            alert.messageText = "Restart Mint?"
            alert.informativeText = quiet.map { "Mint hasn't responded for \(Int($0)) seconds. Restarting stops it and starts it again." }
                ?? "Mint is responding. Restarting stops everything it is doing and starts it again; the conversation is kept."
            alert.addButton(withTitle: "Restart")
            alert.addButton(withTitle: "Cancel")
            guard alert.runModal() == .alertFirstButtonReturn else { return }
        }
        guard let child = self.child, child.isRunning else { return }
        restartMint(child, reason: reason)
    }

    func restartMint(_ child: Process, reason: String) {
        let hung = watchdog.quietFor != nil
        let pid = child.processIdentifier
        Log.write("[ear] restarting Mint (\(reason)\(hung ? ", not responding" : ""))")
        restartAsked = true
        watchdog.stop()
        if hung { kill(pid, SIGUSR1) }               // where it was stuck, into the log
        DispatchQueue.main.asyncAfter(deadline: .now() + (hung ? 1 : 0)) {
            if child.isRunning { child.terminate() }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + (hung ? 4 : 20)) {
            if child.isRunning, child.processIdentifier == pid {
                Log.write("[ear] Mint did not stop; stopping it (SIGKILL)")
                kill(pid, SIGKILL)
            }
        }
    }

    /// The watchdog gave up on a hung Mint (its stacks are already in the log).
    func stopHung() {
        guard let child, child.isRunning else { return }
        hangStopped = true
        kill(child.processIdentifier, SIGKILL)
    }

    func applicationWillTerminate(_ notification: Notification) {
        lite.stop()
        stopListener()
        if let child, child.isRunning { child.terminate() }
    }

    // --- Mint Ear -------------------------------------------------------------------

    /// "Notch and chat" is off: nothing listens and nothing is drawn; Mint Lite does its jobs, and this waits for the setting
    /// (a kernel event, no polling) or for somebody to open Settings.
    func rest() {
        launching = false
        listening = false
        pendingSay = []
        stopListener()
        ui.hide()
        automationTimer?.invalidate()
        automationTimer = nil
        prefsWatcher?.stop()
        prefsWatcher = FileWatcher(path: Bundled.root + "/settings.json") { [weak self] in
            guard let self, self.child == nil, Settings.talk() else { return }
            self.launch(reason: "launch")
        }
        // (not at once at a start: Mint Lite takes the icon within seconds, and its changes come through lite.onChange)
        DispatchQueue.main.asyncAfter(deadline: .now() + 6) { [weak self] in self?.syncItem() }
    }

    func listen() {
        if !Settings.talk() { rest(); return }
        let prefs = Settings.read()
        prefsStamp = Settings.stamp()
        let voice = Settings.voice(prefs)
        let micOn = Settings.hears(prefs)
        let shortcut = (prefs["shortcuts"] as? [String: Any])?["toggle"] as? String ?? "cmd+j"
        listening = true
        ui.show(name: Settings.name(prefs), paused: voice && !micOn, shortcut: shortcut,
                notchMode: prefs["notch_mode"] as? Bool ?? false, voice: voice)
        if micOn { startListener() }
        // Settings edited while only the Ear runs (mic off/on, device, shortcut, name).
        prefsWatcher?.stop()
        prefsWatcher = FileWatcher(path: Bundled.root + "/settings.json") { [weak self] in
            guard let self, self.child == nil, Settings.stamp() != self.prefsStamp else { return }
            self.stopListener()
            self.listen()
        }
        scheduleAutomations()
    }

    func startListener() {
        guard listener == nil, let path = Bundle.main.executablePath else { return }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: path)
        process.arguments = ["--ear-helper"]
        let input = Pipe(), output = Pipe()
        process.standardInput = input
        process.standardOutput = output
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            guard !data.isEmpty else { handle.readabilityHandler = nil; return }
            for line in String(decoding: data, as: UTF8.self).split(separator: "\n") {
                let message = String(line)
                DispatchQueue.main.async { self?.fromListener(message) }
            }
        }
        process.terminationHandler = { [weak self] done in
            DispatchQueue.main.async {
                guard let self, self.listener === done else { return }
                self.listener = nil
                self.listenerInput = nil
                // Died while standing in (not after a hand-over): bring it back,
                // a few times; after that ⌘J, the orb and the menu still start Mint.
                if self.child == nil, self.listening, !self.quitting, done.terminationStatus != 0 {
                    self.listenerFailures += 1
                    if self.listenerFailures <= 5 {
                        Log.write("[ear] listener stopped (\(done.terminationStatus)); restarting it")
                        DispatchQueue.main.asyncAfter(deadline: .now() + Double(2 * self.listenerFailures)) {
                            // (Its voice or microphone may have been switched off meanwhile.)
                            if self.child == nil, self.listening, Settings.hears(Settings.read()) { self.startListener() }
                        }
                    } else {
                        Log.write("[ear] listener keeps failing; the wake word is off until Mint next starts")
                    }
                } else if done.terminationStatus == 0 {
                    self.listenerFailures = 0
                }
            }
        }
        do {
            try process.run()
            listener = process
            listenerInput = input.fileHandleForWriting
        } catch {
            Log.write("[ear] listener could not start: \(error); starting Mint instead")
            launch(reason: "launch")
        }
    }

    func stopListener() {
        if let listener, listener.isRunning { listener.terminate() }
        listener = nil
        listenerInput = nil
    }

    func tellListener(_ line: String) {
        listenerInput?.write(Data((line + "\n").utf8))
    }

    func fromListener(_ line: String) {
        switch line {
        case "WAKE":
            launch(reason: "wake")
        case "READY":                     // Mint's orb and menu are up
            guard launching || listening else { return }
            launching = false
            listening = false
            ui.hide()
            let texts = pendingSay
            pendingSay = []
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) {
                for text in texts {
                    DistributedNotificationCenter.default().postNotificationName(
                        Notification.Name("local.mint.say"), object: text, userInfo: nil, deliverImmediately: true)
                }
            }
        case "FAILED":
            Log.write("[ear] listener failed; starting Mint instead")
            if child == nil { launch(reason: "launch") }
        default:
            break                         // STOP: the listener exits on its own
        }
    }
}

guard !Bundled.root.isEmpty else {
    FileHandle.standardError.write(Data("Mint.app: MintProjectRoot missing from Info.plist\n".utf8))
    exit(1)
}

if CommandLine.arguments.contains("--ear-helper") {
    Listener().run()                      // never returns
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
EditMenu.install()                   // ⌘V and friends in every text field (the key prompt, below)
if Packaged.isPackaged {
    if Packaged.moveIntoApplications() { exit(0) }   // moved: the copy in Applications opens instead
    do {
        try Packaged.prepare()
    } catch let older as Packaged.OlderBuild {
        let alert = NSAlert()
        alert.messageText = "A newer Hey Mint is already installed"
        alert.informativeText = older.errorDescription ?? ""
        alert.runModal()
        exit(0)
    } catch {
        let alert = NSAlert()
        alert.messageText = "Hey Mint could not set itself up"
        alert.informativeText = "\(error.localizedDescription)\n\nFolder: \(Packaged.root)"
        alert.runModal()
        exit(1)
    }
    if !Packaged.ensureKeys() { exit(0) }
}
let controller = Controller()
app.delegate = controller

// Quit signals (logout, `killall Mint`) stop Mint too.
var sources: [DispatchSourceSignal] = []
for number in [SIGTERM, SIGINT, SIGHUP] {
    signal(number, SIG_IGN)
    let source = DispatchSource.makeSignalSource(signal: number, queue: .main)
    let label = number == SIGTERM ? "SIGTERM (an install or update restart, logout, or kill)" : number == SIGINT ? "SIGINT" : "SIGHUP"
    source.setEventHandler { controller.quitAll(label) }
    source.resume()
    sources.append(source)
}
app.run()
