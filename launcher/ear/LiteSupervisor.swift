// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
// Mint Lite: the small resident Python helper that owns dictation (fn) and the clipboard history, so the full Mint
// loads only when the user talks to it. The Ear starts it at launch, starts it again when it exits (after 1 s, 5 s, 10 s, then every 10 s - the
// menu bar icon is Lite's, so a Lite that is down while Mint rests means NO icon: keep that window short - while it keeps dying within a minute of starting), and stops it when the Ear quits. If the Ear is
// killed instead, Lite sees its parent go (a kernel event) and exits by itself.
// Exit 78 means another Lite holds lite.pid: no respawn loop - wait (a cheap kill(pid, 0) every 2 minutes) until that pid
// is gone. A Lite whose main thread is wedged keeps its pid but stops beating lite.pid (a main-run-loop timer): while the
// display is awake, and not within 2 minutes of a wake, a beat older than ~3 intervals gets it SIGKILLed and restarted.
// It runs from the same Python as Mint, as a child of this app, so Microphone, Accessibility and Input Monitoring are
// Hey Mint's, as for Mint. Its output goes to ~/Library/Logs/Mint/lite.log (Lite opens it); the Ear's own lines about it
// go to mint.log with the rest of the Ear's.

import AppKit
import CoreGraphics
import Foundation

final class LiteSupervisor {
    /// Seconds to wait before starting it again after the 1st, 2nd, 3rd, 4th (and every later) quick exit. Never more than 10 s:
    /// Lite owns the menu bar icon, and while Mint rests nothing else shows (a crash loop still ends in giveUpWait).
    static let backoff: [Double] = [1, 5, 10, 10]
    /// Ran this long and then exited: a fresh start, not a crash loop.
    static let healthy: TimeInterval = 60
    /// A beat (lite.pid's modification time) older than this, with the display awake, is a wedged Lite: 3 beats of 30 s and a margin.
    static let wedgedAfter: TimeInterval = 100
    static let afterWake: TimeInterval = 120
    static let lookEvery: TimeInterval = 60
    /// Five quick exits inside ten minutes (it will not start: a broken install, a missing permission) and the Ear stops
    /// trying every few seconds: once every half hour instead.
    static let giveUpAfter = 5
    static let giveUpWindow: TimeInterval = 600
    static let giveUpWait: TimeInterval = 1800
    static let pingWait: TimeInterval = 5
    private var quickFailures: [Date] = []

    private var process: Process?
    private var startedAt: Date?
    private var failures = 0
    private var retry: DispatchWorkItem?
    private(set) var stopping = false
    private var lookTimer: Timer?
    private var lastWake = Date.distantPast
    private var wakeObserver: NSObjectProtocol?
    var pidFile: String { Bundled.root + "/lite.pid" }
    var onChange: (() -> Void)?       // Lite stopped (the Ear's own small icon may be needed now)

    /// The module to run: the packaged layout's, or the flat one of a source checkout.
    static func module(root: String) -> String {
        FileManager.default.fileExists(atPath: root + "/mint/app/lite.py") || !FileManager.default.fileExists(atPath: root + "/mint/app/lite.py")
            ? "mint.app.lite" : "mint.app.lite"
    }

    func start() {
        guard !stopping, process == nil else { return }
        let python = Bundled.root + "/.venv/bin/python"
        guard FileManager.default.isExecutableFile(atPath: python) else {
            Log.write("[ear] Mint Lite not started: no Python at \(python)")
            return
        }
        let child = Process()
        child.executableURL = URL(fileURLWithPath: python)
        child.arguments = ["-m", Self.module(root: Bundled.root)]
        child.currentDirectoryURL = URL(fileURLWithPath: Bundled.root)
        var environment = pythonEnvironment(packaged: Packaged.isPackaged)
        environment["PYTHONUNBUFFERED"] = "1"
        environment["MINT_LITE"] = "1"
        environment["MINT_APP_PATH"] = Bundle.main.bundlePath      // MintRecorder, MintScreen, the updater: as for the full Mint
        child.environment = environment
        child.standardInput = FileHandle.nullDevice
        child.terminationHandler = { [weak self] done in
            DispatchQueue.main.async { self?.exited(done.terminationStatus, done.terminationReason, pid: done.processIdentifier) }
        }
        do {
            try child.run()
        } catch {
            Log.write("[ear] could not start Mint Lite: \(error)")
            scheduleRestart()
            return
        }
        process = child
        startedAt = Date()
        startLooking()
    }

    /// Every minute (a tolerance of 30 s): is the running Lite still beating? Nothing else runs while it is fine.
    private func startLooking() {
        guard lookTimer == nil else { return }
        wakeObserver = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { [weak self] _ in self?.lastWake = Date() }
        let timer = Timer(timeInterval: Self.lookEvery, repeats: true) { [weak self] _ in self?.look() }
        timer.tolerance = 30
        RunLoop.main.add(timer, forMode: .common)
        lookTimer = timer
    }

    private func look() {
        guard !stopping, let process, process.isRunning, let startedAt else { return }
        let now = Date()
        // Never judged by a clock that did not run: just after a wake, or while the display sleeps (a lid shut, the screen
        // saver), the beat may be old for good reasons.
        guard now.timeIntervalSince(lastWake) > Self.afterWake, now.timeIntervalSince(startedAt) > Self.wedgedAfter,
              CGDisplayIsAsleep(CGMainDisplayID()) == 0 else { return }
        guard let attributes = try? FileManager.default.attributesOfItem(atPath: pidFile),
              let beat = attributes[.modificationDate] as? Date else { return }
        if let data = try? Data(contentsOf: URL(fileURLWithPath: pidFile)),
           let row = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
           let pid = row["pid"] as? Int, Int32(pid) != process.processIdentifier { return }     // not this child's file
        guard now.timeIntervalSince(beat) > Self.wedgedAfter else { return }
        // An old beat alone may be App Nap or a long modal panel. Lite answers a ping FROM ITS MAIN THREAD within seconds when
        // it lives; only a Lite that neither beats nor answers is stopped.
        let pid = process.processIdentifier
        DispatchQueue.global(qos: .utility).async { [weak self] in
            guard let self else { return }
            let answer = Self.ping(path: self.socketPath())
            if answer == .unreachable {                  // no socket to ask (it is not where we looked): never a reason to kill
                if !self.toldUnreachable { self.toldUnreachable = true
                    Log.write("[ear] Mint Lite's socket cannot be reached; not stopping it for that") }
                return
            }
            guard answer == .noAnswer else { return }       // .answered: alive
            DispatchQueue.main.async {
                guard !self.stopping, let current = self.process, current.isRunning, current.processIdentifier == pid else { return }
                Log.write("[ear] Mint Lite has not beaten for \(Int(Date().timeIntervalSince(beat))) s and does not answer; "
                          + "stopping it (SIGKILL)")
                kill(pid, SIGKILL)
            }
        }
    }

    private var toldUnreachable = false

    /// Where Lite's socket is: the path it wrote into lite.pid ("sock"), else the usual one.
    func socketPath() -> String {
        if let data = try? Data(contentsOf: URL(fileURLWithPath: pidFile)),
           let row = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
           let path = row["sock"] as? String, !path.isEmpty { return path }
        return Bundled.root + "/lite.sock"
    }

    enum Ping { case answered, noAnswer, unreachable }

    /// One line JSON over lite.sock: {"cmd": "ping"}. .answered: ok within pingWait seconds. .unreachable: no socket there
    /// (ENOENT, a path too long for sockaddr_un) - Lite cannot be judged by it. .noAnswer: it took the connection and never
    /// answered (a wedged main thread).
    static func ping(path: String) -> Ping {
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { return .unreachable }
        defer { close(fd) }
        var timeout = timeval(tv_sec: Int(pingWait), tv_usec: 0)
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
        var address = sockaddr_un()
        address.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(path.utf8CString)
        guard bytes.count <= MemoryLayout.size(ofValue: address.sun_path) else { return .unreachable }   // ENAMETOOLONG
        withUnsafeMutableBytes(of: &address.sun_path) { raw in
            for (i, b) in bytes.enumerated() { raw[i] = UInt8(bitPattern: b) }
        }
        let connected = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size)) }
        }
        if connected != 0 { return (errno == ENOENT || errno == ENAMETOOLONG || errno == ECONNREFUSED) ? .unreachable : .noAnswer }
        let line = Array("{\"cmd\": \"ping\"}\n".utf8)
        guard send(fd, line, line.count, 0) == line.count else { return .noAnswer }
        var buffer = [UInt8](repeating: 0, count: 512)
        let got = recv(fd, &buffer, buffer.count, 0)
        guard got > 0, let text = String(bytes: buffer.prefix(got), encoding: .utf8) else { return .noAnswer }
        return text.contains("\"ok\": true") ? .answered : .noAnswer
    }

    func exited(_ status: Int32, _ reason: Process.TerminationReason, pid: Int32) {
        guard process?.processIdentifier == pid else { return }
        process = nil
        guard !stopping else { return }
        onChange?()
        if let startedAt, Date().timeIntervalSince(startedAt) > Self.healthy { failures = 0 }
        if status == 78 && reason == .exit {
            // Another Lite holds lite.pid (a leftover of an Ear that was killed, a second Ear). Not a crash: wait for it to go.
            waitForHolder()
            return
        }
        Log.write("[ear] Mint Lite stopped (\(reason == .uncaughtSignal ? "signal" : "code") \(status))")
        scheduleRestart()
    }

    /// Exit 78: look at the holder's pid every 2 minutes (kill(pid, 0) is a syscall, not a process) and start again once it is gone.
    private func waitForHolder() {
        guard !stopping else { return }
        let item = DispatchWorkItem { [weak self] in
            guard let self, !self.stopping else { return }
            if let data = try? Data(contentsOf: URL(fileURLWithPath: self.pidFile)),
               let row = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
               let pid = row["pid"] as? Int, kill(Int32(pid), 0) == 0 {
                self.waitForHolder()
                return
            }
            self.start()
        }
        retry?.cancel()
        retry = item
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.backoff[Self.backoff.count - 1], execute: item)
    }

    private func scheduleRestart() {
        guard !stopping else { return }
        var delay = Self.backoff[min(failures, Self.backoff.count - 1)]
        failures += 1
        quickFailures = quickFailures.filter { Date().timeIntervalSince($0) < Self.giveUpWindow } + [Date()]
        if quickFailures.count >= Self.giveUpAfter {
            delay = Self.giveUpWait
            Log.write("[ear] Mint Lite keeps stopping (\(quickFailures.count) times in 10 minutes); trying again in 30 minutes")
        }
        retry?.cancel()
        let item = DispatchWorkItem { [weak self] in self?.start() }
        retry = item
        DispatchQueue.main.asyncAfter(deadline: .now() + delay, execute: item)
    }

    /// The Ear is quitting: stop it for good (it removes its files itself on SIGTERM).
    func stop() {
        stopping = true
        retry?.cancel()
        retry = nil
        lookTimer?.invalidate()
        lookTimer = nil
        if let wakeObserver { NSWorkspace.shared.notificationCenter.removeObserver(wakeObserver) }
        if let process, process.isRunning { process.terminate() }
    }
}
