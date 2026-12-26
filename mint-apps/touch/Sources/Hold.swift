// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// While a finger slides along an edge, the pointer stays where it was. And two taps in a corner don't click what is under it.
// Both watch macOS's events only for that moment; at rest nothing is listened to. It needs Accessibility.
//
// Holding the pointer by keeping its events and putting it back follows Edgy by Gabriel Garavit (MIT).

import AppKit

@MainActor
final class Hold {
    private var tap: CFMachPort?
    private var place: CGPoint?                     // the pointer stays here
    private(set) var clicks = Clicks()
    private var kept: [CGEvent] = []
    private var guardTimer: Timer?, clickTimer: Timer?, since = Date()
    nonisolated static let most = 30.0                          // s a slide can hold the pointer
    /// A finger is on a trackpad now.
    var touching: () -> Bool = { false }
    private static let mine: Int64 = 0x4D696E74     // on clicks given back: they are not looked at again
    private let pretend: ((Bool) -> Void)?          // the checks: told when macOS would be, and nothing is listened to
    init(pretend: ((Bool) -> Void)? = nil) { self.pretend = pretend }

    private func ready() -> Bool {
        if tap != nil || pretend != nil { return true }
        let kinds: [CGEventType] = [.mouseMoved, .leftMouseDown, .leftMouseUp]
        let mask = kinds.reduce(CGEventMask(0)) { $0 | CGEventMask(1) << CGEventMask($1.rawValue) }
        tap = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .headInsertEventTap, options: .defaultTap, eventsOfInterest: mask, callback: { _, kind, event, me in
            guard let me else { return Unmanaged.passUnretained(event) }
            let hold = Unmanaged<Hold>.fromOpaque(me).takeUnretainedValue()
            return MainActor.assumeIsolated { hold.saw(kind, event) } ? Unmanaged.passUnretained(event) : nil
        }, userInfo: Unmanaged.passUnretained(self).toOpaque())
        guard let tap else { return false }
        CFRunLoopAddSource(CFRunLoopGetMain(), CFMachPortCreateRunLoopSource(nil, tap, 0), .commonModes)
        CGEvent.tapEnable(tap: tap, enable: false)
        return true
    }

    private var wanted: Bool { place != nil || clicks.open }
    private func listen() {
        pretend?(wanted)
        if let tap { CGEvent.tapEnable(tap: tap, enable: wanted) }
    }

    /// -> let it through
    func saw(_ kind: CGEventType, _ event: CGEvent) -> Bool {
        // macOS says this also when it was switched off here. Switching it off once more brings the next one, and so on without end:
        // half a processor, all day. So only ever on again.
        if kind == .tapDisabledByTimeout || kind == .tapDisabledByUserInput {
            if wanted { listen() }
            return true
        }
        if event.getIntegerValueField(.eventSourceUserData) == Self.mine { return true }
        if kind == .mouseMoved {
            guard let place else { return true }
            CGWarpMouseCursorPosition(place)
            return false
        }
        switch clicks.button(kind == .leftMouseDown, touching: touching()) {
        case .pass:
            guard kind == .leftMouseDown, !kept.isEmpty, let press = event.copy() else { return true }
            done(then: press)                       // the tap's click first: it must not end a drag that begins now
            return false
        case .swallow: return false
        case .keep:
            if let copy = event.copy() { kept.append(copy) }
            return false
        }
    }

    // --- the pointer

    func pointer(_ at: CGPoint?) {
        guard ready(), let at else { return }
        place = at
        CGWarpMouseCursorPosition(at)
        listen()
        since = Date()
        look()
    }
    /// Should the end never be heard, it lets go by itself. A finger that only pauses is still there.
    private func look() {
        guardTimer?.invalidate()
        guardTimer = later(2) { hold in if Hold.keeps(touching: hold.touching(), for: -hold.since.timeIntervalSinceNow) { hold.look() } else { hold.letGo() } }
    }
    nonisolated static func keeps(touching: Bool, for seconds: Double) -> Bool { touching && seconds < most }
    /// (also while a menu is open)
    private func later(_ seconds: Double, _ job: @escaping @MainActor (Hold) -> Void) -> Timer {
        let timer = Timer(timeInterval: seconds, repeats: false) { [weak self] _ in MainActor.assumeIsolated { if let self { job(self) } } }
        RunLoop.main.add(timer, forMode: .common)
        return timer
    }
    /// The finger is still sliding.
    func still() { guardTimer?.fireDate = Date(timeIntervalSinceNow: 2) }
    func letGo() {
        guardTimer?.invalidate()
        guard let place else { return }
        CGWarpMouseCursorPosition(place)
        CGAssociateMouseAndMouseCursorPosition(1)   // (after a warp macOS ignores the mouse for a quarter of a second, unless told)
        self.place = nil
        listen()
    }

    // --- clicks

    func landed() {
        guard ready() else { return }
        clicks.landed()
        listen()
        wait(0.9)
    }
    /// It was a tap: a second one may follow.
    func tapped() { if clicks.open { wait(Strokes.gap + 0.05) } }
    /// It was something else: clicks are macOS's again at once.
    func other() { if clicks.open, !clicks.dropped { done() } }
    func twice() {
        guard clicks.open else { return }
        clicks.twice()
        kept = []
        wait(0.35)                                  // the second click may still come
    }
    private func wait(_ seconds: Double) {
        clickTimer?.invalidate()
        clickTimer = later(seconds) { $0.done() }
    }
    private func done(then press: CGEvent? = nil) {
        clickTimer?.invalidate()
        let back = clicks.end() ? kept : []
        kept = []
        listen()
        for event in back {
            event.setIntegerValueField(.eventSourceUserData, value: Self.mine)
            event.post(tap: .cgSessionEventTap)
        }
        if back.count % 2 == 1, let up = back.last?.copy() {            // never leave the button down
            up.type = .leftMouseUp
            up.post(tap: .cgSessionEventTap)
        }
        press?.setIntegerValueField(.eventSourceUserData, value: Self.mine)
        press?.post(tap: .cgSessionEventTap)
    }

    func stop() {
        letGo()
        if clicks.open { done() }
        if let tap { CGEvent.tapEnable(tap: tap, enable: false); CFMachPortInvalidate(tap) }
        tap = nil
    }
}
