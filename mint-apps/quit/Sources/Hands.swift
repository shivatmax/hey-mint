// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What the user does: a click on a window's top corner, where its red button is, and ⌘W.
//
// Only a click in a corner asks the app where its button is. One that draws its own can't say: then only what happens to the window
// tells, and it is waited a little longer (Rules.swift). Keys are heard only while ⌘ is held, and only W counts.

import AppKit

@MainActor
final class Hands {
    enum How { case red, keys }

    /// A press in a window's corner, and what the app says of its button there.
    @MainActor private final class Press {
        let window: Seen
        var button = Windows.Button.unknown
        init(_ window: Seen) { self.window = window }
    }

    /// A window its user may just have closed; whether it was surely its button is told when it is known.
    var onClose: ((NSRunningApplication, CGWindowID, How, Bool) -> Void)?

    private var clicks: Any?, flags: Any?
    private var pressed: Press?
    private var tap: CFMachPort?, source: CFRunLoopSource?
    /// Since ⌘ went down: the front window of the app in front, from before W.
    private var front: (app: NSRunningApplication, window: CGWindowID)?
    /// The one W was for, while ⌘ stays down.
    private var last: (app: NSRunningApplication, window: CGWindowID)?
    private var held = false

    /// macOS lets it hear ⌘W after all.
    var onHears: (() -> Void)?

    /// macOS doesn't let it hear ⌘W.
    var deaf: Bool { flags != nil && tap == nil }

    func watch(red: Bool, keys: Bool) {
        if red, clicks == nil {
            clicks = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .leftMouseUp]) { [weak self] event in
                guard let at = event.cgEvent?.location else { return }
                let down = event.type == .leftMouseDown
                MainActor.assumeIsolated { down ? self?.press(at) : self?.release(at) }
            }
        } else if !red, let watching = clicks {
            NSEvent.removeMonitor(watching)
            clicks = nil
            pressed = nil
        }
        if keys, flags == nil {
            flags = NSEvent.addGlobalMonitorForEvents(matching: .flagsChanged) { [weak self] event in
                let command = event.modifierFlags.contains(.command)
                MainActor.assumeIsolated { self?.command(command) }
            }
            listen()                                         // now, not with the first ⌘: that takes longer than W after it
        } else if !keys, let watching = flags {
            NSEvent.removeMonitor(watching)
            flags = nil
            command(false)
            if let source { CFRunLoopRemoveSource(CFRunLoopGetMain(), source, .commonModes) }
            if let tap { CFMachPortInvalidate(tap) }
            tap = nil
            source = nil
        }
    }

    // --- the red button

    private func press(_ at: CGPoint) {
        pressed = nil
        guard let window = Windows.under(at), Windows.corner(window.frame, at) else { return }
        let press = Press(window)
        pressed = press
        Windows.queue.async {                                // at once: with the window, its button goes too
            let found = Windows.button(of: window, at: at)
            DispatchQueue.main.async { MainActor.assumeIsolated { press.button = found } }
        }
    }

    /// (Let go somewhere else, the button does nothing.)
    private func release(_ at: CGPoint) {
        defer { pressed = nil }
        guard let press = pressed, Windows.corner(press.window.frame, at),
              let app = NSRunningApplication(processIdentifier: press.window.pid) else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak self] in
            MainActor.assumeIsolated {
                if press.button != .elsewhere { self?.onClose?(app, press.window.id, .red, press.button == .pressed) }
            }
        }
    }

    // --- ⌘W

    private func command(_ down: Bool) {
        guard down || held else { return }                   // (down again without up before: macOS kept that one to itself)
        if down, !held { (front, last) = (nil, nil) }        // (not with ⌘ up: a quick W may be heard after it)
        held = down
        let wasDeaf = deaf
        if down, tap == nil { listen() }
        if let tap { CGEvent.tapEnable(tap: tap, enable: down) }                 // first: W may be next
        if down { front = Hands.inFront() ?? front }
        if wasDeaf, !deaf { onHears?() }
    }

    private static func inFront() -> (app: NSRunningApplication, window: CGWindowID)? {
        guard let app = NSWorkspace.shared.frontmostApplication, let window = Windows.front(of: app.processIdentifier) else { return nil }
        return (app, window)
    }

    private func listen() {
        let me = Unmanaged.passUnretained(self).toOpaque()        // (it lives as long as the app)
        tap = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .tailAppendEventTap, options: .listenOnly,
                                eventsOfInterest: 1 << CGEventType.keyDown.rawValue, callback: { _, type, event, me in
            if let me, type == .keyDown { MainActor.assumeIsolated { Unmanaged<Hands>.fromOpaque(me).takeUnretainedValue().key(event) } }
            return Unmanaged.passUnretained(event)
        }, userInfo: me)
        guard let tap else { return }
        CGEvent.tapEnable(tap: tap, enable: held)
        source = CFMachPortCreateRunLoopSource(nil, tap, 0)
        CFRunLoopAddSource(CFRunLoopGetMain(), source, .commonModes)
    }

    /// ⌘W, also with ⇧ or ⌥ (the whole window, all windows): by the letter, not the key's place.
    private func key(_ event: CGEvent) {
        guard event.flags.contains(.maskCommand) else { return command(false) }  // (⌘ is up after all: hear no more)
        guard !event.flags.contains(.maskControl),
              NSEvent(cgEvent: event)?.characters(byApplyingModifiers: .command)?.lowercased() == "w" else { return }
        // The window in front now, which may be another one than when ⌘ went down. Unless W was quicker and that one has gone.
        let before = front, app = NSWorkspace.shared.frontmostApplication
        front = nil
        let quicker = before.map { $0.app == app && !Windows.shows($0.window) } ?? false
        guard let closing = (quicker ? before : Hands.inFront()) ?? (last?.app == app ? last : nil) else { return }
        last = closing
        onClose?(closing.app, closing.window, .keys, true)
    }
}
