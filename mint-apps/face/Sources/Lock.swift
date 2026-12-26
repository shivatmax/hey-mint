// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The lock screen: is it up, and typing the password into it.
//
// How this is done safely follows Glance (https://github.com/jonnyoo/glance), Copyright (c) 2026 Jonathan Zhou, MIT: the keys go to
// loginwindow alone and never to "whatever is in front", and before each one the lock is looked at again.

import AppKit
import ApplicationServices
import os

enum LockScreen {
    /// What the window server says; a notification alone could come from any program.
    static func isUp() -> Bool { state == (true, true) }
    /// Neither locked nor another user's turn.
    static func isOpen() -> Bool { state == (false, true) }

    private static var state: (locked: Bool, ours: Bool) {
        guard let session = CGSessionCopyCurrentDictionary() as? [String: Any] else { return (false, false) }
        return (session["CGSSessionScreenIsLocked"] as? Bool ?? false, session[kCGSessionOnConsoleKey] as? Bool ?? false)
    }

    /// This login's own loginwindow. (Another user's, after fast switching, is not in this list.)
    /// macOS's own, by its place on the sealed system disk: any program can call itself com.apple.loginwindow.
    static var program: pid_t? {
        NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.loginwindow").map(\.processIdentifier).first { pid in
            var path = [CChar](repeating: 0, count: 4096)
            return proc_pidpath(pid, &path, UInt32(path.count)) > 0 && String(cString: path) == "/System/Library/CoreServices/loginwindow.app/Contents/MacOS/loginwindow"
        }
    }

    /// How often macOS said that the lock is going. It says so a moment before the window server does.
    private static let goings = OSAllocatedUnfairLock(initialState: 0)
    static func going() { goings.withLock { $0 += 1 } }
    static var count: Int { goings.withLock { $0 } }

    /// Lock the Mac now, as Control-Command-Q does.
    static func lockNow() {
        guard let library = dlopen("/System/Library/PrivateFrameworks/login.framework/Versions/Current/login", RTLD_LAZY),
              let found = dlsym(library, "SACLockScreenImmediate") else { return }
        _ = unsafeBitCast(found, to: (@convention(c) () -> Int32).self)()
    }

    /// Seconds since a key was pressed or a mouse button clicked. (macOS tells nobody which key while the screen is locked.)
    static var sinceTouched: Double {
        [CGEventType.keyDown, .leftMouseDown].map { CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: $0) }.min() ?? 1e9
    }
    static var sinceKey: Double { CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: .keyDown) }
    static var keysPressed: UInt32 { CGEventSource.counterForEventType(.hidSystemState, eventType: .keyDown) }
}

enum Typed: Equatable { case done, lockWentAway, notAllowed, failed }

/// Where keys go. Tests/ puts a list in its place.
protocol Keys {
    func press(_ key: CGKeyCode, _ down: Bool, _ flags: CGEventFlags, _ text: [UInt16]) -> Bool
    func wait(_ seconds: Double)
}

struct LoginKeys: Keys {
    let to: pid_t
    private let source = CGEventSource(stateID: .hidSystemState)

    init(to: pid_t) { self.to = to }

    func press(_ key: CGKeyCode, _ down: Bool, _ flags: CGEventFlags, _ text: [UInt16]) -> Bool {
        guard let event = CGEvent(keyboardEventSource: source, virtualKey: key, keyDown: down) else { return false }
        event.flags = flags
        if !text.isEmpty { event.keyboardSetUnicodeString(stringLength: text.count, unicodeString: text) }
        event.postToPid(to)
        return true
    }
    func wait(_ seconds: Double) { Thread.sleep(forTimeInterval: seconds) }
}

enum Typist {
    static let command: CGKeyCode = 0x37, right: CGKeyCode = 0x7C, delete: CGKeyCode = 0x33, enter: CGKeyCode = 0x24
    static let most = 20                    // characters an event carries for sure

    /// Empties the field, types, presses Return. `locked` is asked before every key goes down; what is down always comes up again.
    static func type(_ password: Data, _ keys: Keys, locked: () -> Bool) -> Typed {
        guard let text = String(data: password, encoding: .utf8), !text.isEmpty else { return .failed }
        for key in [right, delete] {        // to the end of what is there, then back to its start
            guard locked() else { return .lockWentAway }
            guard keys.press(command, true, .maskCommand, []) else { return .failed }
            keys.wait(0.012)
            let still = locked()
            if still {
                _ = keys.press(key, true, .maskCommand, [])
                keys.wait(0.012)
                _ = keys.press(key, false, .maskCommand, [])
            }
            _ = keys.press(command, false, [], [])
            keys.wait(0.012)
            guard still else { return .lockWentAway }
        }
        var piece: [UInt16] = []
        func send() -> Bool {
            defer { piece = [] }
            guard !piece.isEmpty else { return true }
            guard locked() else { return false }
            _ = keys.press(0, true, [], piece)
            keys.wait(0.004)
            _ = keys.press(0, false, [], piece)
            keys.wait(0.004)
            return true
        }
        for character in text.unicodeScalars {      // (never through the middle of a surrogate pair)
            let units = Array(String(character).utf16)
            if piece.count + units.count > most, !send() { return .lockWentAway }
            piece += units
        }
        guard send(), locked() else { return .lockWentAway }
        _ = keys.press(enter, true, [], [])
        keys.wait(0.012)
        _ = keys.press(enter, false, [], [])
        return .done
    }

    /// Into the real lock screen. Blocks for about a tenth of a second.
    static func unlock(_ password: Data) -> Typed {
        guard AXIsProcessTrusted() else { return .notAllowed }
        guard let program = LockScreen.program else { return .failed }
        let before = LockScreen.count
        return type(password, LoginKeys(to: program)) { LockScreen.count == before && LockScreen.isUp() }
    }
}
