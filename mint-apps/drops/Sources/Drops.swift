// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Mint Drops: when two things were copied within a minute (a screenshot is one too), a drop hangs at the top of the screen; a click
// shows what was copied in the last two minutes, to paste one or several again.
//
// That recent copies hang from the top of the screen follows the idea of Tendedero (https://github.com/alejandrobujan/tendedero);
// none of its code is used.

import AppKit

@MainActor
final class Drops: MintApp {
    private var mint: Mint?, settings = Settings()
    private let shelf = Shelf(), watch = Watch(), shots = Shots(), tray = Tray()
    private lazy var drop = Drop(mint?.data ?? FileManager.default.temporaryDirectory)
    private var timer: Timer?, coming = 0, busy = false
    private var minutes: Int { Int(shelf.keep / 60) }

    func start(_ mint: Mint) {
        self.mint = mint
        shelf.start(from: Board.read(.general).0)
        watch.onChange = { [weak self] in self?.copied() }
        watch.onAway = { [weak self] in self?.tray.close() }
        watch.onBack = { [weak self] in self?.renew(new: false) }                 // (a timer stands still while the Mac sleeps)
        shots.onMoved = { [weak self] thing in self?.shelf.moved(thing) }
        shots.onShot = { [weak self] thing in
            guard let self else { return }
            self.shelf.shot(thing)
            self.renew(new: true)
        }
        drop.onClick = { [weak self] in self?.toggle(keyboard: false) }
        drop.onForget = { [weak self] in self?.forget() }
        drop.onSettings = { [weak self] in self?.mint?.openSettings() }
        tray.onForget = { [weak self] in self?.forget() }
        tray.onChoose = { [weak self] things in self?.paste(things) }
        tray.onClose = { [weak self] in self?.renew(new: false) }
        // macOS says when a permission of this kind changed (for any app): look then, not on a timer.
        DistributedNotificationCenter.default().addObserver(forName: .init("com.apple.accessibility.api"), object: nil, queue: .main) { [weak self] _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { MainActor.assumeIsolated { self?.tell() } }
        }
        changed(mint.settings)
        watch.start()
    }

    func changed(_ settings: Settings) {
        self.settings = settings
        shelf.keep = Double(settings.choice("keep")) ?? 120
        settings.on("shots") ? shots.start() : shots.stop()
        renew(new: false)
        tell()
    }

    func run(_ command: String, keys: String) {
        switch command {
        case "open": toggle(keyboard: true)
        case "clear": forget()
        default: break
        }
    }

    func stop() { shots.stop() }

    private func tell() {
        var words = ""
        if #available(macOS 15.4, *), NSPasteboard.general.accessBehavior == .alwaysDeny {
            words = "macOS doesn't let Mint see what you copy. Allow it in System Settings, Privacy & Security, Paste from Other Apps."
        } else if !AXIsProcessTrusted() { words = "Without Accessibility it can only copy: you press ⌘V" }
        mint?.status(words, needs: AXIsProcessTrusted() ? [] : ["accessibility"])
    }

    // --- what was copied

    private func copied() {
        var (key, thing) = Board.read(.general)
        if thing?.shot == nil, let front = NSWorkspace.shared.frontmostApplication { thing?.from = front.bundleURL?.path ?? "" }
        shelf.saw(key, thing, putBack: NSPasteboard.general.types?.contains(Board.putBack) == true)
        // Words may only be borrowed for a moment, by dictation for one: the drop waits until that is clear. A picture shows at once.
        coming += 1
        let now = coming
        DispatchQueue.main.asyncAfter(deadline: .now() + (thing?.isText == true ? Shelf.borrow - 0.3 : 0)) { [weak self] in
            MainActor.assumeIsolated {
                guard let self, self.coming == now else { return }
                self.renew(new: self.shelf.things.contains { $0.key == key && Date().timeIntervalSince($0.at) < 3 } && thing != nil)
            }
        }
    }

    /// The drop and the tray as things are now, and a look again when the next one is to be forgotten.
    private func renew(new: Bool) {
        timer?.invalidate()
        timer = nil
        if tray.isVisible {
            // Nothing goes from under the pointer: the tray closes when the first one is to be forgotten, or a minute later while it is used.
            if new { open(keyboard: false); return }
            guard let due = shelf.things.last?.at.addingTimeInterval(shelf.keep) else { return }
            let late = -due.timeIntervalSinceNow
            if late >= 60 || late >= 0 && !tray.isUsed { tray.close(); return }
            again(in: late < 0 ? -late : 5)
            return
        }
        let next = shelf.forget()
        guard let next else { drop.hide(); return }
        let due = settings.on("drop") ? shelf.due : 0
        due > 0 ? drop.show(due, new: new) : drop.hide()
        again(in: next.timeIntervalSinceNow)
    }

    private func again(in seconds: Double) {
        let timer = Timer(timeInterval: max(0.5, seconds), repeats: false) { [weak self] _ in MainActor.assumeIsolated { self?.renew(new: false) } }
        timer.tolerance = 2
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    private func forget() {
        shelf.clear()
        tray.close()
        renew(new: false)
    }

    // --- the tray

    private func toggle(keyboard: Bool) { tray.isVisible ? tray.close() : open(keyboard: keyboard) }

    private func open(keyboard: Bool) {
        shelf.forget()
        guard let screen = drop.frame.flatMap({ frame in NSScreen.screens.first { $0.frame.intersects(frame) } }) ?? Place.screen else { return }
        let paste = settings.choice("click") != "copy" && AXIsProcessTrusted()
        let there = shelf.things.filter { $0.shot == nil || FileManager.default.fileExists(atPath: $0.files[0]) }
        tray.show(there, minutes: minutes, verb: paste ? "Paste" : "Copy", anchor: drop.frame ?? drop.place.frame(Drop.size, on: screen), in: Place.room(screen), keyboard: keyboard)
        if !busy { renew(new: false) }
    }

    private func paste(_ things: [Thing]) {
        guard !busy else { return }
        busy = true
        tray.close()
        let front = NSWorkspace.shared.frontmostApplication?.processIdentifier
        if settings.choice("click") == "copy" || !AXIsProcessTrusted() {
            _ = Paste.putAll(things, on: .general)
            settle()
            busy = false
            return
        }
        var steps = Paste.steps(things)
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(0.09))                              // the keyboard is back in the app
            while !steps.isEmpty, NSWorkspace.shared.frontmostApplication?.processIdentifier == front {      // (the user went elsewhere: no more)
                let step = steps.removeFirst()
                guard Paste.put(step, things, on: .general) else { continue }
                settle()
                Paste.press()
                try? await Task.sleep(for: .seconds(step.pause(things)))
                guard watch.isMine else { break }                                   // the user copied something: that stays
            }
            busy = false
        }
    }

    private func settle() {
        watch.mine()
        shelf.start(from: Board.read(.general).0)
    }
}
