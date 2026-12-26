// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// When Mint may look, and when only the password will do. Told what happens, with the time; does nothing itself.

import Foundation

struct Rules {
    enum Rest: Equatable { case tooManyTries, askedFor, tooLong, wrongPassword }

    static let tries = 5                        // looks that saw someone else (a picture of you counts twice)
    static let doubts = 8                       // looks that saw a face and could not be sure: bad light, or someone trying
    static let days = 3.0                       // without Touch ID or the password
    static let calm = 1.5                       // s between two looks
    static let settle = 2.0                     // s after locking: whoever locks is still sitting there
    static let vain = 2                         // passwords typed for nothing: macOS makes one wait after a few more
    static let empty = 4                        // looks at nobody, then a longer pause
    static let pause = 30.0

    private(set) var locked = false
    private(set) var awake = true
    /// Why only the password will do now.
    var rest: Rest? { asked ? .askedFor : why }
    private var why: Rest?, asked = false
    private(set) var wokeAt = -1e9
    private var lockedAt = -1e9, lookedAt = -1e9, provedAt: Double
    private var against = 0, unsure = 0, typed = 0, nobody = 0
    private var typedAt = -1e9

    init(now: Double) { provedAt = now }

    /// -> look now?
    mutating func lock(_ now: Double) -> Bool {
        guard !locked else { return false }
        (locked, lockedAt) = (true, now)
        (against, unsure, nobody) = (0, 0, 0)
        return now - wokeAt < 2 && mayLook(now)         // it locks as it wakes: someone is there, and did not just leave
    }

    /// `byKeys`: someone has pressed keys in the last seconds.
    mutating func unlock(_ now: Double, byKeys: Bool = false) {
        guard locked else { return }
        locked = false
        let after = now - typedAt
        if after >= 4 && (after >= 8 || byKeys) {       // by Touch ID, the password or a watch: that is the owner. (Sooner it may have been
            provedAt = now                              // what was typed: a busy Mac takes its time.)
            asked = false
            if why != .wrongPassword { why = nil }
        }
        typedAt = -1e9
    }

    /// The screen is on again. -> look now?
    mutating func wake(_ now: Double) -> Bool {
        let was = now - wokeAt
        (awake, wokeAt) = (true, now)
        nobody = 0
        return was > 1 && locked && mayLook(now)        // (macOS says it twice)
    }

    mutating func sleep() { awake = false }
    /// This user's turn again, after another one's.
    mutating func back() { awake = true }

    /// A key or a click, `ago` seconds ago. -> look now?
    mutating func touched(_ now: Double, ago: Double) -> Bool {
        let at = now - ago
        return ago < 1 && locked && at - lockedAt > Self.settle && at > lookedAt + 0.3 && mayLook(now)
    }

    private mutating func mayLook(_ now: Double) -> Bool {
        if rest == nil, now - provedAt > Self.days * 86400 { why = .tooLong }
        return awake && rest == nil && now - lookedAt > (nobody >= Self.empty ? Self.pause : Self.calm)
    }

    mutating func looked(_ now: Double, _ why: Answer.Why?) {
        lookedAt = now
        switch why {
        case .stranger: against += 1
        case .flat: against += 2
        case .time: unsure += 1
        case .nobody: nobody += 1
        default: break
        }
        if why != .nobody { nobody = 0 }
        if against >= Self.tries || unsure >= Self.doubts { self.why = .tooManyTries }
    }

    /// The face was right and nobody touched anything meanwhile: may the password be typed?
    func mayType(_ now: Double) -> Bool { locked && awake && rest == nil }
    mutating func typing(_ now: Double) { typedAt = now }
    /// The typing broke off.
    mutating func notTyped() { typedAt = -1e9 }

    /// It was typed, and the Mac is still locked.
    mutating func inVain() {
        typed += 1
        if typed >= Self.vain { why = .wrongPassword }
    }

    /// It was typed for nothing lately: is it still the right one? Better asked than guessed, once the Mac is open.
    var doubtsPassword: Bool { typed > 0 }
    mutating func passwordIs(_ right: Bool) {
        typed = 0
        if right { if why == .wrongPassword { why = nil } } else { why = .wrongPassword }
    }

    mutating func newPassword() {
        typed = 0
        if why == .wrongPassword { why = nil }
    }

    mutating func askForPassword() { asked = true }
    mutating func proved(_ now: Double) { provedAt = now; if why == .tooLong { why = nil } }
}
