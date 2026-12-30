// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Hears that a key goes down or comes up, on a thread of its own, so that the sound comes at once whatever else goes on. It only looks:
// it can't change or stop a key. Which key it was is needed for its sound and its side, and is forgotten when it comes up.

import AppKit

/// Keys as they come -> presses and releases: no repeats while one is held, and Shift, Control and the others too.
struct Fingers {
    private(set) var held: Set<Int> = []

    /// nil: nothing to hear (a key that repeats, or one that came up without having gone down).
    mutating func key(_ code: Int, down: Bool, repeats: Bool = false) -> Bool? {
        if down {                                              // (one that is held still counts: a password field can have swallowed that it came up)
            if repeats { return nil }
            held.insert(code)
            return true
        }
        return held.remove(code) == nil ? nil : false
    }
    /// Shift and the like come only as "the flags are now these".
    mutating func flags(_ code: Int, _ flags: CGEventFlags) -> Bool? {
        if code == 57 { return true }                        // Caps Lock: told once each time it is pressed
        guard let bits = Self.bits[code] else { return nil }
        let down = flags.rawValue & bits != 0
        return down && held.contains(code) ? nil : key(code, down: down)
    }
    /// Each side has a bit of its own.
    private static let bits: [Int: UInt64] = [59: 0x1, 56: 0x2, 60: 0x4, 55: 0x8, 54: 0x10, 58: 0x20, 61: 0x40, 62: 0x2000, 63: 0x800000]
    mutating func clear() { held = [] }
}

final class Listener {
    enum Heard { case key(Int, Bool), mouse(Bool) }
    private let heard: (Heard) -> Void
    private var tap: CFMachPort?, loop: CFRunLoop?, ended = DispatchSemaphore(value: 0), fingers = Fingers()
    private(set) var clicks = false

    /// `heard` is called on the listening thread.
    init(_ heard: @escaping (Heard) -> Void) { self.heard = heard }
    var hears: Bool { tap != nil }

    /// Main thread. False: macOS doesn't allow it (yet).
    @discardableResult
    func start(clicks: Bool) -> Bool {
        if tap != nil, clicks == self.clicks { return true }
        stop()
        self.clicks = clicks
        var kinds: [CGEventType] = [.keyDown, .keyUp, .flagsChanged]
        if clicks { kinds += [.leftMouseDown, .leftMouseUp, .rightMouseDown, .rightMouseUp, .otherMouseDown, .otherMouseUp] }
        let mask = kinds.reduce(UInt64(1) << Self.special) { $0 | 1 << UInt64($1.rawValue) }
        tap = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .headInsertEventTap, options: .listenOnly, eventsOfInterest: mask, callback: { _, kind, event, me in
            if let me { Unmanaged<Listener>.fromOpaque(me).takeUnretainedValue().came(kind, event) }
            return Unmanaged.passUnretained(event)
        }, userInfo: Unmanaged.passUnretained(self).toOpaque())
        guard let tap else { return false }
        let source = CFMachPortCreateRunLoopSource(nil, tap, 0), ready = DispatchSemaphore(value: 0)
        let ended = DispatchSemaphore(value: 0)
        self.ended = ended
        let thread = Thread { [weak self] in
            self?.loop = CFRunLoopGetCurrent()
            CFRunLoopAddSource(CFRunLoopGetCurrent(), source, .commonModes)
            ready.signal()
            CFRunLoopRun()                                   // (it ends when the tap is taken away)
            ended.signal()
        }
        thread.qualityOfService = .userInteractive
        thread.name = "keyboard.listener"
        thread.start()
        ready.wait()
        return true
    }
    func stop() {
        guard let tap else { return }
        CGEvent.tapEnable(tap: tap, enable: false)
        CFMachPortInvalidate(tap)
        if let loop { CFRunLoopStop(loop) }
        _ = ended.wait(timeout: .now() + 1)                  // (then nobody else has the fingers in hand)
        (self.tap, loop) = (nil, nil)
        fingers.clear()
    }

    private static let special: UInt64 = 14                  // the brightness, volume and playing keys of the top row

    private func came(_ kind: CGEventType, _ event: CGEvent) {
        if kind == .tapDisabledByTimeout || kind == .tapDisabledByUserInput {
            fingers.clear()
            if let tap { CGEvent.tapEnable(tap: tap, enable: true) }
            return
        }
        // only what fingers do: not what Mint or another program types
        guard event.getIntegerValueField(.eventSourceUnixProcessID) == 0 else { return }
        let code = Int(event.getIntegerValueField(.keyboardEventKeycode))
        switch kind {
        case .keyDown: tell(code, fingers.key(code, down: true, repeats: event.getIntegerValueField(.keyboardEventAutorepeat) != 0))
        case .keyUp: tell(code, fingers.key(code, down: false))
        case .flagsChanged: tell(code, fingers.flags(code, event.flags))
        case .leftMouseDown, .rightMouseDown, .otherMouseDown: heard(.mouse(true))
        case .leftMouseUp, .rightMouseUp, .otherMouseUp: heard(.mouse(false))
        default:
            guard kind.rawValue == Self.special, let event = NSEvent(cgEvent: event), event.subtype.rawValue == 8 else { return }
            let said = event.data1, state = (said >> 8) & 0xFF
            guard let code = Keys.top(said >> 16 & 0xFFFF), state == 0xA || state == 0xB else { return }
            tell(code, fingers.key(code, down: state == 0xA, repeats: said & 1 != 0))
        }
    }
    private func tell(_ code: Int, _ down: Bool?) { if let down { heard(.key(code, down)) } }
}
