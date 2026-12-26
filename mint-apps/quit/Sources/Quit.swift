// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Mint Quit: close an app's last window, and the app quits. This file: its options, and what happens after a window was closed.

import AppKit
import ApplicationServices

@MainActor
final class Quit: MintApp {
    private var mint: Mint?
    private let hands = Hands()
    private var closed: [pid_t: (app: NSRunningApplication, window: CGWindowID, how: Hands.How, turn: Int, state: Closed)] = [:]
    /// Asked to quit: an app may still ask its user something, or say no. (Kept, or macOS stops telling when it has gone.)
    private var asked: [pid_t: (app: NSRunningApplication, watch: NSKeyValueObservation)] = [:]
    private var turns = 0
    private var settings = Settings()
    private var news = ""

    func start(_ mint: Mint) {
        self.mint = mint
        hands.onClose = { [weak self] in self?.closing($0, $1, $2, sure: $3) }
        hands.onHears = { [weak self] in self?.ready() }
        // macOS says when a permission of this kind changed (for any app): look then, not on a timer.
        DistributedNotificationCenter.default().addObserver(forName: .init("com.apple.accessibility.api"), object: nil, queue: .main) { [weak self] _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { MainActor.assumeIsolated { self?.ready() } }
        }
        changed(mint.settings)
    }

    func changed(_ settings: Settings) {
        self.settings = settings
        closed = closed.filter { may($0.value.app) && settings.on($0.value.how == .red ? "red" : "keys") }
        ready()
    }

    func stop() { hands.watch(red: false, keys: false) }

    private func ready() {
        let trusted = AXIsProcessTrusted()
        hands.watch(red: trusted && settings.on("red"), keys: trusted && settings.on("keys"))
        mint?.status(!trusted ? "Waits for Accessibility" : hands.deaf ? "macOS doesn't let it hear ⌘W. The red button works." : news, needs: trusted ? [] : ["accessibility"])
    }

    private func tell(_ words: String) {
        news = words
        mint?.status(words)
    }

    /// Finder stays, and so does what has no icon in the Dock.
    private func may(_ app: NSRunningApplication) -> Bool {
        guard !app.isTerminated, app.isFinishedLaunching, app.activationPolicy == .regular, let bundle = app.bundleIdentifier,
              bundle != "com.apple.finder" else { return false }
        return Set(settings.apps("keep")).isDisjoint(with: [bundle] + (app.bundleURL.map(appsAround) ?? []))
    }

    // --- after a window was closed

    /// The user pressed a window's red button, or ⌘W: has it gone, and was it the last?
    private func closing(_ app: NSRunningApplication, _ window: CGWindowID, _ how: Hands.How, sure: Bool) {
        guard may(app) else { return }
        turns += 1
        closed[app.processIdentifier] = (app, window, how, turns, Closed(at: Date(), wait: Double(settings.choice("wait")) ?? 0, sure: sure))
        look(app.processIdentifier, turns, after: how == .red ? 0.05 : 0.35)
    }

    private func look(_ pid: pid_t, _ turn: Int, after: Double) {
        DispatchQueue.main.asyncAfter(deadline: .now() + after) { [weak self] in
            MainActor.assumeIsolated {
                guard let self, let now = self.closed[pid], now.turn == turn else { return }
                Windows.queue.async {
                    let left = Windows.left(of: now.app, closing: now.window)
                    DispatchQueue.main.async { MainActor.assumeIsolated { self.seen(left, pid, turn) } }
                }
            }
        }
    }

    private func seen(_ left: Left, _ pid: pid_t, _ turn: Int) {
        guard let app = closed[pid]?.app, closed[pid]?.turn == turn else { return }      // (another window was closed meanwhile)
        let next = may(app) ? closed[pid]!.state.next(left, at: Date(), sound: { settings.on("sound") && Sound.plays(app) }) : .stay
        if case .look(let after) = next { return look(pid, turn, after: after) }
        closed[pid] = nil
        let name = app.localizedName ?? "An app"
        if next == .stayForSound { tell("\(name) stays open: it plays sound or is in a call.") }
        // As if with ⌘Q: the app may still ask, and may say no. Never by force.
        guard next == .quit else { return }
        let since = Date()
        asked[pid] = (app, app.observe(\.isTerminated) { [weak self] app, _ in
            guard app.isTerminated else { return }
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.gone(pid, name, since) } }
        })
        app.terminate()
    }

    private func gone(_ pid: pid_t, _ name: String, _ since: Date) {
        guard asked.removeValue(forKey: pid) != nil, since.timeIntervalSinceNow > -180 else { return }       // (later it was somebody else)
        tell("Quit \(name) at \(Date().formatted(date: .omitted, time: .shortened)).")
    }
}
